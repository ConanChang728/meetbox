# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: Apache-2.0
"""Meeting box web server. PoC: no login, so use it only on the box's own network."""
import asyncio, json, os, pathlib, shutil, threading, time, wave
import numpy as np
from contextlib import asynccontextmanager
from functools import partial
from typing import Annotated, Literal
import websockets
from fastapi import Body, FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, Response
from pydantic import AfterValidator, BaseModel, Field
from . import VERSION, cameras, device, faces, folders, health, licenses, light, engines, mic, minutes, models, papers, pipeline, usage, speaker
from .recorder import Finish, Recorder, found, hide
from .store import Locked, Store
ROOT = pathlib.Path(__file__).resolve().parent.parent
E = os.environ.get

player = speaker.Player(); finder = mic.Finder(); DEMO_GAP = 3  # seconds of silence before the demo recording starts over


def build(store):
    """Return (models, model for minutes, sound source, microphone name)."""
    sp = engines.HttpSpeech(u, E("MB_SPEECH_MODEL", "speech")) if (u := E("MB_SPEECH_URL")) else None
    mo = models.Models(store, E("MB_MODELS", ROOT / "models"), E("MB_MODEL_LIST", ROOT / "models.json"), speech=sp)
    a = E("MB_AUDIO") or "auto"; finder.want = mo.saved("mic") or ""
    src = partial(pipeline.sound_file, a[5:], speed=float(E("MB_SPEED", "1"))) if a.startswith("file:") else finder.sound if a == "auto" else partial(pipeline.microphone, a, channels=int(E("MB_AUDIO_CHANNELS") or 1))
    return mo, (lambda: getattr(mo.tr, "llm", None)), src, a


def once(v):
    if len(set(v)) != len(v): raise ValueError("Choose each language once")
    return v
Lang = Literal["en", "zh", "ja"]; Langs = Annotated[list[Lang], Field(min_length=1, max_length=3), AfterValidator(once)]
class StartIn(BaseModel):
    template: str = Field("daily", pattern="^(daily|visit)$"); title: str = Field(min_length=1, max_length=80); audio_only: bool = True; langs: Langs = ["en", "ja"]; record: bool = True; camera: int = Field(0, ge=0); demo: int = 0  # camera 0 = the first one; a saved meeting whose sound is played instead of the microphone
class CamIn(BaseModel):
    type: Literal["ip", "usb", "test"] = "ip"; name: str = Field("", max_length=40); address: str = Field(max_length=120); user: str = Field("", max_length=80); password: str = Field("", max_length=120); main: str = Field("", max_length=320); sub: str = Field("", max_length=320)
class TermIn(BaseModel):
    en: str = Field(min_length=1, max_length=80); zh: str = Field("", max_length=80); ja: str = Field("", max_length=80); note: str = Field("", max_length=80)


