"""Exact MIDI-time-preserving modal transformation of BWV 1068 Air.

Copy all MIDI messages and change only note numbers. This is an attributed
modal variation, not a claim of independent composition or one-way security.
"""
from pathlib import Path
import copy
import json
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
import mido
import numpy as np
from render_enhance import preset,render_raw,write_wav
from scripts.eval.piano_bach_comparison import audio_qa

# D major -> D minor coloration. Absolute classes F#/B/C# collapse onto F/Bb/C.
# Both source and target classes share an output, so the pitch map is many-to-one.
PC_MAP=(0,0,2,3,4,5,5,7,8,9,10,10)


def mapped_pitch(m):
    return (m//12)*12+PC_MAP[m%12]


def transform(source):
    result=copy.deepcopy(source)
    for track in result.tracks:
        for msg in track:
            if msg.type in ('note_on','note_off','polytouch'):
                msg.note=mapped_pitch(msg.note)
            elif msg.type=='key_signature':
                msg.key='Dm'
    return result


def time_signature(midi):
    """All track message order/delta ticks, controller data and tempo, except pitches/key."""
    tracks=[]
    for track in midi.tracks:
        rows=[]
        for msg in track:
            d=msg.dict()
            if msg.type in ('note_on','note_off','polytouch'):d.pop('note')
            if msg.type=='key_signature':d.pop('key')
            rows.append(d)
        tracks.append(rows)
    return {'type':midi.type,'ticks_per_beat':midi.ticks_per_beat,'tracks':tracks}


def main():
    out=ROOT/'runs/time_locked_bwv1068_air_v1';out.mkdir(parents=True,exist_ok=True)
    source=mido.MidiFile(ROOT/'runs/orchestral_four_voice/bach_bwv1068_air.mid')
    result=transform(source)
    assert time_signature(source)==time_signature(result)
    before=[m.note for t in source.tracks for m in t if m.type=='note_on' and m.velocity]
    after=[m.note for t in result.tracks for m in t if m.type=='note_on' and m.velocity]
    settings=preset(piano=False,soundfont='generaluser',reverb=.12,velocity='natural');raw=[]
    for name,mf in [('bach_bwv1068_air',source),('time_locked_air',result)]:
        path=out/f'{name}.mid';mf.save(path)
        reloaded=mido.MidiFile(path)
        assert time_signature(source)==time_signature(reloaded)
        r=render_raw(str(path),settings)
        if r is None:raise RuntimeError('Audio render failed')
        raw.append((name,r))
    assert raw[0][1][0].shape==raw[1][1][0].shape
    gain=.9/max(float(np.abs(a).max()) for _,(a,_) in raw)
    for name,(a,sr) in raw:write_wav(str(out/f'{name}.wav'),a*gain,sr)
    report={'method':'D-major to D-minor pitch-class projection, exact MIDI time lock',
        'all_message_delta_ticks_preserved':True,'tempo_and_controllers_preserved':True,
        'midi_roundtrip_verified':True,'source_seconds':source.length,'transformed_seconds':result.length,
        'note_attacks_before':len(before),'note_attacks_after':len(after),
        'changed_pitches':sum(a!=b for a,b in zip(before,after)),
        'pitch_class_map':list(PC_MAP),'audio':{name:audio_qa(out/f'{name}.wav') for name,_ in raw},
        'scope':'Attributed modal variation; timings preserved exactly, harmony/counterpoint not guaranteed and originality not established.'}
    (out/'timing_checks.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps(report,indent=2))


if __name__=='__main__':main()
