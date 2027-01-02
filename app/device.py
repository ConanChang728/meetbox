# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: Apache-2.0
"""Settings > Device: the same page in all apps of the box. It and its figures come from the Deck on this box (MB_DECK), by a fixed list of addresses.

On a box without the Deck the copy in the folder shared/ does the work. It starts only when the Deck stays away, so that nothing is measured twice,
and not for the few seconds of a restart of the Deck. /api/light is never passed on: the Deck itself calls it while our call to it still waits."""
import ipaddress, json, os, pathlib, re, threading
import httpx
from shared.device import Device
GET = ("state", "summary", "usage", "alerts", "disks", "settings")
PAGE = pathlib.Path(__file__).resolve().parent.parent / "shared/device-page.js"
JS, JSON = "text/javascript; charset=utf-8", "application/json"


def alone(host):
    """Only this box or its Tailscale network can open MeetBox. Everything else (MB_HOST empty = every network) is open to strangers, there is no login."""
    try: a = ipaddress.ip_address(host or "0.0.0.0")
    except ValueError: return host == "localhost"
    return a.is_loopback or a in ipaddress.ip_network("100.64.0.0/10")


def hide(settings):
    """The settings without the name of the Wi-Fi and without addresses. Of the text only what we know stays: speed and signal."""
    p = settings.get("ports")
    if p: settings = settings | {"ports": [{"name": x.get("name"), "up": x.get("up"), "ip": "Connected" if x.get("up") else "", "text": m[0] if (m := re.search(r"(signal \d+ %|[\d.]+ [GM]bit/s)$", x.get("text") or "")) else ""} for x in p]}
    return settings


class Shared:
    def __init__(self, folder, lights, url=None, every=10, misses=3):
        self.folder, self.lights, self.every, self.misses = folder, lights, every, misses; self.own, self.lock, self.stop = None, threading.Lock(), threading.Event()
        url = os.environ.get("MB_DECK", "http://127.0.0.1:8080") if url is None else url; self.web = httpx.Client(base_url=url, trust_env=False) if url else None
        if self.web: threading.Thread(target=self.watch, daemon=True).start()
        else: self.begin()  # MB_DECK= : never ask for a Deck

    def begin(self):
        with self.lock:
            if not self.own and not self.stop.is_set():
                own = Device(str(self.folder), lambda: ["MeetBox"], lights=self.lights); own.start(); self.own = own

    def watch(self):
        """Until the Deck was away several times in a row. Then our own copy measures; the Deck still goes first when it comes back."""
        n = 0
        while n < self.misses:
            n = 0 if self.deck("GET", "state", sec=5) else n + 1
            if n < self.misses and self.stop.wait(self.every): return
        try: self.begin()
        except Exception as e: print("device:", type(e).__name__, e, flush=True)  # figures only: never stop anything

    def deck(self, method, what, query="", body=None, sec=15):
        """(code, answer, type) or None: no Deck, or something else has its port."""
        if not self.web: return None
        try: r = self.web.request(method, ("/shared/" if what == PAGE.name else "/shared/device/") + what + ("?" + query if query else ""), content=body, timeout=httpx.Timeout(sec, connect=2), headers={"x-deck": "1"} | ({"content-type": JSON} if body else {}))
        except httpx.HTTPError: return None
        return (r.status_code, r.content, r.headers.get("content-type", JSON)) if r.headers.get("x-deck") == "1" else None

    def page(self): return self.deck("GET", PAGE.name, sec=4) or (200, PAGE.read_bytes(), JS)

    def get(self, what, query="", full=False):
        r = self.deck("GET", what, query)
        if not r:
            if not self.own: return 503, b'{"error": "The device does not answer yet"}', JSON
            c, a = self.own.answer(what, query); r = c, json.dumps(a).encode(), JSON
        if what == "settings" and not full:
            try: r = r[0], json.dumps(hide(json.loads(r[1]))).encode(), JSON
            except (ValueError, AttributeError, TypeError): return 502, b'{"error": "The device did not answer as expected"}', JSON  # never pass on what could not be read
        return r

    def light(self, which, on):
        b = {"which": which, "on": on}
        if r := self.deck("POST", "light", body=json.dumps(b).encode(), sec=60): return r
        c, a = (200, self.lights.show()) if self.lights.set(which, on) else (409, {"error": "The light could not be switched"}); return c, json.dumps(a).encode(), JSON

    def close(self): self.stop.set()
