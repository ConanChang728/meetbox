# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
"""Make test sentences with computer voices, clean and with engine noise. Usage: make_audio.py KOKORO_DIR OUT_DIR"""
import sys,json,os,numpy as np,sherpa_onnx as so,soundfile as sf
d,out=sys.argv[1:3];os.makedirs(out,exist_ok=True)
c=so.OfflineTtsConfig(model=so.OfflineTtsModelConfig(kokoro=so.OfflineTtsKokoroModelConfig(model=f'{d}/model.int8.onnx',voices=f'{d}/voices.bin',tokens=f'{d}/tokens.txt',data_dir=f'{d}/espeak-ng-data',dict_dir=f'{d}/dict',lexicon=f'{d}/lexicon-us-en.txt,{d}/lexicon-zh.txt'),num_threads=2))
t=so.OfflineTts(c);here=os.path.dirname(os.path.abspath(__file__));S=json.load(open(f'{here}/script.json'))
def rs(x,a,b=16000):
    n=int(len(x)*b/a);f=np.fft.rfft(x);m=n//2+1;g=np.zeros(m,complex);k=min(m,len(f));g[:k]=f[:k];return np.fft.irfft(g,n)*n/len(x)
def engine(n,seed):  # diesel-like: 28 Hz harmonics with flutter + low rumble + some broadband hiss
    r=np.random.default_rng(seed);tm=np.arange(n)/16000;ph=2*np.pi*28*tm+.6*np.sin(2*np.pi*.7*tm)
    h=sum(np.sin(k*ph+r.uniform(0,6))/k**.6 for k in range(1,45));w=np.fft.rfft(r.normal(size=n));f=np.fft.rfftfreq(n,1/16000);w*=1/np.maximum(f,60)**.7
    b=np.fft.irfft(w,n);return h/h.std()+1.2*b/b.std()
VO={'en':[0,1,2],'zh':[10,30,58],'mix':[12,60,45]}
for i,s in enumerate(S):
    a=t.generate(s.get('say',s['text']),sid=VO[s['lang']][i%3],speed=1.0);x=rs(np.array(a.samples),a.sample_rate);x=np.concatenate([np.zeros(4800),x,np.zeros(4800)]);x*=.5/max(abs(x));p=x[abs(x)>.01].std()
    sf.write(f'{out}/{s["id"]:02d}_clean.wav',x,16000)
    for db in (10,0):
        e=engine(len(x),s['id']);y=x+e/e.std()*p/10**(db/20);y*=.7/max(abs(y));sf.write(f'{out}/{s["id"]:02d}_snr{db}.wav',y,16000)
print('ok',len(S))
