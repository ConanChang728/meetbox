# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
"""Make one table from bench/results/*.json"""
import json, glob, os
from collections import Counter
from run_speech import kind
R = os.path.dirname(os.path.abspath(__file__)); print("| Model | Sound | Codes | Numbers | \"Do not\" | English words in Chinese |\n|---|---|---|---|---|---|")
for m in ("qwen", "qwen-hot", "whisper", "whisper-large", "whisper-translate"):
    f = f"{R}/results/{m}.json"
    if not os.path.exists(f): continue
    d = json.load(open(f))
    for c in ("clean", "snr10", "snr0"):
        ok, n = Counter(), Counter()
        for r in d["rows"]:
            if r["cond"] == c:
                for k, v in r["keys"].items():
                    if k == "drawing": continue
                    n[kind(k)] += 1; ok[kind(k)] += v
        print(f"| {m} | {c} | " + " | ".join(f"{ok[x]}/{n[x]}" for x in ("code", "number", "not", "word")) + " |")
    print(f"{m}: CPU time per second of sound here {d['cpu_rtf']:.2f}")
