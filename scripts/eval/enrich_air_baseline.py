"""Conservative pitch-only elaboration of the user-approved Air recomposition.

Handwritten passing/neighbor/approach rules; no claim of learned regional style.
"""
from pathlib import Path
import copy
import json
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
import mido
import numpy as np
from scripts.eval.four_voice_orchestral import read_midi_tracks
from scripts.eval.time_locked_air_transform import time_signature
from scripts.eval.hash_score_transform import CHORDS
from scripts.eval.piano_bach_comparison import audio_qa
from render_enhance import preset,render_raw,write_wav

BASE=ROOT/'runs/time_locked_air_recompose_v2'
RANGES=((74,86),(65,73),(55,64),(38,54))
SCALE={7,9,11,0,2,4,6}


def elaborate(voices,harmony):
    result=copy.deepcopy(voices);changes=[]
    def chord_pcs(t):return {(p+7)%12 for p in CHORDS[harmony[min(len(harmony)-1,int(t//4))]]}
    def vertical_cost(p,e,vi):
        total=0
        for j,es in enumerate(result):
            if j==vi:continue
            for other in es:
                overlap=min(e['on']+e['dur'],other['on']+other['dur'])-max(e['on'],other['on'])
                if overlap>1e-8:
                    iv=abs(p-other['midi'])%12
                    total+=overlap*(3 if iv in (1,11) else 2 if iv==6 else .5 if iv in (2,10) else 0)
        return total
    for vi,es in enumerate(result):
        if vi==3:continue  # Preserve the accepted bass/harmonic foundation.
        for k in range(1,len(es)-1):
            e=es[k];a,b=es[k-1],es[k+1];old=e['midi']
            # Preserve long notes, metric anchors, section openings and endings.
            if e['dur']>(.75 if vi==0 else 1.5) or abs(e['on']%2)<1e-7:continue
            if vi==0 and int(e['on']//4)%4==0:continue
            if a['on']+a['dur']<e['on']-1e-7 or abs(e['on']+e['dur']-b['on'])>1e-7:continue
            if any(c['voice']==vi and c['index']==k-1 for c in changes):continue
            if b['midi']%12 not in chord_pcs(b['on']):continue
            candidates=[]
            for p in range(max(RANGES[vi][0],old-3),min(RANGES[vi][1],old+3)+1):
                if p==old:continue
                kind=None
                if p%12 in SCALE and min(a['midi'],b['midi'])<p<max(a['midi'],b['midi']) and max(abs(p-a['midi']),abs(p-b['midi']))<=2:
                    kind='passing'
                elif p%12 in SCALE and a['midi']==b['midi'] and 0<abs(p-b['midi'])<=2:
                    kind='neighbor'
                elif vi>0 and e['dur']<=.25 and abs(p-b['midi'])==1 and abs(p-a['midi'])<=3:
                    kind='chromatic_approach'
                elif vi>0 and 16<=e['on']<128 and p%12 in chord_pcs(e['on']) and max(abs(p-a['midi']),abs(p-b['midi']))<=4:
                    kind='inner_chord_variation'
                if kind is None:continue
                # Reject added harsh vertical seconds/sevenths/tritones unless
                # their weighted burden is no worse than the accepted baseline.
                cost=vertical_cost(p,e,vi)
                if cost>vertical_cost(old,e,vi)+1e-7:continue
                candidates.append((cost+.1*abs(p-old),p,kind))
            if candidates:
                _,p,kind=min(candidates);e['midi']=p
                changes.append({'voice':vi,'index':k,'on':e['on'],'duration':e['dur'],
                                'before':old,'after':p,'operation':kind})
    return result,changes


def replace_pitches(source,old,new):
    result=copy.deepcopy(source);vi=0
    for track in result.tracks:
        if not any(m.type=='note_on' and m.velocity for m in track):continue
        tick=0;active={};used=set()
        for msg in track:
            tick+=msg.time
            if msg.type=='note_on' and msg.velocity:
                key=(msg.channel,msg.note);on=tick/source.ticks_per_beat
                idx=next(j for j,e in enumerate(old[vi]) if j not in used and abs(e['on']-on)<1e-7 and e['midi']==msg.note)
                used.add(idx);p=new[vi][idx]['midi'];active.setdefault(key,[]).append(p);msg.note=p
            elif msg.type=='note_off' or (msg.type=='note_on' and not msg.velocity):
                key=(msg.channel,msg.note)
                if not active.get(key):raise RuntimeError('Unpaired release')
                msg.note=active[key].pop(0)
        if any(active.values()):raise RuntimeError('Unpaired attack')
        vi+=1
    assert time_signature(source)==time_signature(result)
    return result


def main():
    out=ROOT/'runs/air_baseline_enriched_v1';out.mkdir(parents=True,exist_ok=True)
    old=read_midi_tracks(BASE/'recomposed_air.mid');source=mido.MidiFile(BASE/'recomposed_air.mid')
    harmony=json.loads((BASE/'checks.json').read_text())['harmony']
    new,changes=elaborate(old,harmony)
    assert changes,'No accepted elaborations'
    assert elaborate(old,harmony)==(new,changes)
    assert old[3]==new[3]
    for vi,es in enumerate(new):assert all(RANGES[vi][0]<=e['midi']<=RANGES[vi][1] for e in es)
    result=replace_pitches(source,old,new)
    settings=preset(piano=False,soundfont='generaluser',reverb=.12,velocity='natural');audio=[]
    for name,m in [('accepted_baseline',source),('enriched_air',result)]:
        mid=out/f'{name}.mid';m.save(mid)
        assert time_signature(mido.MidiFile(mid))==time_signature(source)
        r=render_raw(str(mid),settings)
        if r is None:raise RuntimeError('Render failed')
        audio.append((name,r))
    assert audio[0][1][0].shape==audio[1][1][0].shape
    gain=.9/max(float(np.abs(a).max()) for _,(a,_) in audio)
    for name,(a,sr) in audio:write_wav(str(out/f'{name}.wav'),a*gain,sr)
    report={'time_events_exact':True,'notes':sum(map(len,old)),'changed_from_baseline':len(changes),
            'changed_by_voice':[sum(c['voice']==vi for c in changes) for vi in range(4)],
            'bass_preserved':True,'no_voice_crossing_by_disjoint_ranges':True,
            'changes':changes,'audio':{name:audio_qa(out/f'{name}.wav') for name,_ in audio},
            'scope':'Conservative handwritten elaboration, preserving the accepted baseline. Not trained, not full counterpoint validation.'}
    (out/'checks.json').write_text(json.dumps(report,indent=2))
    print(json.dumps({k:v for k,v in report.items() if k!='changes'},indent=2))


if __name__=='__main__':main()
