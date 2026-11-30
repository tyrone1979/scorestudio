"""Small masked multivoice pitch Transformer, with exact MIDI timing at inference.

Experimental optional PyTorch dependency. No claim of perceptual improvement.
"""
from pathlib import Path
import argparse
import copy
import hashlib
import json
import random
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
import mido
import numpy as np
import torch
from torch import nn


def events(mf):
    tracks=[]
    for ti,tr in enumerate(mf.tracks):
        tick=0;active={};rows=[]
        for mi,m in enumerate(tr):
            tick+=m.time
            if m.type=='note_on' and m.velocity:
                active.setdefault((m.channel,m.note),[]).append((tick,mi))
            elif m.type=='note_off' or (m.type=='note_on' and not m.velocity):
                if active.get((m.channel,m.note)):
                    on,attack=active[(m.channel,m.note)].pop(0)
                    rows.append({'pitch':m.note,'on':on/mf.ticks_per_beat,
                                 'dur':(tick-on)/mf.ticks_per_beat,'track':ti,
                                 'attack':attack,'release':mi})
        if rows:tracks.append(rows)
    tracks.sort(key=lambda rows:-np.mean([e['pitch'] for e in rows]))
    result=[]
    for vi,rows in enumerate(tracks):
        for e in rows:e['voice']=min(vi,7);result.append(e)
    return sorted(result,key=lambda e:(e['on'],e['voice'],e['pitch']))


def features(rows):
    return torch.tensor([[e['pitch'],e['voice'],round(e['on']*4)%128,
                          min(63,max(1,round(e['dur']*4)))] for e in rows],dtype=torch.long)


class PitchTransformer(nn.Module):
    def __init__(self):
        super().__init__()
        self.pitch=nn.Embedding(129,64);self.voice=nn.Embedding(8,64)
        self.onset=nn.Embedding(128,64);self.duration=nn.Embedding(64,64)
        self.position=nn.Embedding(128,64)
        layer=nn.TransformerEncoderLayer(64,4,128,dropout=.1,batch_first=True)
        self.encoder=nn.TransformerEncoder(layer,2);self.output=nn.Linear(64,128)
    def forward(self,x):
        z=self.pitch(x[:,:,0])+self.voice(x[:,:,1])+self.onset(x[:,:,2])+self.duration(x[:,:,3])
        z=z+self.position(torch.arange(x.shape[1],device=x.device))[None,:,:]
        return self.output(self.encoder(z))


