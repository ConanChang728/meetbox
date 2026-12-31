# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
"""Japanese test sentences with the Open JTalk voice, clean and with engine noise. Usage: make_audio_ja.py OUT_DIR  (pip install pyopenjtalk)"""
import sys, os, json, numpy as np, soundfile as sf, pyopenjtalk
sys.argv = [sys.argv[0], "", sys.argv[1]]; out = sys.argv[2]; os.makedirs(out, exist_ok=True)
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "make_audio.py")).read()
exec(src[src.index("def rs("):src.index("VO=")])  # the same resampling and engine noise as the first test
for i, s in enumerate(json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "script_ja.json")))):
    x, fs = pyopenjtalk.tts(s.get("say", s["text"]), speed=[1.0, 1.15, .95][i % 3], half_tone=[0, -4, -8][i % 3])
    x = rs(np.asarray(x, dtype=float), fs); x = np.concatenate([np.zeros(4800), x, np.zeros(4800)]); x *= .5 / max(abs(x)); p = x[abs(x) > .01].std()
    sf.write(f'{out}/{s["id"]:02d}_clean.wav', x, 16000)
    for db in (10, 0):
        e = engine(len(x), s["id"]); y = x + e / e.std() * p / 10 ** (db / 20); y *= .7 / max(abs(y)); sf.write(f'{out}/{s["id"]:02d}_snr{db}.wav', y, 16000)
print("ok")