class Box:
    def __init__(self):
        self.data = pathlib.Path(E("MB_DATA", ROOT / "data")); (self.data / "meetings").mkdir(parents=True, exist_ok=True)
        self.store = Store(str(self.data / "meetbox.db")); self.store.recover()
        self.models, self.llm, self.src, self.mic = build(self.store); self.cams = cameras.Cameras(self.data, E("MB_CAMERA", "")); self.finish = Finish(); self.faces = faces.Faces(self.models)
        self.muted = False; self.live = self.rec = self.mid = None; self.t0 = 0; self.socks = set(); self.loop = None; self.lock = asyncio.Lock()
        self.test = None  # (thread, stop) of the microphone test
        self.writer = minutes.Writer(self.store, self.llm, lambda: self.live is not None, self.send)
        self.usage = usage.Usage(self.store, lambda: self.live is not None, dla=lambda: self.faces.busy); self.health = health.Health(self); self.folders = folders.Folders(self); self.lights = light.Lights(self); self.device = device.Shared(self.data / "device", self.lights)

    def mic_name(self):
        if self.mic == "auto": return finder.show()["name"]
        return "test file" if self.mic.startswith("file:") else mic.JACK if "CARD=APE" in self.mic else self.mic

    def send(self, d):
        if d["type"] == "error" and "health" not in d and (h := getattr(self, "health", None)): h.told(d["text"])
        if self.loop and not self.loop.is_closed(): self.loop.call_soon_threadsafe(lambda: [q.put_nowait(d) for q in self.socks if q.qsize() < 500])

    def folder(self, mid): return self.data / "meetings" / str(mid)

    def test_on(self, sec):
        """Microphone test: only how loud it is goes to the page. Nothing is kept or read."""
        self.test_off(); stop = threading.Event()
        def run():
            end = time.time() + sec; loud = []; err = ""
            try:
                for x in self.src(stop=stop):
                    loud.append(float(np.sqrt(((x.astype(np.float32) / 32768) ** 2).mean())))
                    if len(loud) == 3: self.send({"type": "level", "v": round(min(100, 400 * max(loud)), 1)}); loud = []
                    if time.time() > end or stop.is_set(): break
            except (RuntimeError, OSError) as e: err = str(e)
            finally: stop.set(); self.send({"type": "level", "v": 0}); self.send({"type": "mictest", "error": err})
        th = threading.Thread(target=run, daemon=True); self.test = (th, stop); th.start()

    def test_off(self):
        t, self.test = self.test, None
        if t: t[1].set(); t[0].join(5)

    def start(self, b):
        self.test_off()
        src = lambda ev: self.src(stop=ev)
        if b.demo:
            if not (o := self.store.meeting(b.demo)) or o["deleted"]: raise HTTPException(404, "This meeting does not exist")
            w = self.folder(b.demo) / "audio.wav"
            if not w.is_file(): raise HTTPException(404, "This meeting has no sound to play")
            with wave.open(str(w)) as x: sec = x.getnframes() / x.getframerate()
            if sec < 1: raise HTTPException(409, "The sound of this meeting is too short")
            self.tape = pipeline.Tape(); src = partial(pipeline.sound_file, str(w), again=DEMO_GAP, tape=self.tape)
        self.models.find_speech(); self.models.find_translator(); self.usage.meter = usage.Meter()
        mid = self.store.start(b.title, b.template, b.audio_only or not b.record, b.langs, b.record); f = self.folder(mid)
        if b.record: f.mkdir(parents=True, exist_ok=True)
        try: self.live = pipeline.Live(self.store, mid, f, src, E("MB_VAD", str(ROOT / "models/silero_vad.onnx")), self.models.speech, self.models.tr, self.store.q("SELECT * FROM term"), self.send, b.langs, b.record, self.muted and not b.demo, self.tape if b.demo else None)
        except Exception:
            self.usage.meter = None
            if b.record: self.store.set(mid, status="draft")
            else: self.store.forget(mid)
            raise
        self.after = 0; self.camid = 0; films = self.films(b.demo) if b.demo else []; self.mid, self.t0, self.demo = mid, time.time(), {"demo": sec + DEMO_GAP, "demo_of": b.demo, "demo_url": f"/media/{b.demo}/audio.wav", "video": [{"url": f"/media/{b.demo}/{v['file']}", "offset": v["offset"]} for v in films]} if b.demo else {"demo": 0, "demo_of": 0}
        if not b.record: return
        for v in films:  # a demo is a meeting of its own: it gets the picture too, without using more disk (the same file under a second name)
            try: os.link(self.folder(b.demo) / v["file"], f / v["file"]); self.store.x("INSERT INTO media(meeting_id,kind,file,offset) VALUES(?,?,?,?)", mid, "video", v["file"], v["offset"])
            except OSError: pass
        self.store.x("INSERT INTO media(meeting_id,kind,file) VALUES(?,?,?)", mid, "audio", "audio.wav")
        if self.cams.get(b.camera) and not b.audio_only:
            self.camid = self.cams.get(b.camera)["id"]; self.rec = Recorder(self.cams.url(b.camera), f, self.t0, lambda n, o: self.store.x("INSERT INTO media(meeting_id,kind,file,offset) VALUES(?,?,?,?)", mid, "video", n, o), lambda t: self.send({"type": "error", "text": t}))

    def names(self): return self.models.speech.name, self.models.tr.name

    def glance(self):
        l, mid = self.live, self.mid; t = self.store.q("SELECT title FROM meeting WHERE id=?", mid) if l and mid else []
        return self.usage.glance(l.delays[:] if l else [], t[0]["title"] if t else "", bool(l and self.demo["demo"]))

    def films(self, mid): return self.store.q("SELECT file,offset FROM media WHERE meeting_id=? AND kind='video' ORDER BY offset", mid)

    def seek(self, at):
        """Play the recording from this second. The captions start again there; nothing of a demo is kept anyway."""
        for v in self.films(self.mid):  # its sound is no longer in one piece, so the picture would not fit
            (self.folder(self.mid) / v["file"]).unlink(missing_ok=True)
        self.store.x("DELETE FROM media WHERE meeting_id=? AND kind='video'", self.mid)
        self.live.jump(); self.tape.to = at; self.t0 = time.time() - at
        self.after = self.store.q("SELECT MAX(id) i FROM sentence")[0]["i"] or 0; self.send({"type": "seek", "at": at, "after": self.after})

    def camera_off(self):
        if self.rec: self.rec.stop(); self.rec = None
        self.camid = 0; self.store.set(self.mid, audio_only=1)

    def stop(self):
        mid, sec = self.mid, time.time() - self.t0
        if self.rec: self.rec.stop(); self.rec = None
        v = self.films(mid)
        l, demo = self.live, self.demo["demo"]; keep, names, late = l.record, self.names(), l.delays; l.stop()
        if demo: sec = l.kept or l.seconds; self.store.cut_off(mid, sec)  # a demo is a meeting of its own. The recording starts over until Stop: only the first time is kept
        took = {k: usage.middle(w.meeting) for k, w in engines.WORK.items()}; self.usage.keep(mid if keep and not demo else None, sec, late, names); self.live = None; self.mid = None; self.muted = False  # the next meeting starts with the microphone on
        if not keep: self.store.forget(mid); return None
        self.store.set(mid, status="working", seconds=sec, t_speech=took["speech"], t_translate=took["translate"]); self.writer.wake.set()
        if v: self.finish.start(mid, self.folder(mid), [(x["file"], x["offset"]) for x in v], lambda: self.send({"type": "minutes", "id": mid}))
        return mid

    def state(self):
        if not self.live: return None
        m = self.store.q("SELECT id,title,template,audio_only,langs,record FROM meeting WHERE id=?", self.mid)[0]
        m["langs"] = m["langs"].split(",")
        if not self.cams.items: m["audio_only"] = 1
        return m | {"elapsed": time.time() - self.t0, "sentences": [s for s in self.store.sentences(self.mid) if s["id"] > self.after][-300:], "muted": self.live.muted, "camera": self.camid} | self.demo


