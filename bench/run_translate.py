# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
"""Translation test with the test sentences. Usage: run_translate.py [URL] [MODEL] [NAME] [script|script_ja]
Defaults: http://127.0.0.1:8091 live. Rules check numbers, codes and "not"; a person must read the rest."""
import json, os, sys, time
R = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, R)
from app import checks, engines
url, model, name, LIST = (sys.argv[1:] + ["http://127.0.0.1:8091", "gemma-4-e4b", "", "script_ja"][len(sys.argv) - 1:])[:4]
L2 = "ja" if LIST == "script_ja" else "zh"
tr = engines.LlmTranslator(engines.Llm(url, model)); rows = []
tr.translate("Good morning.", L2)  # first call loads the model, not counted
for s in json.load(open(f"{R}/bench/{LIST}.json")):
    for to in {"en": [L2], L2: ["en"], "mix": ["en", L2]}[s["lang"]]:
        t = time.time(); out = checks.tidy_codes(tr.translate(s["text"], to)); sec = round(time.time() - t, 2)
        en, l2 = (out, s["text"]) if to == "en" else (s["text"], out)
        warn = checks.compare(en, l2, "en", L2) if s["lang"] != "mix" or to == "en" else ""
        if not out.strip(): warn = "Empty"
        elif engines.language(out, ("en", L2)) != to: warn = (warn + " Wrong or mixed language.").strip()
        rows.append({"id": s["id"], "to": to, "from": s["text"], "out": out, "warn": warn, "seconds": sec})
        print(f"{s['id']:2} > {to}  {sec:5.2f} s  {s['text']}\n          {out}" + (f"\n          !! {warn}" if warn else ""), flush=True)
w = sorted(r["seconds"] for r in rows)
print(f"\n{sum(not r['warn'] for r in rows)} of {len(rows)} passed the rules. Time per sentence: typical {w[len(w) // 2]} s, slowest {w[-1]} s")
json.dump({"model": name or model, "rows": rows}, open(f"{R}/bench/results/translate-{name or model}{LIST[6:]}.json", "w"), ensure_ascii=False, indent=1)
