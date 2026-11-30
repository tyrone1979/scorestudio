"""SHA-256-conditioned constrained reharmonization of a complete score.

An attributed variation experiment, not encryption or proof of originality.
"""
from pathlib import Path
import copy
import hashlib
import json
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import numpy as np
from music21 import corpus, metadata, pitch
from scripts.eval.irreversible_score_transform import skeleton
from scripts.eval.piano_bach_comparison import set_tempo, audio_qa, top_line
from scripts.eval.compare_bwv318 import longest
from render_enhance import preset, render_raw, write_wav

# Explicit experimental harmonic prior, not a learned model.
CHORDS = [(0, 4, 7), (2, 5, 9), (4, 7, 11), (5, 9, 0),
          (7, 11, 2), (9, 0, 4), (7, 11, 2, 5)]
TENSION = [0., .45, .35, .3, .7, .25, 1.]


def encode(score):
    return [[{'on': float(n.getOffsetInHierarchy(p)), 'duration': float(n.quarterLength),
              'pitches': [int(x.midi) for x in n.pitches],
              'tie': getattr(n.tie, 'type', None)} for n in p.recurse().notes]
            for p in score.parts]


def reharmonize(score, nonce='trial-1'):
    encoded = encode(score)
    digest = hashlib.sha256(json.dumps(encoded, sort_keys=True,
                                       separators=(',', ':')).encode() + nonce.encode()).hexdigest()
    measures = list(score.parts[0].getElementsByClass('Measure'))
    # Coarse density of chromatic pitch classes is only a structural proxy for
    # tension. It does not reconstruct the source harmonic progression.
    rows = [e for part in encoded for e in part]
    spans = [(float(m.offset), float(m.offset + m.duration.quarterLength)) for m in measures]
    target = []
    for a, b in spans:
        pcs = {p % 12 for e in rows if a <= e['on'] < b for p in e['pitches']}
        target.append(min(1., len(pcs - {0, 2, 4, 5, 7, 9, 11}) / 2 +
                          max(0, len(pcs) - 3) * .12))
    def noise(i, j):
        h = hashlib.sha256(f'{digest}:{i}:{j}'.encode()).digest()
        return int.from_bytes(h[:4], 'big') / 2**32
    costs, backs = [], []
    for i, t in enumerate(target):
        emission = np.array([2 * (v - t)**2 + .8 * noise(i, j)
                             for j, v in enumerate(TENSION)])
        if i == 0 or i == len(target) - 1:
            emission[1:] += 1000
        if i == len(target) - 2:
            emission[[0, 1, 2, 3, 5]] += 1000
        if i == 0:
            costs.append(emission); continue
        matrix = np.zeros((len(CHORDS), len(CHORDS)))
        for a, ca in enumerate(CHORDS):
            for b, cb in enumerate(CHORDS):
                movement = sum(min(min((p-q)%12, (q-p)%12) for q in cb) for p in ca)
                matrix[a, b] = costs[-1][a] + .18 * movement + (.3 if a == b else 0)
        backs.append(matrix.argmin(axis=0))
        costs.append(matrix.min(axis=0) + emission)
    path = [int(costs[-1].argmin())]
    for back in reversed(backs): path.append(int(back[path[-1]]))
    path.reverse()
    result = copy.deepcopy(score)
    mappings = []
    for i, (a, b) in enumerate(spans):
        pitches = sorted({p for e in rows if a <= e['on'] < b for p in e['pitches']})
        chord = CHORDS[path[i]]
        # Monotonic rank mapping preserves the arpeggio's vertical ordering.
        # Every event receives a pitch; repeated source pitches stay repeated.
        options = [p for p in range(28, 96) if p % 12 in chord]
        mapping, previous = {}, 27
        for m in pitches:
            allowed = [p for p in options if p > previous]
            if not allowed: raise RuntimeError('Insufficient ordered chord tones')
            chosen = min(allowed, key=lambda p: abs(p - m))
            mapping[m] = chosen; previous = chosen
        mappings.append(mapping)
    for part in result.parts:
        for n in part.recurse().notes:
            on = float(n.getOffsetInHierarchy(part))
            i = next((i for i, (a,b) in enumerate(spans) if a <= on < b), len(spans)-1)
            n.pitches = tuple(pitch.Pitch(midi=mappings[i][int(p.midi)]) for p in n.pitches)
    result.metadata = metadata.Metadata()
    result.metadata.title = 'BWV 846 — SHA-256 conditioned reharmonization'
    result.metadata.composer = 'After J. S. Bach; algorithmic variation'
    assert skeleton(score) == skeleton(result)
    return result, {'sha256': digest, 'nonce': nonce, 'chord_path': path,
                    'coarse_tension_target': target,
                    'pitch_maps': [{str(k):v for k,v in m.items()} for m in mappings]}


def main():
    out = ROOT / 'runs/hash_bwv846_v1'
    out.mkdir(parents=True, exist_ok=True)
    source = set_tempo(corpus.parse('bach/bwv846'), 76)
    result, formula = reharmonize(source)
    second, _ = reharmonize(source)
    assert encode(result) == encode(second)
    settings = preset(piano=True, soundfont='salamander', reverb=.1, velocity='natural')
    raw = []
    for name, s in [('bach_bwv846', source), ('hash_transformed', result)]:
        s.write('musicxml', fp=str(out / f'{name}.musicxml'))
        midi = out / f'{name}.mid'
        s.write('midi', fp=str(midi))
        r = render_raw(str(midi), settings)
        if r is None: raise RuntimeError('Render failed')
        raw.append((name, r))
    gain = .9 / max(float(np.abs(a).max()) for _, (a,_) in raw)
    for name, (a,sr) in raw: write_wav(str(out / f'{name}.wav'), a*gain, sr)
    before, after = encode(source), encode(result)
    old = [p for part in before for e in part for p in e['pitches']]
    new = [p for part in after for e in part for p in e['pitches']]
    report = {'formula': formula, 'event_structure_preserved': skeleton(source)==skeleton(result),
              'notes_before': len(old), 'notes_after': len(new),
              'changed_pitches': sum(a!=b for a,b in zip(old,new)),
              'deterministic_replay_verified': True,
              'claim': 'Hash-seeded attributed variation; full pipeline is not proven one-way or original.',
              'rules': 'Ordered chord-tone mapping and tonic endpoints; not all contrapuntal rules verified.',
              'overlap': longest(top_line(result.parts[0]), top_line(source.parts[0]), transpose=True),
              'audio': {name:audio_qa(out / f'{name}.wav') for name,_ in raw}}
    (out / 'formula_and_checks.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps({k:v for k,v in report.items() if k not in ('formula','overlap')}, indent=2))


if __name__ == '__main__': main()