box: Box = None
@asynccontextmanager
async def life(app):
    global box
    box = Box(); box.loop = asyncio.get_running_loop(); yield
    box.usage.stop.set(); box.health.stop.set(); box.folders.stop.set(); box.folders.wake.set(); box.lights.stop.set(); box.device.close(); player.stop(); box.test_off()
    if box.live: await asyncio.to_thread(box.stop)
    box.cams.close()
app = FastAPI(lifespan=life, docs_url=None, redoc_url=None)


def need(mid):
    m = box.store.meeting(mid)
    if not m or m["deleted"]: raise HTTPException(404, "This meeting does not exist")
    return m | {"copy_note": box.folders.note.get(mid, "")}


@app.get("/api/state")
def state(): return {"app": "meetbox", "live": box.state(), "muted": box.muted, "faces": box.faces.on}


@app.get("/api/licenses")
def license_list(): return licenses.listing()
@app.get("/api/licenses/{i}")
def license_text(i: int):
    if not 0 <= i < len(licenses.items()): raise HTTPException(404, "This part does not exist")
    return {"text": licenses.text(i)}


@app.get("/api/title")
def title(): return {"title": box.store.next_title()}
@app.get("/api/mic")
def mic_now():
    n = box.mic_name(); return finder.show() | {"fixed": False} if box.mic == "auto" else {"auto": False, "fixed": True, "name": n, "list": [{"id": "", "name": n, "port": "", "now": True, "want": True}]}
