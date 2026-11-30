"""Four-layer string resynthesis after BWV 1068 Air; explicit rule prototype."""
from pathlib import Path
import hashlib
import json
import random
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
import numpy as np
from music21 import converter,stream,note,meter,instrument,clef,metadata,key
from scripts.eval.layered_score_transform import extract_tension,harmonic_path,voice_path
from scripts.eval.hash_score_transform import CHORDS,encode
from scripts.eval.piano_bach_comparison import set_tempo,top_line,audio_qa
from scripts.eval.compare_bwv318 import longest,window_counts
from render_enhance import preset,render_raw,write_wav


def build(source):
    digest=hashlib.sha256(json.dumps(encode(source),sort_keys=True).encode()+b'air-layers-1').hexdigest()
    rng=random.Random(digest)
    # Transpose to C only for the shared coarse chromatic-density extractor.
    original=extract_tension(source.transpose(-2))
    knots=np.interp(np.linspace(0,1,6),np.linspace(0,1,len(original)),original)
    curve=np.clip(np.interp(np.linspace(0,1,24),np.linspace(0,1,6),knots)*.65+
                  .22*np.sin(np.linspace(0,3*np.pi,24)),0,1)
    path=harmonic_path(curve,rng); voices=voice_path(path)
    score=stream.Score(); score.metadata=metadata.Metadata()
    score.metadata.title='Four-layer study after BWV 1068 Air'
    score.metadata.composer='Algorithmic variation after J. S. Bach'
    parts=[stream.Part(id=x) for x in ('Violin I','Violin II','Viola','Cello')]
    insts=[instrument.Violin(),instrument.Violin(),instrument.Viola(),instrument.Violoncello()]
    # One two-bar gesture is reused, then inverted/shifted at phrase scale.
    gesture=rng.choice([(0,2,1,0,-1,0,1,0),(0,1,2,1,0,-1,0,0)])
    rhythm=rng.choice([(1.5,.5,1.,1.),(1.,1.,1.5,.5)])
    prev=[74,66,59,43]; checks=[]
    for i,c in enumerate(path):
        pcs={(p+2)%12 for p in CHORDS[c]}; root=(CHORDS[c][0]+2)%12
        measures=[stream.Measure(number=i+1) for _ in parts]
        if i==0:
            for j,m in enumerate(measures):
                m.insert(0,meter.TimeSignature('4/4')); m.insert(0,key.KeySignature(2))
                m.insert(0,clef.TrebleClef() if j<2 else clef.AltoClef() if j==2 else clef.BassClef())
        bass=min([p for p in range(38,55) if p%12==root],key=lambda p:abs(p-prev[3]))
        alto=min([p for p in range(55,65) if p%12 in pcs and p>bass],key=lambda p:abs(p-prev[2]))
        inner=min([p for p in range(max(alto+1,62),71) if p%12 in pcs],key=lambda p:abs(p-prev[1]))
        pitches=[]
        ds=(4.,) if i==23 else rhythm
        for k,d in enumerate(ds):
            if i==23: candidates=[74]
            else:
                direction=-1 if (i//4)%3==1 else 1
                target=74+direction*gesture[(i%2)*4+k]+(2 if 8<=i<16 else 0)
                candidates=[p for p in range(max(inner+1,69),84) if p%12 in pcs]
                candidates.sort(key=lambda p:abs(p-target)+.3*abs(p-prev[0]))
            p=candidates[0]; n=note.Note(p,quarterLength=d); n.volume.velocity=88
            measures[0].append(n); pitches.append(p); prev[0]=p
        # Inner voices have separate onset patterns, supporting the long melody.
        for d in ((4.,) if i==23 else (2.,2.)):
            n=note.Note(inner,quarterLength=d); n.volume.velocity=62; measures[1].append(n)
        measures[2].append(note.Note(alto,quarterLength=4))
        for d in ((4.,) if i==23 else (1.,3.)):
            measures[3].append(note.Note(bass,quarterLength=d))
        prev[1:]=[inner,alto,bass]
        checks.append({'bar':i+1,'complete':all(float(m.duration.quarterLength)==4 for m in measures),
                       'ordered':bass<alto<inner<min(pitches),
                       'chord_tones':all(p%12 in pcs for p in pitches+[inner,alto,bass])})
        for part,m in zip(parts,measures):part.append(m)
    for p,inst in zip(parts,insts):p.insert(0,inst);score.insert(0,p)
    assert all(all(r[k] for k in ('complete','ordered','chord_tones')) for r in checks)
    return set_tempo(score,60),{'digest':digest,'source_tension':original,'target_tension':curve.tolist(),
        'harmony':path,'gesture':gesture,'rhythm':rhythm,'checks':checks,
        'scope':'Rule-based four-layer study after BWV 1068; not a learned model or originality proof; counterpoint not fully checked.'}


def main():
    out=ROOT/'runs/layered_bwv1068_air_v1';out.mkdir(parents=True,exist_ok=True)
    source=set_tempo(converter.parse(ROOT/'runs/orchestral_four_voice/bach_bwv1068_air.mid'),60)
    score,report=build(source);again,_=build(source);assert encode(score)==encode(again)
    a,b=top_line(score.parts[0]),top_line(source.parts[0])
    report['overlap']={'longest':longest(a,b,transpose=True),'windows':window_counts(a,b)}
    settings=preset(piano=False,soundfont='generaluser',reverb=.12,velocity='natural');raw=[]
    for name,s in [('bach_bwv1068_air',source),('layered_air',score)]:
        for j,part in enumerate(s.parts):
            for old in list(part.recurse().getElementsByClass(instrument.Instrument)):
                old.activeSite.remove(old)
            inst=instrument.StringInstrument();inst.midiProgram=48;inst.midiChannel=j
            part.insert(0,inst)
        s.write('musicxml',fp=str(out/f'{name}.musicxml'));mid=out/f'{name}.mid';s.write('midi',fp=str(mid))
        r=render_raw(str(mid),settings)
        if r is None:raise RuntimeError('Rendering failed')
        raw.append((name,r))
    gain=.9/max(float(np.abs(a).max()) for _,(a,_) in raw)
    for name,(a,sr) in raw:write_wav(str(out/f'{name}.wav'),a*gain,sr)
    report['audio']={name:audio_qa(out/f'{name}.wav') for name,_ in raw}
    (out/'layers_and_checks.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps({'audio':report['audio'],'checked_bars':len(report['checks']),
                      'matching_windows':report['overlap']['windows']},indent=2))


if __name__=='__main__':main()
