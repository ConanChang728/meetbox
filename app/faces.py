# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
"""Boxes round faces in a camera picture or a recorded video. The model runs on the DLA only (folder face/), never on the graphics chip.
It works only while somebody looks at the picture. It finds faces, it does not know whose they are, and nothing is kept."""
import asyncio, json, os, socket, time
W, H, FPS, MOST, AHEAD = 480, 288, 2, 6, 1.5  # AHEAD: seconds the boxes of a film come before its picture


def place(): h, p = os.environ.get("MB_FACE", "127.0.0.1:8093").rsplit(":", 1); return h, int(p)


def ready():
    try: socket.create_connection(place(), 1).close(); return True
    except OSError: return False


def area(w, h):
    """The picture keeps its shape inside 480 x 288, with a grey border: faces at the edge are found better with it."""
    if not w or not h: w, h = 16, 9
    k = min(W / w, (H - 18) / h); a, b = min(W, round(w * k / 2) * 2), min(H - 18, round(h * k / 2) * 2)
    return (W - a) // 2, H - b, a, b


def boxes(found, a):
    """From the small picture to shares of the real one, cut at its edges."""
    x0, y0, w, h = a; out = []
    for _, x, y, bw, bh in found:
        l, t, r, b = max(0, (x - x0) / w), max(0, (y - y0) / h), min(1, (x + bw - x0) / w), min(1, (y + bh - y0) / h)
        if r - l > .005 and b - t > .005: out.append([round(v, 4) for v in (l, t, r - l, b - t)])
    return out


class Faces:
    def __init__(self, models): self.models, self.on, self.n = models, models.saved("face") != "off", 0; self.busy = 0.  # busy: ms the DLA worked for us

    def set(self, on): self.on = on; self.models.save("face", "on" if on else "off")

    async def watch(self, src, size, tell, start=None):
        """Send the faces of this picture until it ends, or until face detection is switched off. start: it is a film, played from this second; each answer tells its second."""
        if self.n >= MOST: return
        self.n += 1; p = w = None; a = area(*size); s = None
        try:
            r, w = await asyncio.wait_for(asyncio.open_connection(*place()), 3)
            p = await asyncio.create_subprocess_exec("ffmpeg", "-nostdin", "-loglevel", "quiet", "-threads", "1", *src, "-an", "-sn", "-vf", f"fps={FPS},scale={a[2]}:{a[3]},pad={W}:{H}:{a[0]}:{a[1]}:0x808080", "-pix_fmt", "bgr24", "-f", "rawvideo", "-",
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, limit=W * H * 3)
            n, t0 = 0, time.monotonic()
            while self.on:
                if start is not None: await asyncio.sleep(t0 + n / FPS - AHEAD - time.monotonic())
                b = await asyncio.wait_for(p.stdout.readexactly(W * H * 3), 20); w.write(b); await w.drain()
                s = json.loads(await asyncio.wait_for(r.readline(), 5)); self.busy += s.get("dla", s["ms"]); await tell({"t": round((start or 0) + n / FPS, 2), "faces": boxes(s["faces"], a)}); n += 1
        except (OSError, ValueError, asyncio.TimeoutError, asyncio.IncompleteReadError): pass  # the end of the film, no camera or no service: the page asks again
        finally:
            self.n -= 1
            if w: w.close()
            if p and p.returncode is None:
                p.kill(); await asyncio.shield(p.wait())
