# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
"""AI usage of the box, after the AI usage page of NVS. Read every second, averages stored once a minute, kept 7 days.

GPU is the graphics chip's own busy counter (the figure tegrastats shows as GR3D_FREQ): everything on the box together.
Speech and translation are the share of time their server was working for this app. The chip has no counter for each program,
so the split of the GPU between them is an estimate. No meeting content is stored here.
DLA is the share of time the face detection was working on it. The chip itself only tells whether the DLA has power, not how busy it is.

Meter: the figures of one meeting. They are kept for each finished meeting (table figures) for the average of earlier meetings."""
import bisect, glob, json, os, threading, time
from . import engines
KEEP_DAYS, WINDOW = 7, 5  # WINDOW: seconds of the live figures


def _read(p):
    try:
        with open(p) as f: return f.read().strip()
    except OSError: return None


def _num(p):
    try: return float(_read(p))
    except (TypeError, ValueError): return None


def _first(*patterns): return next((f for p in patterns for f in sorted(glob.glob(p))), "")


class Sensors:
    def __init__(self):
        self.gpu = _first("/sys/devices/platform/bus@0/*.gpu/load", "/sys/devices/platform/*.gpu/load")
        z = {_read(d + "/type"): d + "/temp" for d in glob.glob("/sys/class/thermal/thermal_zone*")}; self.temp = z.get("tj-thermal", "")
        self.dla = bool(glob.glob("/sys/devices/platform/bus@0/*host1x/*nvdla*")); self.power = next((f[:-6] for f in glob.glob("/sys/class/hwmon/hwmon*/in*_label") if _read(f) == "VDD_IN"), ""); self.cpu = None

    def read(self):
        r = {}; g, t = _num(self.gpu), _num(self.temp); r["gpu"] = None if g is None else g / 10; r["temp"] = None if t is None else t / 1000
        v, a = _num(self.power + "_input"), _num(self.power.replace("/in", "/curr") + "_input"); r["power"] = v * a / 1e6 if self.power and v and a else None
        m = {l.split(":")[0]: int(l.split()[1]) for l in (_read("/proc/meminfo") or "").splitlines() if l.startswith(("MemTotal", "MemAvailable"))}
        r["mem_total"], r["mem_used"] = m.get("MemTotal", 0) / 1048576, (m.get("MemTotal", 0) - m.get("MemAvailable", 0)) / 1048576
        c = [int(x) for x in (_read("/proc/stat") or "cpu 0 0 0 0 0").split("\n")[0].split()[1:9]]; idle, total = sum(c[3:5]), sum(c); old, self.cpu = self.cpu, (idle, total)
        r["cpu"] = 100 * (1 - (idle - old[0]) / (total - old[1])) if old and total > old[1] else None
        return r


def mean(v): v = [x for x in v if x is not None]; return round(sum(v) / len(v), 1) if v else None
def at(v, share): return v[int(share * (len(v) - 1))] if v else None

