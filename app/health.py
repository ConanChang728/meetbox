# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: Apache-2.0
"""Hourly check of the parts a meeting needs, after the health check of NVS. It only looks and reports, it never restarts or changes anything.

Without a meeting the two AI models get a tiny real job (one spoken sentence, one translation). In a meeting they are left alone and
the caption delay is read instead. Nothing a person said is stored here."""
import json, pathlib, shutil, threading, time, wave
import numpy as np
from .mic import JACK
EVERY, FIRST, KEEP = 3600, 90, 30 * 86400  # seconds
SOUND = pathlib.Path(__file__).parent / "check.wav"  # a computer voice: "Good morning. Let's start the daily site meeting."
OK, WARN, BAD = "ok", "warning", "problem"


class Health:
    def __init__(self, box, first=FIRST):
        self.box, self.first, self.lock = box, first, threading.Lock(); self.stop = threading.Event(); self.errors = []
        box.store.x("CREATE TABLE IF NOT EXISTS health(ts REAL PRIMARY KEY, overall TEXT, data TEXT)")
        threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        wait = self.first
        while not self.stop.wait(wait):
            try: self.run()
            except Exception as e: print("health:", type(e).__name__, str(e)[:120], flush=True)
            wait = EVERY - time.time() % EVERY + 5  # on the hour

    def told(self, text): self.errors = (self.errors + [(time.time(), text)])[-50:]  # every fault message that was shown on the page

    # ---- the checks: each gives (state, text)
    def speech(self):
        b = self.box
        if b.live: return OK, "Working in a meeting now"
        if b.models.speech is None: return BAD, "No speech model"
        with wave.open(str(SOUND)) as w: x = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768
        t = time.time(); r = b.models.speech.text(x, ()); s = time.time() - t
        if "meeting" not in r.lower(): return BAD, f"It answers, but the text is wrong: “{r[:60]}”"
        return (WARN if s > 3 else OK), f"Test sentence understood in {s:.1f} s"

    def translation(self):
        b = self.box
        if b.live:
            d = sorted(b.live.delays[-20:]); m = d[len(d) // 2] if d else 0; return (WARN if m > 5 else OK), f"Working in a meeting now, caption delay {m:.1f} s" if d else "Working in a meeting now"
        b.models.find_translator(); t = time.time(); r = b.models.tr.translate("Close valve V-117.", "ja"); s = time.time() - t
        if not r: return BAD, "Not connected"
        if "117" not in r: return BAD, f"It answers, but the text is wrong: “{r[:60]}”"
        return (WARN if s > 5 else OK), f"Test sentence translated in {s:.1f} s"

    def microphone(self):
        n = self.box.mic_name()
        if n == JACK: return WARN, "No USB microphone found. The box cannot tell if something is plugged into its 3.5 mm jack. Try it: Start, then Microphone test"
        return (OK, n) if n else (WARN, "No microphone found. Plug one in before the next meeting")

    def disk(self):
        d = shutil.disk_usage(self.box.data); g = d.free / 1e9; return (BAD if g < 2 else WARN if g < 10 else OK), f"{g:.0f} GB free" + (". A meeting needs 2 GB to start" if g < 10 else "")

    def memory(self):
        r = self.box.usage.now() or self.box.usage.s.read(); f = r["mem_total"] - r["mem_used"]; return (BAD if f < .7 else WARN if f < 1.5 else OK), f"{f:.1f} of {r['mem_total']:.1f} GB free"

    def temperature(self):
        t = (self.box.usage.now() or self.box.usage.s.read())["temp"]
        return (OK, "No sensor") if t is None else ((BAD if t >= 95 else WARN if t >= 85 else OK), f"{t:.0f} °C")

    def minutes(self):
        """Of the last 24 hours: still not written, or empty although somebody spoke."""
        r = self.box.store.q("""SELECT title, status, t0+seconds AS ended, minutes_en||minutes_ja||minutes_zh AS text FROM meeting m WHERE record=1 AND deleted='' AND status!='live' AND t0>?
            AND EXISTS(SELECT 1 FROM sentence s WHERE s.meeting_id=m.id AND s.unclear=0 AND s.original!='')""", time.time() - 86400)
        slow = [m["title"] for m in r if m["status"] == "working" and time.time() - m["ended"] > 1800]; empty = [m["title"] for m in r if m["status"] != "working" and not m["text"].strip()]
        if slow: return WARN, "Not ready after 30 minutes: " + ", ".join(slow)
        if empty: return WARN, "Empty: " + ", ".join(empty) + ". Open the meeting and press Write the minutes again"
        return OK, f"{len(r)} meeting{'s' * (len(r) != 1)} with text in 24 hours, none without minutes"

    def database(self):
        r = self.box.store.q("PRAGMA quick_check")[0]["quick_check"]; return (OK, "No damage") if r == "ok" else (BAD, "Damaged: " + r[:80])

    def messages(self):
        e = [t for at, t in self.errors if at > time.time() - EVERY]; return (OK, "None in the last hour") if not e else (WARN, f"{len(e)} in the last hour. Last: {e[-1][:140]}")

    LIST = (("Speech to text", speech), ("Translation", translation), ("Microphone", microphone), ("Minutes", minutes), ("Disk", disk), ("Memory", memory), ("Temperature", temperature), ("Meeting data", database), ("Fault messages", messages))

    def run(self):
        with self.lock:
            out = []
            for name, f in self.LIST:
                try: s, t = f(self)
                except Exception as e: s, t = BAD, f"No answer ({type(e).__name__})"
                out.append({"name": name, "state": s, "text": t})
            all_ = BAD if any(c["state"] == BAD for c in out) else WARN if any(c["state"] == WARN for c in out) else OK; old = self.last()
            self.box.store.x("INSERT OR REPLACE INTO health VALUES(?,?,?)", time.time(), all_, json.dumps(out, ensure_ascii=False)); self.box.store.x("DELETE FROM health WHERE ts<?", time.time() - KEEP)
            was = {c["name"]: c["state"] for c in old["checks"]} if old else {}
            for c in out:
                if c["state"] == BAD and was.get(c["name"]) != BAD: self.box.send({"type": "error", "text": f"Health check: {c['name']}: {c['text']}", "health": 1})
            return self.show()

    def last(self):
        r = self.box.store.q("SELECT * FROM health ORDER BY ts DESC LIMIT 1"); return {"ts": r[0]["ts"], "overall": r[0]["overall"], "checks": json.loads(r[0]["data"])} if r else None

    def show(self):
        """The last check, and each check of the last 7 days that was not fine."""
        r = self.box.store.q("SELECT * FROM health WHERE ts>? ORDER BY ts DESC", time.time() - 7 * 86400)
        return {"last": self.last(), "count": len(r), "bad": [{"ts": x["ts"], "overall": x["overall"], "checks": [c for c in json.loads(x["data"]) if c["state"] != OK]} for x in r if x["overall"] != OK][:50]}
