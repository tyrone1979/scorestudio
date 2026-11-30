"""Large pitch rewrite on the exact original Air MIDI timeline.

Experimental, rule-based attributed recomposition; not full counterpoint proof.
"""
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
from scripts.eval.time_locked_air_transform import time_signature
from scripts.eval.layered_score_transform import harmonic_path
from scripts.eval.hash_score_transform import CHORDS
from scripts.eval.four_voice_orchestral import read_midi_tracks,finish_events
from scripts.eval.compare_bwv318 import longest,window_counts
from scripts.eval.piano_bach_comparison import audio_qa
from render_enhance import preset,render_raw,write_wav


def rewrite(source, voices):
    rng=random.Random('air-large-rewrite-1')
    total=max(e['on']+e['dur'] for v in voices for e in v)
    bars=int(np.ceil(total/4))
    curve=np.clip(.25+.5*np.sin(np.linspace(0,np.pi,bars))+
                  .18*np.sin(np.linspace(0,5*np.pi,bars)),0,1)
    harmony=harmonic_path(curve,rng)
    # Transpose harmonic vocabulary to G major; new register bands impose
    # strict voice order even while original attacks occur asynchronously.
    ranges=[(74,86),(65,73),(55,64),(38,54)]
    motifs=[(0,2,4,2,1,-1,0,2),(0,-1,-3,-2,0,1,3,1)]
    result_voices=[]
    for vi,events in enumerate(voices):
        lo,hi=ranges[vi]; center=(lo+hi)/2
        # Beam search over an entire voice, preserving long held notes. Tones
        # crossing harmony boundaries accrue incompatibility cost rather than
        # being silently shortened or retriggered.
        beam=[(0.,[],None)]
        for k,e in enumerate(events):
            bi=min(bars-1,int(e['on']//4)); pcs={(p+7)%12 for p in CHORDS[harmony[bi]]}
            target=center+motifs[(bi//4)%2][k%8]*(1 if vi==0 else .5)
            opts=[p for p in range(lo,hi+1) if p%12 in pcs]
            if k==len(events)-1:opts=[p for p in opts if p%12==7] or opts
            candidates=[]
            for cost,path,prev in beam:
                for p in opts:
                    jump=0 if prev is None else abs(p-prev)
                    if jump>9:continue
                    new=cost+.22*abs(p-target)+.23*jump+(1.7 if p==prev else 0)
                    new+=.8 if p==e['midi'] else 0
                    if len(path)>1 and p==path[-2]==prev:new+=5
                    # Cost measures sustained off-chord time across new bars.
                    for bar in range(bi,min(bars,int(np.ceil((e['on']+e['dur'])/4)))):
                        other={(x+7)%12 for x in CHORDS[harmony[bar]]}
                        overlap=max(0,min(e['on']+e['dur'],4*(bar+1))-max(e['on'],4*bar))
                        if p%12 not in other:new+=2*overlap
                    candidates.append((new,path+[p],p))
            if not candidates:raise RuntimeError('Voice search exhausted')
            candidates.sort(key=lambda x:x[0]);beam=candidates[:32]
        mids=beam[0][1]
        result_voices.append([dict(e,midi=p) for e,p in zip(events,mids)])
    result=copy.deepcopy(source);vi=0
    for track in result.tracks:
        if not any(m.type=='note_on' and m.velocity for m in track):continue
        # Read attack order from the actual track, not MIDI import quantization.
        ordered=sorted(result_voices[vi],key=lambda e:(e['on'],e['midi']))
        tick=0;active={};used=set()
        for msg in track:
            tick+=msg.time
            if msg.type=='note_on' and msg.velocity:
                old=msg.note;on=tick/source.ticks_per_beat
                idx=next(j for j,e in enumerate(voices[vi]) if j not in used and abs(e['on']-on)<1e-7 and e['midi']==old)
                used.add(idx);new=result_voices[vi][idx]['midi']
                active.setdefault((msg.channel,old),[]).append(new);msg.note=new
            elif msg.type=='note_off' or (msg.type=='note_on' and not msg.velocity):
                key=(msg.channel,msg.note)
                if active.get(key):msg.note=active[key].pop(0)
            elif msg.type=='key_signature':msg.key='G'
        vi+=1
    assert time_signature(source)==time_signature(result)
    return result,result_voices,{'harmony':harmony,'tension':curve.tolist(),'ranges':ranges}


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--input',type=Path,default=ROOT/'runs/orchestral_four_voice/bach_bwv1068_air.mid')
    ap.add_argument('--output-dir',type=Path,default=ROOT/'runs/time_locked_air_recompose_v2')
    ap.add_argument('--strings',action='store_true')
    args=ap.parse_args()
    out=args.output_dir.resolve();out.mkdir(parents=True,exist_ok=True)
    path=args.input.resolve()
    source=mido.MidiFile(path);old=read_midi_tracks(path)
    if args.strings:
        for track in source.tracks:
            for m in track:
                if m.type=='program_change':m.program=48
    result,new,report=rewrite(source,old)
    settings=preset(piano=False,soundfont='generaluser',reverb=.12,velocity='natural');raw=[]
    names=('bach_original','transformed_quartet') if args.strings else ('bach_bwv1068_air','recomposed_air')
    for name,m in zip(names,(source,result)):
        mid=out/f'{name}.mid';m.save(mid)
        assert time_signature(mido.MidiFile(mid))==time_signature(source)
        r=render_raw(str(mid),settings)
        if r is None:raise RuntimeError('Render failed')
        raw.append((name,r))
    assert raw[0][1][0].shape==raw[1][1][0].shape
    gain=.9/max(float(np.abs(a).max()) for _,(a,_) in raw)
    for name,(a,sr) in raw:write_wav(str(out/f'{name}.wav'),a*gain,sr)
    report.update({'time_events_exact':True,'original_seconds':source.length,'new_seconds':result.length,
        'notes':sum(map(len,old)),'changed':sum(a['midi']!=b['midi'] for x,y in zip(old,new) for a,b in zip(x,y)),
        'voice_order_guaranteed_by_disjoint_ranges':True,
        'overlap':window_counts(finish_events(new[0]),finish_events(old[0])),
        'source':str(path),
        'scope':'Rule-based pitch recomposition on the source rhythm; sustained dissonance minimized, full counterpoint not certified.',
        'audio':{name:audio_qa(out/f'{name}.wav') for name,_ in raw}})
    (out/'checks.json').write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))


if __name__=='__main__':main()