def evaluate(model,windows,unigram):
    rng=torch.Generator().manual_seed(901);loss=correct=n=base=0
    model.eval()
    with torch.no_grad():
        for x in windows[:40]:
            x=x[None].clone();mask=torch.rand(x.shape[:2],generator=rng)<.5
            y=x[:,:,0].clone();x[:,:,0][mask]=128
            logits=model(x);loss+=nn.functional.cross_entropy(logits[mask],y[mask],reduction='sum').item()
            correct+=(logits.argmax(-1)[mask]==y[mask]).sum().item();n+=mask.sum().item()
            base+=(-torch.log(unigram[y[mask]])).sum().item()
    return {'masked_notes':n,'loss_nats':loss/max(n,1),'accuracy':correct/max(n,1),
            'unigram_loss_nats':base/max(n,1)}


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--steps',type=int,default=300)
    args=ap.parse_args();torch.set_num_threads(4);torch.manual_seed(42);random.seed(42)
    out=ROOT/'runs/pitch_transformer_v1';out.mkdir(parents=True,exist_ok=True)
    train=[];held=[];ids={'train':[],'heldout':[]};counts=torch.ones(128)
    for p in sorted((ROOT/'scores/corpus/bach-keyboard-wtc2').glob('*.midi')):
        # Entire BWV family, including alternate prelude editions, stays together.
        family=p.stem.split('bwv-')[-1]
        split='heldout' if int(hashlib.sha256(family.encode()).hexdigest()[:8],16)%5==0 else 'train'
        ids[split].append(p.name);rows=events(mido.MidiFile(p));x=features(rows)
        if split=='train':counts+=torch.bincount(x[:,0],minlength=128)
        dest=held if split=='heldout' else train
        for start in range(0,len(x)-127,128):dest.append(x[start:start+128])
    if not train or not held:raise RuntimeError('Need train and heldout windows')
    unigram=counts/counts.sum();model=PitchTransformer();opt=torch.optim.AdamW(model.parameters(),lr=.001)
    initial=evaluate(model,held,unigram)
    for step in range(args.steps):
        model.train();x=torch.stack(random.choices(train,k=12));y=x[:,:,0].clone()
        mask=torch.rand(y.shape)<(.35+random.random()*.35);x[:,:,0][mask]=128
        loss=nn.functional.cross_entropy(model(x)[mask],y[mask]);opt.zero_grad();loss.backward()
        nn.utils.clip_grad_norm_(model.parameters(),1.);opt.step()
        if (step+1)%50==0:print('step',step+1,'loss',round(loss.item(),4),flush=True)
    final=evaluate(model,held,unigram)
    torch.save({'state_dict':model.state_dict(),'architecture':'d64-h4-l2-ff128','splits':ids},out/'model.pt')
    report={'steps':args.steps,'training_files':len(ids['train']),'heldout_files':len(ids['heldout']),
            'train_windows':len(train),'heldout_windows':len(held),'splits':ids,
            'before':initial,'after':final,'scope':'Masked pitch prediction, not a listening-quality evaluation.'}
    (out/'training.json').write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2),flush=True)
    # Preview: iterative resampling on source timing; starts from 70% masked pitches.
    from scripts.eval.time_locked_air_transform import time_signature
    from scripts.eval.piano_bach_comparison import audio_qa
    from render_enhance import preset,render_raw,write_wav
    source=mido.MidiFile(ROOT/'runs/orchestral_four_voice/bach_bwv1068_air.mid')
    rows=events(source);x=features(rows);rng=torch.Generator().manual_seed(112)
    original=x[:,0].clone();mask=torch.rand(len(x),generator=rng)<.7;x[mask,0]=128
    model.eval()
    with torch.no_grad():
        for start in range(0,len(x),128):
            chunk=x[start:start+128].clone();chosen=mask[start:start+128]
            for _ in range(3):
                chunk[chosen,0]=128;logits=model(chunk[None])[0]/.8
                for j in torch.where(chosen)[0].tolist():
                    vi=int(chunk[j,1]);voicep=[e['pitch'] for e in rows if e['voice']==vi]
                    lo=max(24,min(voicep)-2);hi=min(100,max(voicep)+2)
                    logits[j,:lo]=-1e9;logits[j,hi+1:]=-1e9
                    chunk[j,0]=torch.multinomial(logits[j].softmax(-1),1,generator=rng)
            x[start:start+128]=chunk
    result=copy.deepcopy(source)
    for e,p in zip(rows,x[:,0].tolist()):
        result.tracks[e['track']][e['attack']].note=p
        result.tracks[e['track']][e['release']].note=p
    assert time_signature(source)==time_signature(result)
    audio=[];settings=preset(piano=False,soundfont='generaluser',reverb=.12,velocity='natural')
    for name,m in [('bach_bwv1068_air',source),('transformer_air',result)]:
        mid=out/f'{name}.mid';m.save(mid);raw=render_raw(str(mid),settings)
        if raw is None:raise RuntimeError('Render failed')
        audio.append((name,raw))
    gain=.9/max(float(np.abs(a).max()) for _,(a,_) in audio)
    for name,(a,sr) in audio:write_wav(str(out/f'{name}.wav'),a*gain,sr)
    preview={'time_events_exact':True,'changed':int((x[:,0]!=original).sum()),'notes':len(rows),
        'audio':{name:audio_qa(out/f'{name}.wav') for name,_ in audio},
        'limitations':'No counterpoint solver at inference; voice crossing and dissonance possible. Experimental preview.'}
    (out/'preview.json').write_text(json.dumps(preview,indent=2));print(json.dumps(preview,indent=2))


if __name__=='__main__':main()
