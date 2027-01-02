# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: Apache-2.0
"""Finds the microphone by itself, as the box's own Sound settings do. A USB microphone goes first, then the 3.5 mm jack."""
import glob, os, re, subprocess, time
from . import pipeline
JACK = "3.5 mm jack"  # always in the list: the board does not tell whether something is plugged in
LOOK = 3  # seconds between two looks for a better microphone


def cards():
    """[(device, channels, name)], best first."""
    try: t = subprocess.run(["arecord", "-l"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired): return []
    usb, jack, rest = [], [], []
    for n, i, name, dev, kind in re.findall(r"^card (\d+): (\S+) \[(.*?)\], device (\d+): (.*)$", t, re.M):
        d = f"plughw:CARD={i},DEV={dev}"
        if "USB" in kind: usb.append((d, 1, name))
        elif i == "APE":
            if dev == "0": jack.append((d, 2, JACK))  # gives no sound in mono; the other 19 are not connected to anything
        else: rest.append((d, 1, name))
    return usb + rest + jack


def port(dev):
    """Where it is plugged in, in words."""
    i = re.search(r"CARD=([^,]+)", dev)[1]
    if i == "APE": return "Round plug on the box"
    for c in glob.glob("/sys/class/sound/card*"):
        try:
            with open(c + "/id") as f: same = f.read().strip() == i
        except OSError: continue
        p = re.search(r"/\d+-([\d.]+)(?:/[^/]*)?$", os.path.realpath(c + "/device")) if same else None
        if p: return "USB port " + p[1]
    return "USB"


class Finder:
    """want: the device the owner chose, "" = the best one. now: the device in use."""
    def __init__(self, want=""): self.want, self.now = want, None

    def pick(self, c): return next((m for m in c if m[0] == self.want), None) or next(iter(c), None)

    def better(self, m, c):
        """Another one to use instead of m? Never jumps between two good ones by itself."""
        n = self.pick(c); return n is not None and n[0] != m[0] and (n[0] == self.want or rank(n) < rank(m))

    def show(self):
        c = cards(); n = self.now or self.pick(c)
        return {"auto": not self.want, "name": n[2] if n else "", "list": [{"id": d, "name": x, "port": port(d), "now": n is not None and d == n[0], "want": d == self.want} for d, _, x in c]}

    def sound(self, stop):
        """Sound of the chosen microphone, else of the best. A change or a new one is used at once, also in a meeting."""
        while not stop.is_set():
            m = self.pick(cards()); t, w = time.time(), self.want
            if not m: raise RuntimeError("no microphone found")
            g = pipeline.microphone(m[0], stop, m[1]); self.now = m
            try:
                for b in g:
                    yield b
                    if time.time() - t >= LOOK or w != self.want:
                        t, w = time.time(), self.want
                        if self.better(m, cards()): break
            finally: g.close(); self.now = None


def rank(m): return 1 if m[2] == JACK else 0  # do not jump between two good ones
