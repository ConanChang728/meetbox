# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
"""The two lights of the box that software can switch: system and Wi-Fi. Only these two are given to the app (MB_LED, MB_LED_WIFI in .env, compose.yaml).

The choice stays when MeetBox is off: an owner who sleeps beside the box does not want the light back. After a restart of the box
a light is on until MeetBox starts, which sets the choice again; the box's own start-up may switch the Wi-Fi light on a little later, so it is looked at again."""
import os, pathlib, threading


def read(f):
    try: t = f.read_text().strip()
    except OSError: return None
    return t != "0" if t.isdigit() else None


class Lights:
    KEY = {"box": "light", "wifi": "light_wifi"}  # in the settings

    def __init__(self, box, again=(5, 15, 30, 70)):
        self.box, self.lock, self.stop = box, threading.Lock(), threading.Event()
        self.f = {"box": pathlib.Path(os.environ.get("MB_LIGHT", "/srv/led")), "wifi": pathlib.Path(os.environ.get("MB_LIGHT_WIFI", "/srv/led-wifi"))}
        self.hold()
        if again: threading.Thread(target=lambda: [self.hold() for s in again if not self.stop.wait(s)], daemon=True).start()

    def hold(self):
        """Off again where the owner chose off."""
        with self.lock:
            for k in self.KEY:
                if self.box.models.saved(self.KEY[k]) == "off" and self.on(k): self.put(k, False)

    def on(self, k):
        """True, False, or None when this box has no such light. The Wi-Fi light shows the connection and blinks when sending: on means that it does this."""
        if k == "box": return read(self.f[k])
        v = [read(self.f[k] / x) for x in ("link", "tx", "rx")]; return None if None in v else any(v)

    def put(self, k, on):
        try:
            if k == "box": self.f[k].write_text("1" if on else "0")
            else:
                for x in ("link", "tx") if on else ("tx", "rx", "link"): (self.f[k] / x).write_text("1" if on else "0")  # on: as the box sets it itself
        except OSError: return False  # never a reason not to start
        return self.on(k) == on

    def set(self, k, on):
        """False when the light did not follow."""
        with self.lock:
            if self.on(k) is None or not self.put(k, on): return False
            self.box.models.save(self.KEY[k], "on" if on else "off"); return True

    def show(self): return {k: self.on(k) for k in self.KEY}