def middle(v): v = sorted(v); return round(v[len(v) // 2], 2) if v else None
FIG, SHORT = ("gpu", "peak", "dla", "dla_peak", "mem", "speech", "translate", "delay"), 60  # SHORT: meetings under this many seconds do not count


class Meter:
    """gpu, dla: middle value of 10-second averages; peak: 95 % of them are below; mem: GB of the whole box; speech, translate, delay: middle value in seconds."""
    def __init__(self):
        self.t0 = time.time(); self.rows = []
        for w in engines.WORK.values(): w.meeting = []

    def add(self, r): self.rows.append((r["gpu"], r["mem_used"], r["dla"]))

    def figures(self, delays):
        rows = self.rows[:]; g, d = (sorted(x for i in range(0, len(rows), 10) if (x := mean(r[n] for r in rows[i:i + 10])) is not None) for n in (0, 2))
        return {"gpu": at(g, .5), "peak": at(g, .95), "dla": at(d, .5), "dla_peak": at(d, .95), "mem": mean(r[1] for r in rows)} | {k: middle(w.meeting) for k, w in engines.WORK.items()} | {"delay": middle(delays)}


class Usage:
    def __init__(self, store, is_live, sensors=None, step=1.0, dla=None):
        self.store, self.is_live, self.s, self.step = store, is_live, sensors or Sensors(), step; self.rows, self.fine, self.meter = [], [], None; self.stop = threading.Event()
        self.dla = dla if getattr(self.s, "dla", False) else None; self.old = (time.time(), dla() if dla else 0)  # dla(): ms the DLA has worked since the start
        store.x("CREATE TABLE IF NOT EXISTS usage(ts REAL PRIMARY KEY, data TEXT)")
        threading.Thread(target=self.run, daemon=True).start()

    def dla_now(self):
        """% of the time since the last call. None: this box has no DLA."""
        if not self.dla: return None
        a, self.old = self.old, (time.time(), self.dla()); return min(100., (self.old[1] - a[1]) / 10 / max(.001, self.old[0] - a[0]))

    def sample(self):
        self.rows.append(self.s.read() | {"dla": self.dla_now()} | {"ts": time.time(), "live": bool(self.is_live())} | {k: w.total() for k, w in engines.WORK.items()})
        if m := self.meter: m.add(self.rows[-1])

    def run(self):
        last = ten = time.time()
        while not self.stop.wait(self.step):
            try:
                self.sample()
                if time.time() - ten >= 10: self.fine = self.fine[-359:] + [self.sum([r for r in self.rows if r["ts"] >= ten])]; ten = time.time()  # the last hour, for the live chart; not stored
                if time.time() - last >= 60: self.save([r for r in self.rows if r["ts"] >= last]); last = time.time()
                self.rows = self.rows[-600:]  # 10 minutes
            except Exception as e: print("usage:", e, flush=True)  # figures only: never stop anything

    def keep(self, mid, seconds, delays, names):
        """After a meeting. Too short, or nobody spoke: not counted."""
        m, self.meter = self.meter, None
        if m and mid and seconds >= SHORT and delays: self.store.x(f"INSERT OR REPLACE INTO figures(meeting_id,speech_model,translate_model,seconds,{','.join(FIG)}) VALUES({','.join('?' * (4 + len(FIG)))})", mid, *names, seconds, *map(m.figures(delays).get, FIG))

    def glance(self, delays, title="", demo=False):
        """This meeting, or else the last one, beside the average of the earlier ones, tests too, with any AI model. Longer meetings count more."""
        old = self.store.q("SELECT f.*, m.title FROM figures f LEFT JOIN meeting m ON m.id=f.meeting_id WHERE COALESCE(m.deleted,'')='' ORDER BY f.meeting_id DESC")  # a test without a meeting has a number below 0
        if m := self.meter: r = {"kind": "demo" if demo else "live", "title": title, "seconds": time.time() - m.t0, "now": m.figures(delays)}
        elif old and old[0]["meeting_id"] > 0: x = old.pop(0); r = {"kind": "last", "title": x["title"], "seconds": x["seconds"], "now": {k: x[k] for k in FIG}}
        else: r = {"kind": "none", "title": "", "seconds": 0, "now": dict.fromkeys(FIG)}
        def avg(k): v = [(x[k], x["seconds"]) for x in old if x[k] is not None]; return round(sum(a * s for a, s in v) / sum(s for _, s in v), 2) if v else None
        return r | {"avg": {k: avg(k) for k in FIG}, "count": len(old), "total": sum(x["seconds"] for x in old)}

    def sum(self, rows):
        if not rows: return None
        span = rows[-1]["ts"] - rows[0]["ts"]; r = {k: mean(x[k] for x in rows) for k in ("gpu", "dla", "cpu", "temp", "power", "mem_used", "mem_total")}
        return r | {k: round(min(100, 100 * (rows[-1][k][0] - rows[0][k][0]) / span), 1) if span > 0 else 0 for k in engines.WORK} | {"ts": rows[-1]["ts"], "live": sum(x["live"] for x in rows) * 2 > len(rows)}

    def save(self, rows):
        r = self.sum(rows)
        if r: self.store.x("INSERT OR REPLACE INTO usage VALUES(?,?)", r["ts"], json.dumps(r)); self.store.x("DELETE FROM usage WHERE ts<?", time.time() - KEEP_DAYS * 86400)

    def now(self):
        rows = self.rows[:]; return self.sum([r for r in rows if r["ts"] >= time.time() - WINDOW - 1])

    def recent(self):
        """GPU of the last 10 minutes, one figure for 10 seconds."""
        d = {}
        for r in self.rows[:]: d.setdefault(int(r["ts"] // 10), []).append(r["gpu"])
        return [mean(v) for _, v in sorted(d.items())]

    def report(self, hours, ma):
        """ma: hours of the moving average of the GPU, 0 = off."""
        t = time.time(); since = t - hours * 3600; every = [json.loads(r["data"]) for r in self.store.q("SELECT data FROM usage WHERE ts>=? ORDER BY ts", since - ma * 3600)]
        g = [(r["ts"], r["gpu"]) for r in every if r["gpu"] is not None]; ts = [x[0] for x in g]; add = [0.]
        for _, v in g: add.append(add[-1] + v)

        def avg(x): i, j = bisect.bisect_left(ts, x - ma * 3600), bisect.bisect_right(ts, x); return round((add[j] - add[i]) / (j - i), 1) if ma and j > i else None
        rows = [r for r in every if r["ts"] >= since]; n = max(1, len(rows) // 360); rows = rows[::n]  # about 360 points on the chart
        fine = self.fine[:]; now = self.now()
        if hours == 1 and fine: rows = [r for r in rows if r["ts"] < fine[0]["ts"] - 10] + [r for r in fine if r["ts"] >= since]
        if now and (not rows or now["ts"] > rows[-1]["ts"]): rows.append(now)  # the line always ends at this moment
        chart = [{"ts": round(r["ts"]), "gpu": r["gpu"], "dla": r.get("dla"), "gpu_ma": avg(r["ts"]), "mem": round(100 * r["mem_used"] / r["mem_total"], 1) if r["mem_total"] else None, "temp": r["temp"]} for r in rows]
        return {"now": now, "series": chart, "calls": {k: w.speed() for k, w in engines.WORK.items()}}