@app.post("/api/mic")
def mic_choose(id: str = Body(embed=True, max_length=80)):
    """Choose a microphone, also in a meeting. "" = the box finds the best one."""
    if box.mic != "auto": raise HTTPException(409, "The microphone is fixed in the settings file of the box")
    if id and id not in [m[0] for m in mic.cards()]: raise HTTPException(404, "This microphone is not connected")
    finder.want = id; box.models.save("mic", id); return mic_now()
@app.post("/api/mic/test")
async def mic_test(on: bool = Body(embed=True)):
    async with box.lock:
        if on:
            idle()
            if box.muted: raise HTTPException(409, "The microphone is muted")
        await asyncio.to_thread(*((box.test_on, 20) if on else (box.test_off,))); return {"on": on}
@app.get("/api/out")
def out():
    s = speaker.screen(); return {"screen": s[1] if s else ""}
@app.post("/api/out")
def out_play(meeting: int = Body(ge=0), at: float = Body(0, ge=0, le=1e6)):
    """Play a meeting on the HDMI monitor of the box. meeting 0 = stop."""
    if not meeting: player.stop(); return {"screen": ""}
    f = box.folder(meeting) / "audio.wav"
    if not f.is_file(): raise HTTPException(404, "This meeting has no sound to play")
    if not (n := player.play(str(f), at)): raise HTTPException(409, "The HDMI monitor is off, or shows another input")
    return {"screen": n}
@app.get("/api/camera")
def camera(id: int = Query(0, ge=0)): return {"found": found(box.cams.url(id))}


@app.get("/api/cameras")
def camera_list(): return box.cams.show()
@app.post("/api/cameras/find")
def camera_find(): return cameras.find()
@app.post("/api/cameras/connect")
def camera_connect(b: CamIn, id: int = Query(0, ge=0)):
    """The camera tells its name and streams. The answer never holds the login."""
    try: return box.cams.connect(b.model_dump(), id)
    except ValueError as e: raise HTTPException(400, str(e))
@app.post("/api/cameras")
async def camera_add(b: CamIn): await job(box.cams.put, b.model_dump()); return box.cams.show()
@app.put("/api/cameras/{i}")
async def camera_edit(i: int, b: CamIn): await job(box.cams.put, b.model_dump(), i); return box.cams.show()
@app.delete("/api/cameras/{i}")
async def camera_delete(i: int): await job(box.cams.delete, i); return box.cams.show()


