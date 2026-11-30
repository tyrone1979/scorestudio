"""Pitch/harmony rewrite of BWV 846 retaining the complete MIDI timeline."""
from pathlib import Path
import argparse
import copy
import json
import random
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
import mido
import numpy as np
from scripts.eval.four_voice_orchestral import read_midi_tracks,finish_events
from scripts.eval.enrich_air_baseline import replace_pitches
from scripts.eval.time_locked_air_transform import time_signature
from scripts.eval.layered_score_transform import harmonic_path,voice_path
from scripts.eval.hash_score_transform import CHORDS
from scripts.eval.compare_bwv318 import window_counts
from scripts.eval.piano_bach_comparison import audio_qa
from render_enhance import preset,render_raw,write_wav


def rewrite(voices):
    total=max(e['on']+e['dur'] for es in voices for e in es);bars=int(np.ceil(total/4))
    curve=np.clip(.15+.6*np.sin(np.linspace(0,np.pi,bars))+
                  .15*np.sin(np.linspace(0,5*np.pi,bars)),0,1)
    path=harmonic_path(curve,random.Random('bwv846-rich-v2'))
    chords=[tuple(p+2 for p in v) for v in voice_path(path)]
    result=copy.deepcopy(voices)
    # Preserve rhythmic gestures, but change chord-tone ordering inside them.
    permutations=((1,0,2,1,3,2,0,2),(2,0,1,2,3,1,0,1),
                  (1,2,0,2,3,1,2,0))
    for vi,es in enumerate(result):
        for k,e in enumerate(es):
            bar=min(bars-1,int(e['on']//4));pcs={(p+2)%12 for p in CHORDS[path[bar]]}
            v=chords[bar]
            if vi==0:
                slot=int(round((e['on']%4)*4))%8
                pattern=permutations[(bar//4)%3]
                p=v[pattern[slot]]
                if e['dur']>=2:p=v[2]
            else:
                root=(CHORDS[path[bar]][0]+2)%12
                if e['dur']>=1 or abs(e['on']%4)<1e-7:
                    options=[p for p in range(38,55) if p%12==root]
                else:options=[p for p in range(45,61) if p%12 in pcs]
                prev=es[k-1]['midi'] if k else 48
                p=min(options,key=lambda p:abs(p-prev)+.2*abs(p-48))
            e['midi']=p
    return result,{'harmony':path,'tension':curve.tolist(),'voicings':chords,
                   'arpeggio_permutations':permutations}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--input',type=Path,default=ROOT/'runs/hash_bwv846_v1/bach_bwv846.mid')
    parser.add_argument('--output-dir',type=Path,default=ROOT/'runs/time_locked_bwv846_v2')
    parser.add_argument('--label',default='bwv846')
    args=parser.parse_args()
    out=args.output_dir.resolve();out.mkdir(parents=True,exist_ok=True)
    source_path=args.input.resolve()
    source=mido.MidiFile(source_path);old=read_midi_tracks(source_path)
    if len(old)!=2:raise RuntimeError('Expected two keyboard tracks')
    new,report=rewrite(old);assert rewrite(old)[0]==new
    result=replace_pitches(source,old,new)
    for track in result.tracks:
        for m in track:
            if m.type=='key_signature':m.key='D'
    assert time_signature(source)==time_signature(result)
    settings=preset(piano=True,soundfont='salamander',reverb=.1,velocity='natural');raw=[]
    for name,m in [(f'bach_{args.label}',source),(f'transformed_{args.label}',result)]:
        mid=out/f'{name}.mid';m.save(mid)
        assert time_signature(mido.MidiFile(mid))==time_signature(source)
        r=render_raw(str(mid),settings)
        if r is None:raise RuntimeError('Render failed')
        raw.append((name,r))
    assert raw[0][1][0].shape==raw[1][1][0].shape
    gain=.9/max(float(np.abs(a).max()) for _,(a,_) in raw)
    for name,(a,sr) in raw:write_wav(str(out/f'{name}.wav'),a*gain,sr)
    report.update({'time_events_exact':True,'note_count':sum(map(len,old)),
        'changed':sum(a['midi']!=b['midi'] for es,ns in zip(old,new) for a,b in zip(es,ns)),
        'matching_windows':window_counts(finish_events(new[0]),finish_events(old[0])),
        'audio':{name:audio_qa(out/f'{name}.wav') for name,_ in raw},
        'source':str(source_path),'label':args.label,
        'scope':'Rule-based variation after the attributed source. Exact time preservation; full harmony/counterpoint and listening quality not certified.'})
    (out/'checks.json').write_text(json.dumps(report,indent=2))
    print(json.dumps({k:v for k,v in report.items() if k in ('time_events_exact','note_count','changed','matching_windows','audio')},indent=2))


if __name__=='__main__':main()
