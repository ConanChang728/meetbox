# Deck - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: Apache-2.0
"""What every app needs to know about the box: processor, memory, GPU, temperature, disk, and its lights. Python only, nothing to install.
This is the shared copy: apps take it from here (see shared.json)."""
import glob, os, pathlib, shutil, subprocess


def read(p):
    try: return pathlib.Path(p).read_text().strip()
    except (OSError, UnicodeDecodeError): return None


def num(p):
    try: return float(read(p))
    except (TypeError, ValueError): return None


def first(*patterns): return next((f for p in patterns for f in sorted(glob.glob(p))), "")


def board():
    dt = lambda n: (read(os.environ.get("DEVICE_TREE", "/proc/device-tree") + "/" + n) or "").replace("\0", " ").strip()
    rel = (read("/etc/nv_tegra_release") or "").split(","); l4t = rel[0].split()[1].lstrip("R") + "." + rel[1].split()[-1] if len(rel) > 1 else ""
    return {"board": dt("model") or "unknown board", "l4t": l4t}


class Sensors:
    def __init__(self):
        self.gpu = first("/sys/devices/platform/bus@0/*.gpu/load", "/sys/devices/platform/*.gpu/load")
        self.temp = {read(d + "/type"): d + "/temp" for d in glob.glob("/sys/class/thermal/thermal_zone*")}.get("tj-thermal", "")
        self.power = next((f[:-6] for f in glob.glob("/sys/class/hwmon/hwmon*/in*_label") if read(f) == "VDD_IN"), ""); self.cpu = None

    def read(self):
        g, t = num(self.gpu), num(self.temp); d = shutil.disk_usage(pathlib.Path.home())
        m = {l.split(":")[0]: int(l.split()[1]) / 1048576 for l in (read("/proc/meminfo") or "").splitlines() if l.startswith(("MemTotal", "MemAvailable"))}; total = m.get("MemTotal", 0)
        return {"mem_total": round(total, 1), "mem_used": round(total - m.get("MemAvailable", 0), 1), "gpu": None if g is None else round(g / 10), "temp": None if t is None else round(t / 1000),
                "disk_total": round(d.total / 1e9), "disk_free": round(d.free / 1e9)}

    def load(self):
        """% and watts, for one caller that asks again and again: the processor is measured since its last call."""
        r = self.read(); c = [int(x) for x in (read("/proc/stat") or "cpu 0 0 0 0 0").split("\n")[0].split()[1:9]]; new, old = (sum(c[3:5]), sum(c)), self.cpu; self.cpu = new
        v, a = (num(self.power + "_input"), num(self.power.replace("/in", "/curr") + "_input")) if self.power else (None, None)
        return {"cpu": round(100 * (1 - (new[0] - old[0]) / (new[1] - old[1])), 1) if old and new[1] > old[1] else None, "gpu": r["gpu"], "mem": round(100 * r["mem_used"] / r["mem_total"], 1) if r["mem_total"] else None, "temp": r["temp"], "power": round(v * a / 1e6, 1) if v and a else None}


class Lights:
    """System and Wi-Fi light. On for Wi-Fi = it shows the connection and blinks when sending, as the box sets it itself.
    The files belong to root: a throwaway container without network writes them, and gets only the one light."""
    def __init__(self, root=None):
        root = pathlib.Path(root or os.environ.get("DECK_LEDS", "/sys/class/leds")); self.f = {"box": root / "sys-led", "wifi": root / "wlan-led"}

    def on(self, k):
        v = [read(self.f[k] / x) for x in (("brightness",) if k == "box" else ("link", "tx", "rx"))]
        return None if any(x is None or not x.isdigit() for x in v) else any(x != "0" for x in v)

    def show(self): return {k: self.on(k) for k in self.f}

    def set(self, k, on):
        if self.on(k) is None: return False
        want = {"brightness": int(on)} if k == "box" else {"link": int(on), "tx": int(on), "rx": 0}
        try:
            for n, v in want.items(): (self.f[k] / n).write_text(str(v))
        except OSError:
            try: subprocess.run(["docker", "run", "--rm", "--pull=never", "--network", "none", "-v", f"{self.f[k].resolve()}:/led", "alpine:latest", "sh", "-c", " && ".join(f"echo {v} > /led/{n}" for n, v in want.items())], capture_output=True, timeout=30)
            except (OSError, subprocess.TimeoutExpired): return False
        return self.on(k) == bool(on)
