"""Four-layer constrained resynthesis prototype, attributed to its template.

Engineering rules are explicit; this is neither a trained model nor an
originality certificate. Source notes are reduced to a coarse tension curve.
"""
from pathlib import Path
import argparse
import hashlib
import itertools
import json
import random
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import numpy as np
from music21 import corpus, stream, note, chord, meter, instrument, metadata, clef
from scripts.eval.hash_score_transform import encode, CHORDS, TENSION
from scripts.eval.piano_bach_comparison import set_tempo, audio_qa, top_line
from scripts.eval.compare_bwv318 import longest, window_counts
from render_enhance import preset, render_raw, write_wav

# One coherent figure per phrase; pattern identities recur across the piece.
FIGURES = [(0, 2, 1, 3, 2, 1), (3, 1, 2, 0, 1, 2), (0, 1, 3, 2, 1, 2)]
RHYTHMS = [(0.5, 0.5, 0.5, 0.5, 0.5, 0.5),
           (0.75, 0.25, 0.5, 0.75, 0.25, 0.5)]
FOLLOW = {0: {1,2,3,4,5,6}, 1: {4,6}, 2: {3,5}, 3: {0,1,4,6},
          4: {0,5}, 5: {1,3,4,6}, 6: {0,5}}


def extract_tension(source):
    rows = [e for part in encode(source) for e in part]
    curve = []
    for m in source.parts[0].getElementsByClass('Measure'):
        a, b = float(m.offset), float(m.offset + m.duration.quarterLength)
        pcs = {p%12 for e in rows if a <= e['on'] < b for p in e['pitches']}
        curve.append(min(1., .35*len(pcs-{0,2,4,5,7,9,11}) + .1*max(0,len(pcs)-3)))
    return curve


def harmonic_path(curve, rng):
    costs, backs = [], []
    for i,t in enumerate(curve):
        emission = np.array([3*(v-t)**2 + rng.random()*.65 for v in TENSION])
        allowed = {0} if i in (0,len(curve)-1) else {4,6} if i==len(curve)-2 else set(range(7))
        emission[[j for j in range(7) if j not in allowed]] = np.inf
        if not i: costs.append(emission); continue
        mat = np.full((7,7),np.inf)
        for a,b in itertools.product(range(7), repeat=2):
            if b not in FOLLOW[a]: continue
            movement = sum(min(min((p-q)%12,(q-p)%12) for q in CHORDS[b]) for p in CHORDS[a])
            mat[a,b] = costs[-1][a] + .1*movement
        backs.append(mat.argmin(axis=0)); costs.append(mat.min(axis=0)+emission)
    if not np.isfinite(costs[-1]).any(): raise RuntimeError('Harmony search exhausted')
    path=[int(costs[-1].argmin())]
    for back in reversed(backs): path.append(int(back[path[-1]]))
    return path[::-1]


def voice_path(path):
    # Jointly choose all RH chord voicings; minimize motion between corresponding
    # voices instead of choosing each measure's register independently.
    pools=[]
    for c in path:
        pcs=set(CHORDS[c]); opts=[]
        for v in itertools.combinations([m for m in range(60,81) if m%12 in pcs],4):
            if v[-1]-v[0]<=15 and pcs.issubset({m%12 for m in v}): opts.append(v)
        pools.append(opts)
    costs=[np.array([abs(sum(v)/4-69)*.15 for v in pools[0]])]; backs=[]
    for a,b in zip(pools,pools[1:]):
        mat=np.array([[sum(abs(x-y) for x,y in zip(va,vb)) for vb in b] for va in a])
        mat=mat+costs[-1][:,None]
        backs.append(mat.argmin(axis=0)); costs.append(mat.min(axis=0))
    idx=int(costs[-1].argmin()); ids=[idx]
    for back in reversed(backs): idx=int(back[idx]); ids.append(idx)
    return [pools[i][j] for i,j in enumerate(ids[::-1])]


