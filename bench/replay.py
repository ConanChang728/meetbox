# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
"""Plays a recording through the real pipeline (cutter, speech, translation, checks) and scores it. Nothing is saved in the app.

  docker compose run --rm -v ./data/testsound:/sound:ro dev python bench/replay.py /sound/voice-2026-12-26.wav --out /tmp/a.json

--speed 1 gives real delays. A higher speed is for quality only: the text is the same, the delays are not real."""
import argparse, json, pathlib, re, sys, tempfile, time, wave
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
from functools import partial
from app import checks, engines, pipeline
from app.store import Store

p = argparse.ArgumentParser(); p.add_argument("wav"); p.add_argument("--speed", type=float, default=4); p.add_argument("--langs", default="en,ja,zh"); p.add_argument("--out"); p.add_argument("--seconds", type=float, help="only the first part"); p.add_argument("--vad", default="/srv/models/silero_vad.onnx")
a = p.parse_args()
with wave.open(a.wav) as w: sec = min(w.getnframes() / w.getframerate(), a.seconds or 1e9)
d = pathlib.Path(tempfile.mkdtemp()); st = Store(d / "t.db"); mid = st.x("INSERT INTO meeting(title,status,langs) VALUES('replay','live',?)", a.langs); said = []
sp = engines.HttpSpeech("http://127.0.0.1:8092"); tr = engines.LlmTranslator(engines.Llm("http://127.0.0.1:8091", "gemma-4-e4b"))
live = pipeline.Live(st, mid, d, partial(pipeline.sound_file, a.wav, speed=a.speed), a.vad, sp, tr, [], lambda m: said.append(m) if m["type"] == "error" else None, a.langs.split(","), record=False)
time.sleep(sec / a.speed + 1); live.record = True; live.stop_ev.set(); live.a.join(15); live.w.join(300)
S = st.sentences(mid); L = a.langs.split(","); D = sorted(live.delays); END = re.compile(r"[.!?。！？…]\s*$")
text = lambda s, k: s.get(k) or s.get(k + "_hans") or ""
wrong = [(s["id"], k) for s in S for k in L if text(s, k) and s["lang"] != k and engines.main(text(s, k), L) != k and not re.fullmatch(r"[\W\dA-Za-z]*", text(s, k))]
r = {"sentences": len(S), "warnings": sum(bool(s["warn"]) for s in S), "wrong_language": len(wrong), "unclear": sum(s["unclear"] for s in S), "typical_delay": round(D[len(D) // 2], 2), "p95_delay": round(D[int(.95 * (len(D) - 1))], 2), "slowest": round(D[-1], 2), "within_3s": f"{sum(x <= 3 for x in D)}/{len(D)}", "real_time": a.speed == 1, "errors": [m["text"] for m in said]}
print(json.dumps(r, ensure_ascii=False))
if a.out: json.dump({"summary": r, "wrong": wrong, "sentences": [{k: s[k] for k in ("t_start", "t_end", "lang", "original", "warn")} | {k: text(s, k) for k in L} for s in S]}, open(a.out, "w"), ensure_ascii=False, indent=1)
