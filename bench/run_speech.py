# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
"""Speech test. Usage: run_speech.py qwen|qwen-hot|whisper|whisper-large|whisper-translate MODEL_DIR AUDIO_DIR [script|script_ja]
Scores the parts that matter on site: codes, numbers, 'do not' and English words inside Chinese."""
import sys, json, os, re, time, soundfile as sf
R = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, R)
from app import checks
LIST = sys.argv[4] if len(sys.argv) > 4 else "script"
S = json.load(open(f"{R}/bench/{LIST}.json"))
# Japanese people say these English words the Japanese way, so katakana is also right
ALSO = {"owner": "オーナー", "approve": "アプルーブ", "changeorder": "チェンジオーダー", "inspectionreport": "インスペクションレポート"}
HOT = "P-304,V-117,T-201,valve,manager,schedule,concrete,inspection report,owner,change order,approve,焊接,吊装"


def kind(k):
    if re.fullmatch(r"[A-Z]\d+", k): return "code"
    if re.fullmatch(r"[\d.]+", k): return "number"
    if k in ("not", "不要", "不能"): return "not"
    return "word"


def hit(k, t, lang):
    n = re.sub(r"[\s\W_]+", "", t).lower(); q = kind(k)
    if q == "code": return k in checks.codes(t)
    if q == "number": return float(k) in checks.numbers(t)
    if q == "not": return bool(checks.NEG_EN.search(t) or (checks.NEG_JA if LIST == "script_ja" else checks.NEG_ZH).search(t))
    return k.lower() in n or ALSO.get(k, "\0") in n


if __name__ == "__main__":
    import sherpa_onnx as so
    mode, d, au = sys.argv[1:4]; w = "large-v3" if "large" in mode else "medium"
    if d.startswith("http"):  # a server, for example the graphics chip: run_speech.py gpu-0.6b http://127.0.0.1:8092 ...
        from app import engines; import numpy as np; srv = engines.HttpSpeech(d); srv.text(np.zeros(16000, np.float32)); t0 = time.time()
    elif mode.startswith("qwen"): r = so.OfflineRecognizer.from_qwen3_asr(conv_frontend=f"{d}/conv_frontend.onnx", encoder=f"{d}/encoder.int8.onnx", decoder=f"{d}/decoder.int8.onnx", tokenizer=f"{d}/tokenizer", num_threads=2, hotwords=HOT if mode == "qwen-hot" else "")
    else: r = so.OfflineRecognizer.from_whisper(encoder=f"{d}/{w}-encoder.int8.onnx", decoder=f"{d}/{w}-decoder.int8.onnx", tokens=f"{d}/{w}-tokens.txt", num_threads=2, language="", task="translate" if "translate" in mode else "transcribe")
    out = []; sec = 0; t0 = time.time()
    for cond in ("clean", "snr10", "snr0"):
        for s in S:
            x, fs = sf.read(f"{au}/{s['id']:02d}_{cond}.wav", dtype="float32"); sec += len(x) / fs
            if d.startswith("http"): assert fs == 16000; t = srv.text(x)
            else: st = r.create_stream(); st.accept_waveform(fs, x); r.decode_stream(st); t = st.result.text.strip()
            out.append({"id": s["id"], "cond": cond, "lang": s["lang"], "text": t, "keys": {k: hit(k, t, s["lang"]) for k in s["keys"]}})
            print(cond, s["id"], t, [k for k, v in out[-1]["keys"].items() if not v], flush=True)
    json.dump({"mode": mode, "cpu_rtf": (time.time() - t0) / sec, "rows": out}, open(f"{R}/bench/results/{mode}{LIST[6:]}.json", "w"), ensure_ascii=False, indent=1)
