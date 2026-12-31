# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
"""Plays the sound of a saved meeting on the monitor plugged into the box (HDMI). The page is the remote control."""
import glob, re, subprocess, threading, time, wave
import numpy as np
WAIT = 12  # seconds without a word from the page: it was closed, so the sound stops


def screen():
    """(device, name) of the monitor that takes sound now, or None. A sleeping monitor, or one showing another input, is not found."""
    try: t = subprocess.run(["amixer", "-c", "HDA", "contents"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired): return None
    m = re.search(r"name='HDMI/DP,pcm=(\d+) Jack'[^\n]*\n[^\n]*\n\s*: values=on", t)
    return (f"plughw:CARD=HDA,DEV={m[1]}", monitor()) if m else None


def monitor():
    """The name that the monitor gives itself."""
    for f in glob.glob("/sys/class/drm/card*-HDMI*/edid"):
        try:
            with open(f, "rb") as h: b = h.read()
        except OSError: continue
        for i in range(54, 126, 18):
            if b[i:i + 4] == b"\0\0\0\xfc": return b[i + 5:i + 18].decode("ascii", "replace").strip()
    return "HDMI monitor"


def louder(x):
    """4 times louder, as on the page; loud parts are rounded off instead of cracking."""
    return (np.tanh(x.astype(np.float32) / 32768 * 4) * 32000).astype("<i2")


class Player:
    def __init__(self, find=screen, program=("aplay", "-q", "-t", "raw", "-f", "S16_LE", "-c", "1")):
        self.find, self.program, self.lock = find, program, threading.Lock(); self.now = None

    def play(self, path, at):
        """Called again every few seconds: starts, moves, or only says that somebody still listens."""
        with self.lock:
            n = self.now
            if n and n["path"] == path and n["t"].is_alive() and abs(n["at"] + time.time() - n["t0"] - at) < .8: n["seen"] = time.time(); return n["name"]
            self._stop(); s = self.find()
            if not s: return None
            n = self.now = {"path": path, "at": at, "t0": time.time(), "seen": time.time(), "name": s[1], "end": threading.Event()}
            n["t"] = threading.Thread(target=self._run, args=(n, s[0]), daemon=True); n["t"].start(); return s[1]

    def stop(self):
        with self.lock: self._stop()

    def _stop(self):
        if self.now: self.now["end"].set(); self.now["t"].join(3); self.now = None

    def _run(self, n, dev):
        p = None
        try:
            with wave.open(n["path"]) as w:
                r = w.getframerate(); w.setpos(min(w.getnframes(), max(0, int(n["at"] * r))))
                p = subprocess.Popen([*self.program, "-r", str(r), "-D", dev, "--buffer-time=300000"], stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
                while not n["end"].is_set() and time.time() - n["seen"] < WAIT and (b := w.readframes(r // 10)):
                    p.stdin.write(louder(np.frombuffer(b, "<i2")).tobytes()); p.stdin.flush()
                else:
                    if not n["end"].is_set() and time.time() - n["seen"] < WAIT: p.stdin.close(); p.wait(5)
        except (OSError, subprocess.TimeoutExpired, wave.Error) as e: print("speaker:", type(e).__name__, str(e)[:100], flush=True)
        finally:
            if p and p.poll() is None: p.kill()
            if p: p.wait()
