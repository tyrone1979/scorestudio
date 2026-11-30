"""Whole-score non-injective tonal projection; an attributed variation experiment.

No events are removed. This is not an originality or copyright test.
"""
from pathlib import Path
import copy
import json
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import numpy as np
from music21 import corpus, metadata, pitch
from render_enhance import preset, render_raw, write_wav
from scripts.eval.piano_bach_comparison import set_tempo, audio_qa, top_line
from scripts.eval.compare_bwv318 import longest

# Twelve pitch classes project onto eight minor-mode classes. For example,
# both D# and E become Eb. Thus the operator has no unique inverse, even with
# the seed/map known. Octave/register, onset, duration and event count survive.
PC_MAP = (0, 0, 2, 3, 3, 5, 5, 7, 8, 8, 10, 11)


def project(midi):
    return 12 * (midi // 12) + PC_MAP[midi % 12]


def skeleton(score):
    return [[(round(float(n.getOffsetInHierarchy(p)), 7),
              round(float(n.quarterLength), 7), len(n.pitches),
              getattr(n.tie, 'type', None)) for n in p.recurse().notes]
            for p in score.parts]


def transform(score):
    result = copy.deepcopy(score)
    for n in result.recurse().notes:
        n.pitches = tuple(pitch.Pitch(midi=project(int(p.midi))) for p in n.pitches)
    # Key signatures are notation, not extra sounding events.
    from music21 import key
    for k in result.recurse().getElementsByClass(key.KeySignature):
        k.sharps = -3
    result.metadata = metadata.Metadata()
    result.metadata.title = 'BWV 846 — non-injective tonal projection experiment'
    result.metadata.composer = 'After J. S. Bach; algorithmic variation'
    if skeleton(score) != skeleton(result):
        raise RuntimeError('Event structure changed')
    return result


def main():
    out = ROOT / 'runs' / 'irreversible_bwv846_v1'
    out.mkdir(parents=True, exist_ok=True)
    source = set_tempo(corpus.parse('bach/bwv846'), 76)
    changed = transform(source)
    settings = preset(piano=True, soundfont='salamander', reverb=.10, velocity='natural')
    rendered = []
    for name, score in [('bach_bwv846', source), ('transformed_bwv846', changed)]:
        score.write('musicxml', fp=str(out / (name + '.musicxml')))
        midi = out / (name + '.mid')
        score.write('midi', fp=str(midi))
        raw = render_raw(str(midi), settings)
        if raw is None:
            raise RuntimeError('Render failed')
        rendered.append((name, raw))
    gain = .9 / max(float(np.abs(a).max()) for _, (a, _) in rendered)
    for name, (a, sr) in rendered:
        write_wav(str(out / (name + '.wav')), a * gain, sr)
    before = [int(p.midi) for n in source.recurse().notes for p in n.pitches]
    after = [int(p.midi) for n in changed.recurse().notes for p in n.pitches]
    report = {'method': 'whole-score non-injective pitch-class projection',
              'classification': 'attributed BWV 846 variation, not independent originality proof',
              'pitch_class_map': list(PC_MAP),
              'collision_witness': {'inputs': [63, 64], 'output': project(63)},
              'event_structure_preserved': skeleton(source) == skeleton(changed),
              'pitch_events_before': len(before), 'pitch_events_after': len(after),
              'changed_pitch_events': sum(a != b for a, b in zip(before, after)),
              'all_musical_rules_preserved': False,
              'limitations': 'Original rhythm and form retained; altered harmony may introduce dissonance. No perceptual equivalence guarantee.',
              'overlap': longest(top_line(changed.parts[0]), top_line(source.parts[0]), transpose=True),
              'audio': {name: audio_qa(out / (name + '.wav')) for name, _ in rendered}}
    (out / 'formula_and_checks.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps({k: v for k, v in report.items() if k != 'overlap'}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