@app.websocket("/live/{i}/{q}")
async def live_picture(s: WebSocket, i: int, q: Literal["main", "sub"]):
    """The camera picture for the page. Only passed on, nothing is converted."""
    if (o := s.headers.get("origin")) and o.split("//")[-1] != s.headers.get("host"): return await s.close(1008)
    await s.accept()
    if not i or not box.cams.get(i): return await s.close(4004)
    try:
        async with websockets.unix_connect(box.cams.sock, f"ws://go2rtc/api/ws?src={i}_{q}", max_size=None, compression=None, max_queue=64) as w:
            async def up():
                m = await s.receive_json(); await w.send(json.dumps({"type": "mse", "value": str(m.get("value", ""))[:300]}))  # nothing else is passed on
                while True: await s.receive_text()
            async def down():
                async for m in w: await (s.send_bytes(m) if isinstance(m, bytes) else s.send_text(hide(m)))
            t = [asyncio.create_task(up()), asyncio.create_task(down())]
            try: await asyncio.wait(t, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for k in t: k.cancel()
                await asyncio.gather(*t, return_exceptions=True)
    except (OSError, websockets.WebSocketException): pass
    try: await s.close()
    except (RuntimeError, WebSocketDisconnect): pass  # the viewer has left


@app.get("/api/faces")
def faces_show(): return {"on": box.faces.on, "ready": faces.ready()}
@app.post("/api/faces")
def faces_set(on: bool = Body(embed=True)): box.faces.set(on); box.send({"type": "faces", "on": on}); return faces_show()


@app.websocket("/faces/{kind}/{i}")
async def face_boxes(s: WebSocket, kind: Literal["cam", "film"], i: int, file: str = "", at: float = 0):
    """Where the faces are, as long as the page shows this camera or this video. Nothing is kept."""
    if (o := s.headers.get("origin")) and o.split("//")[-1] != s.headers.get("host"): return await s.close(1008)
    await s.accept()
    if kind == "cam":
        c = box.cams.get(i) if i else None; v = (c or {}).get("info", {}).get("main") or {}; src = ["-fflags", "nobuffer", "-rtsp_transport", "tcp", "-i", box.cams.url(i, "sub")]; size = v.get("w", 0), v.get("h", 0); at = None
    else:
        m = box.store.meeting(i); f = box.folder(i) / file; c = m and not m["deleted"] and file in [x["file"] for x in box.films(i)] and f.is_file() and 0 <= at < 1e6
        v = await asyncio.to_thread(cameras.look, str(f)) if c else None; c = c and v; src = ["-ss", f"{at:.2f}", "-i", str(f)]; size = (v["w"], v["h"]) if v else (0, 0)
    if not c or not box.faces.on: return await s.close(4004)
    async def gone():
        while True: await s.receive_text()
    t = [asyncio.create_task(gone()), asyncio.create_task(box.faces.watch(src, size, s.send_json, at))]
    try: await asyncio.wait(t, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for k in t: k.cancel()
        await asyncio.gather(*t, return_exceptions=True)
    try: await s.close()
    except (RuntimeError, WebSocketDisconnect): pass  # the viewer has left


@app.post("/api/start")
async def start(b: StartIn):
    async with box.lock:
        if box.live: raise HTTPException(409, "A meeting is already running")
        if shutil.disk_usage(box.data).free < 2e9: raise HTTPException(507, "The disk is full. Delete old meetings first.")
        await asyncio.to_thread(box.start, b); s = box.state(); box.send({"type": "live", "m": s}); return s


@app.post("/api/camera_off")
async def camera_off():
    async with box.lock:
        if not box.live: raise HTTPException(409, "No meeting is running")
        await asyncio.to_thread(box.camera_off); return {"ok": 1}


@app.post("/api/seek")
async def seek(at: float = Body(embed=True, ge=0)):
    """The time line of a recording that is played as a demo."""
    async with box.lock:
        if not box.live or not box.demo["demo"]: raise HTTPException(409, "No recording is playing")
        at = min(at, box.demo["demo"] - DEMO_GAP - .5); box.seek(at); return {"at": at}


@app.post("/api/mute")
async def mute(on: bool = Body(embed=True)):
    """At any time. Before a meeting: it then starts muted. Stop switches the microphone on again."""
    async with box.lock:
        if box.live: box.live.muted = on; box.send({"type": "live", "m": box.state()})
        else: box.muted = on; box.send({"type": "mute", "on": on})
    return {"on": on}


@app.post("/api/langs")
async def langs(langs: Langs = Body(embed=True)):
    """Change the languages on the screen during a meeting."""
    if not box.live: raise HTTPException(409, "No meeting is running")
    box.store.show_langs(box.mid, langs); await asyncio.to_thread(box.live.switch, langs); m = box.state(); box.send({"type": "live", "m": m}); return {"langs": langs}


@app.post("/api/stop")
async def stop():
    async with box.lock:
        if not box.live: raise HTTPException(409, "No meeting is running")
        mid = await asyncio.to_thread(box.stop); box.send({"type": "live", "m": None}); return {"id": mid}


@app.get("/api/meetings")
def meetings(): return box.store.meetings()
@app.get("/api/meetings/{mid}")
def meeting(mid: int): return need(mid)


@app.put("/api/meetings/{mid}")
def edit(mid: int, b: dict = Body()):
    if need(mid)["approved_at"]: raise HTTPException(409, "This meeting is saved and locked")
    try: box.store.edit(mid, b)
    except Locked: raise HTTPException(409, "This meeting is saved and locked")
    return need(mid)


def wipe(mid):
    if box.live and box.demo["demo_of"] == mid: raise HTTPException(409, "This meeting is playing as a demo. Press Stop first")
    player.stop(); box.finish.cancel(mid); shutil.rmtree(box.folder(mid), ignore_errors=True)
    if box.folder(mid).exists(): raise HTTPException(500, "Some files could not be deleted")


@app.post("/api/meetings/{mid}/save")
def save(mid: int, text_only: bool = Body(False, embed=True), transcripts: list[Lang] = Body([])):
    """Save and lock. text_only: sound and video are deleted. transcripts: the languages to keep, the others are deleted; none given = all. When the minutes are still being written, they are locked as soon as they are ready."""
    m = need(mid)
    if mid == box.mid: raise HTTPException(409, "Stop the meeting first")
    if m["approved_at"]: raise HTTPException(409, "This meeting is already saved")
    if set(transcripts) - set(m["shown"]): raise HTTPException(400, "This language was not on the screen in this meeting")
    box.folders.want(mid)
    if text_only: wipe(mid); box.store.x("DELETE FROM media WHERE meeting_id=?", mid)
    box.store.lock_meeting(mid, time.strftime("%Y-%m-%d %H:%M"), [] if set(transcripts) == set(m["shown"]) else list(dict.fromkeys(transcripts))); box.folders.wake.set(); return need(mid)


@app.get("/api/folders")
def folders_show(): return box.folders.show()
@app.post("/api/folders")
def folders_set(id: str = Body(embed=True, max_length=300)):
    """Where the folder of a saved meeting is made: this box, a connected disk, or off."""
    try: box.folders.choose(id)
    except ValueError as e: raise HTTPException(409, str(e))
    return box.folders.show()
@app.get("/api/folders/saved")
def folders_saved(): return box.folders.saved()
@app.post("/api/folders/bring")
def folders_bring(place: str = Body(max_length=300), folder: str = Body(max_length=300)):
    try: return {"id": box.folders.bring(place, folder)}
    except (ValueError, OSError) as e: raise HTTPException(409, str(e) if isinstance(e, ValueError) else "The disk could not be read. Is it still connected?")


@app.post("/api/meetings/{mid}/folder")
def folder_again(mid: int):
    """A meeting that was saved before gets its folder too, or a new copy of it in the place that is chosen now."""
    if not need(mid)["approved_at"]: raise HTTPException(409, "Save the meeting first")
    if not box.folders.want(mid): raise HTTPException(409, "Choose a place first: Settings > Save Folder")
    box.folders.wake.set(); return need(mid)


@app.post("/api/meetings/{mid}/rewrite")
def rewrite(mid: int):
    """Minutes that failed are written again, also for a saved meeting: it is locked again when they are ready."""
    m = need(mid)
    if mid == box.mid: raise HTTPException(409, "Stop the meeting first")
    if any(m[f"minutes_{k}"] for k in ("en", "ja", "zh")): raise HTTPException(409, "This meeting has minutes already")
    if not m["sentences"]: raise HTTPException(409, "Nobody spoke in this meeting")
    box.store.set(mid, status="working"); box.writer.wake.set(); return need(mid)


@app.delete("/api/meetings/{mid}")
def drop(mid: int):
    """Discard and Delete: the meeting goes to Settings > Deleted, complete, and can come back from there."""
    need(mid)
    if mid == box.mid: raise HTTPException(409, "Stop the meeting first")
    if box.live and box.demo["demo_of"] == mid: raise HTTPException(409, "This meeting is playing. Press Stop first")
    player.stop(); box.store.set(mid, deleted=time.strftime("%Y-%m-%d %H:%M")); return {"ok": 1}


def trashed(mid):
    m = box.store.meeting(mid)
    if not m or not m["deleted"]: raise HTTPException(404, "This meeting is not in the list of deleted meetings")


@app.get("/api/deleted")
def deleted(): return box.store.meetings(True)
@app.post("/api/deleted/{mid}/undo")
def undo(mid: int): trashed(mid); box.store.set(mid, deleted=""); box.writer.wake.set(); return {"ok": 1}
@app.delete("/api/deleted/{mid}")
def purge(mid: int):
    """For ever: sound, video, text and minutes."""
    trashed(mid); wipe(mid); box.store.forget(mid); return {"ok": 1}


@app.post("/api/sentences/{sid}/mark")
def mark(sid: int, wrong: str = Body(pattern="^(|heard|translated|missing)$"), said: str = Body("", max_length=1000)):
    """The owner marks a sentence during or after a test. The text itself is not changed."""
    if not box.store.q("SELECT 1 FROM sentence WHERE id=?", sid): raise HTTPException(404, "This sentence does not exist")
    s = box.store.update_sentence(sid, wrong=wrong, said=said.strip() if wrong else "")
    if box.live and s["meeting_id"] == box.mid: box.send({"type": "sentence", "s": s})
    return s


@app.get("/api/search")
def search(q: str): return [] if not q.strip() else [s | {"title": s["title"]} for s in box.store.search(q.strip()[:80])]
@app.get("/api/terms")
def terms(): return box.store.q("SELECT * FROM term ORDER BY en")
@app.post("/api/terms")
def add_term(t: TermIn):
    if not (t.zh or t.ja): raise HTTPException(400, "Write the word in Japanese or Chinese too")
    box.store.x("INSERT INTO term(en,zh,ja,note) VALUES(?,?,?,?)", t.en, t.zh, t.ja, t.note); return terms()
@app.delete("/api/terms/{tid}")
def del_term(tid: int): box.store.x("DELETE FROM term WHERE id=?", tid); return terms()


def idle():
    if box.live: raise HTTPException(409, "Stop the meeting first")


async def job(f, *a):
    """Model work: one at a time, never during a meeting."""
    async with box.lock:
        idle()
        try: return await asyncio.to_thread(f, *a)
        except ValueError as e: raise HTTPException(400, str(e))


def delay():
    """Caption delay of the last 20 sentences of this meeting."""
    w = sorted(box.live.delays[-20:]) if box.live else []
    return {"typical": round(w[len(w) // 2], 1), "slowest": round(w[-1], 1)} if w else None


@app.get("/api/ai/now")
def ai_now(): return (box.usage.now() or {}) | {"recent": box.usage.recent(), "calls": {k: w.speed() for k, w in engines.WORK.items()}, "delay": delay()}
@app.get("/api/ai")
def ai(hours: Literal["1", "24", "168"] = "24", ma: float = Query(1, ge=0, le=24)):
    return box.usage.report(int(hours), ma) | {"speech": box.models.speech.name, "translator": box.models.tr.name, "models_gb": box.models.memory(), "glance": box.glance()}


@app.get("/api/models")
def model_list(): return box.models.show()


def writing():
    if box.store.q("SELECT 1 FROM meeting WHERE status='working' AND deleted=''"): raise HTTPException(409, "The minutes of a meeting are being written. Try again in a minute")


@app.put("/api/models/file")
async def model_file(r: Request, name: str = Query(max_length=120)):
    """Add a translation model from the computer that shows the page."""
    idle(); m = box.models
    try: name = m.new_name(name, int(r.headers.get("content-length") or 0))
    except ValueError as e: raise HTTPException(400, str(e))
    part = m.added / (name + ".part"); n = 0
    try:
        with open(part, "wb") as f:
            async for c in r.stream():
                n += len(c)
                if n > models.BIGGEST: raise HTTPException(413, "This model is too large for the memory of the box")
                await asyncio.to_thread(f.write, c)
        await asyncio.to_thread(m.take, part, name)
    except ValueError as e: raise HTTPException(400, str(e))
    finally: part.unlink(missing_ok=True)
    return await asyncio.to_thread(m.show)
@app.post("/api/models/download")
async def model_download(url: str = Body(embed=True, max_length=400)): await job(box.models.download, url); return {"ok": 1}
@app.post("/api/models/download/stop")
def model_download_stop(): box.models.stop_download(); return {"ok": 1}
@app.delete("/api/models/{kind}/{i}")
async def model_delete(kind: Literal["speech", "translate"], i: str): await job(box.models.delete, kind, i); return await asyncio.to_thread(box.models.show)


@app.post("/api/models")
async def model_switch(kind: str = Body(pattern="^(speech|translate)$"), id: str = Body()): kind == "translate" and writing(); await job(box.models.switch, kind, id); return await asyncio.to_thread(box.models.show)


@app.post("/api/sample/mic")
async def sample_mic(seconds: int = Body(8, embed=True, ge=3, le=25)):
    if box.muted: raise HTTPException(409, "The microphone is muted")
    await asyncio.to_thread(box.test_off); return {"seconds": await job(box.models.from_mic, lambda ev: box.src(stop=ev), seconds)}


@app.post("/api/sample/file")
async def sample_file(r: Request):
    b = bytearray()
    async for c in r.stream():
        b += c
        if len(b) > 30e6: raise HTTPException(413, "The file is too large. Use less than 30 MB.")
    return {"seconds": await job(box.models.from_file, bytes(b))}


@app.post("/api/try")
async def try_model(id: str = Body(), said: str = Body("", max_length=1000), langs: Langs = Body(["en", "ja"])): return await job(box.models.try_one, id, said, box.store.q("SELECT * FROM term"), langs)


@app.get("/api/status")
def status():
    d = shutil.disk_usage(box.data)
    return {"version": VERSION, "disk_total_gb": round(d.total / 1e9), "disk_used_gb": round(d.used / 1e9), "days_left": int(d.free * .85 / 10.8e9), "speech": box.models.speech.name, "translator": box.models.tr.name, "mic": "No USB microphone" if (n := box.mic_name()) == mic.JACK else n or "Not found", "jack": n == mic.JACK, "camera": ", ".join(c["name"] for c in box.cams.items) or "none yet", "delay": delay(), "queue": box.live.q.qsize() if box.live else 0}


@app.post("/api/light")
def light_set(which: Literal["box", "wifi"] = Body("box"), on: bool = Body()):
    if not box.lights.set(which, on): raise HTTPException(409, "The light of this box could not be switched")
    return box.lights.show()


# The Device page that all apps of the box share (app/device.py)
def shared(r): return Response(r[1], r[0], {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}, r[2])
@app.get("/shared/device-page.js")
def device_page(): return shared(box.device.page())
@app.get("/shared/device/{what}")
def device_get(what: Literal[device.GET], r: Request):
    """Open to every network and without a login: other computers do not get the name of the Wi-Fi and the addresses. The screen of the box does."""
    return shared(box.device.get(what, r.url.query, device.alone(E("MB_HOST")) or bool(r.client and r.client.host.startswith("127."))))
@app.post("/shared/device/light")
def device_light(which: Literal["box", "wifi"] = Body(), on: bool = Body()): return shared(box.device.light(which, on))


@app.get("/api/health")
def health_show(): return box.health.show()
@app.post("/api/health")
def health_run(): return box.health.run()


@app.get("/media/{mid}/{name}")
def media(mid: int, name: str):
    if not box.store.q("SELECT 1 FROM media WHERE meeting_id=? AND file=?", mid, name): raise HTTPException(404, "File not found")
    return FileResponse(box.folder(mid) / name)


@app.websocket("/ws")
async def ws(s: WebSocket):
    if (o := s.headers.get("origin")) and o.split("//")[-1] != s.headers.get("host"): return await s.close(1008)
    await s.accept(); q = asyncio.Queue(); box.socks.add(q); q.put_nowait({"type": "live", "m": box.state()}); q.put_nowait({"type": "mute", "on": box.muted}) if not box.live else None
    async def out():
        while True: await s.send_json(await q.get())
    t = asyncio.create_task(out())
    try:
        while True: await s.receive_text()
    except WebSocketDisconnect: pass
    finally: t.cancel(); box.socks.discard(q)


def paper(k):
    if k not in papers.LIST: raise HTTPException(404, "This document does not exist")
@app.get("/doc/{k}", response_class=HTMLResponse)
def doc(k: str): paper(k); return HTMLResponse(papers.page(k), headers={"Cache-Control": "no-cache"})
@app.get("/doc/{k}/file")
def doc_file(k: str): paper(k); return FileResponse(ROOT / papers.LIST[k][0], filename=f"MeetBox-{k}.md", media_type="text/markdown")


@app.get("/")
def home(): return FileResponse(ROOT / "static/index.html", headers={"Cache-Control": "no-cache"})