def synthesize(source, nonce='layers-1', bars=24):
    if bars<8 or bars%4: raise ValueError('bars must be a multiple of four, at least eight')
    digest=hashlib.sha256(json.dumps(encode(source),sort_keys=True).encode()+nonce.encode()).hexdigest()
    rng=random.Random(digest)
    original=extract_tension(source)
    coarse=np.interp(np.linspace(0,1,6),np.linspace(0,1,len(original)),original)
    transformed=np.clip(np.interp(np.linspace(0,1,bars),np.linspace(0,1,6),coarse)
                        + .22*np.sin(np.linspace(0,3*np.pi,bars)),0,1)
    path=harmonic_path(transformed,rng); voicings=voice_path(path)
    figures=[rng.randrange(len(FIGURES)) for _ in range(bars//4)]
    rhythms=[rng.randrange(len(RHYTHMS)) for _ in range(bars//4)]
    score=stream.Score(); score.metadata=metadata.Metadata()
    score.metadata.title='Four-layer resynthesis study after BWV 846'
    score.metadata.composer='Algorithmic study after J. S. Bach'
    rh=stream.Part(id='RH'); lh=stream.Part(id='LH')
    bass_prev=48; checks=[]
    for i,(c,v) in enumerate(zip(path,voicings)):
        rm=stream.Measure(number=i+1); lm=stream.Measure(number=i+1)
        if not i:
            for p in (rm,lm): p.insert(0,meter.TimeSignature('3/4'))
            rm.insert(0,clef.TrebleClef()); lm.insert(0,clef.BassClef())
        root=CHORDS[c][0]
        bass=min([m for m in range(36,53) if m%12==root],key=lambda m:abs(m-bass_prev))
        bass_prev=bass
        if i==bars-1:
            rm.append(chord.Chord(v,quarterLength=3)); lm.append(note.Note(bass,quarterLength=3))
        else:
            fig=FIGURES[figures[i//4]]; ds=RHYTHMS[rhythms[i//4]]
            for k,(index,d) in enumerate(zip(fig,ds)):
                n=note.Note(v[index],quarterLength=d); n.volume.velocity=82 if k in (0,3) else 69
                rm.append(n)
            lm.append(note.Note(bass,quarterLength=1.5))
            fifth=min([m for m in range(43,58) if m%12==(root+7)%12],key=lambda m:abs(m-bass))
            lm.append(note.Note(fifth,quarterLength=1.5))
        checks.append({'bar':i+1,'duration_ok':rm.duration.quarterLength==lm.duration.quarterLength==3,
                       'hands_separated':max(p.midi for n in lm.notes for p in n.pitches)<min(p.midi for n in rm.notes for p in n.pitches),
                       'right_hand_chord_tones':all(p.midi%12 in CHORDS[c] for n in rm.notes for p in n.pitches)})
        rh.append(rm); lh.append(lm)
    for p in (rh,lh): p.insert(0,instrument.Piano()); score.insert(0,p)
    assert all(all(row[k] for k in ('duration_ok','hands_separated','right_hand_chord_tones')) for row in checks)
    assert all(b in FOLLOW[a] for a,b in zip(path,path[1:]))
    return set_tempo(score,76),{'nonce':nonce,'digest':digest,'source_tension':original,
        'transformed_tension':transformed.tolist(),'harmony':path,'voicings':voicings,
        'phrase_figure_ids':figures,'phrase_rhythm_ids':rhythms,'checks':checks,
        'scope':'Handwritten four-layer resynthesis prototype, not learned; not an originality proof. Counterpoint and perceptual quality not guaranteed.'}


def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--nonce',default='layers-1'); args=ap.parse_args()
    out=ROOT/'runs/layered_bwv846_v1'; out.mkdir(parents=True,exist_ok=True)
    source=set_tempo(corpus.parse('bach/bwv846'),76); result,report=synthesize(source,args.nonce)
    again,_=synthesize(source,args.nonce); assert encode(result)==encode(again)
    a,b=top_line(result.parts[0]),top_line(source.parts[0])
    report['overlap']={'longest_transposed':longest(a,b,transpose=True),'windows':window_counts(a,b)}
    settings=preset(piano=True,soundfont='salamander',reverb=.1,velocity='natural'); raw=[]
    for name,s in [('bach_bwv846',source),('layered_transformed',result)]:
        s.write('musicxml',fp=str(out/f'{name}.musicxml')); mid=out/f'{name}.mid'; s.write('midi',fp=str(mid))
        r=render_raw(str(mid),settings)
        if r is None: raise RuntimeError('Rendering failed')
        raw.append((name,r))
    gain=.9/max(float(np.abs(a).max()) for _,(a,_) in raw)
    for name,(a,sr) in raw: write_wav(str(out/f'{name}.wav'),a*gain,sr)
    report['audio']={name:audio_qa(out/f'{name}.wav') for name,_ in raw}
    (out/'layers_and_checks.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps({'bars':24,'meter':'3/4','checks_passed':len(report['checks']),
        'overlap_windows':report['overlap']['windows'],'audio':report['audio']},indent=2))


if __name__=='__main__': main()
