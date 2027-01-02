# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: Apache-2.0
import shutil, json, os, pathlib, sys, threading, time, wave
from http.server import BaseHTTPRequestHandler, HTTPServer
import httpx, numpy as np, pytest
R = pathlib.Path(__file__).resolve().parent.parent; sys.path.insert(0, str(R))
from app import checks, engines, minutes, models, pipeline
from app.store import Locked, Store
pipeline.WHOLE = True  # the slower way is tested too; the box runs with MB_WHOLE=0


@pytest.fixture(autouse=True)
def no_live_servers(monkeypatch):
    """The box's own model servers may be running: tests must not see them."""
    real = models.httpx.get
    def get(u, **k):
        if "127.0.0.1:809" in str(u): raise models.httpx.ConnectError("not in tests")
        return real(u, **k)
    monkeypatch.setattr(models.httpx, "get", get); monkeypatch.setenv("MB_FACE", "127.0.0.1:1")


# ---- rules
@pytest.mark.parametrize("en,zh,bad", [
    ("Do not start pump P-304 until the seal is replaced.", "更换密封之前，不要启动P-304号泵。", ""),
    ("Start pump P-304.", "不要启动P-304号泵。", "Not"), ("Do not open the valve.", "打开阀门。", "Not"),
    ("We need 45 workers. We have 38.", "我们需要四十五个工人，现在有三十八个。", ""), ("We need 45 workers.", "需要54个工人。", "Numbers"),
    ("Valve V-117 leaks at 6.5 bar.", "阀门V一一七泄漏，压力六点五巴。", ""), ("Valve V-117 leaks.", "阀门V-171泄漏。", "Codes"),
    ("Area 2 is closed from 14:00 to 16:00.", "二号区域下午两点到四点关闭。", ""), ("Send it before December 28.", "请在十二月二十八号之前发送。", ""),
    ("Let's start together on Monday.", "我们星期一一起开始。", ""), ("The generator needs 350 liters.", "发电机需要三百五十升。", ""),
    ("It weighs 1,200 kg.", "重量是一千二百公斤。", ""), ("We may finish by May.", "我们可能五月完成。", "")])
def test_compare(en, zh, bad): r = checks.compare(en, zh, "en", "zh"); assert (bad in r) if bad else r == "", r


def test_spoken_codes():
    assert checks.tidy_codes("泵P三零四") == "泵P-304"; assert checks.tidy_codes("Valve V one one seven leaks") == "Valve V-117 leaks"
    assert checks.tidy_codes("I have two or three") == "I have two or three"


def test_unclear():
    assert checks.unclear("", 2) and checks.unclear("谢谢" * 9, 3) and checks.unclear("ok " * 12, 3)
    assert not checks.unclear("不要进入二号区域", 2)


def test_model_tags(): assert engines.clean("提问题\nlanguage Chinese<asr_text>夜班完成") == "夜班完成" and engines.clean(" ok ") == "ok"


def test_doubtful_code():
    k = checks.codes("V-117 , P-304"); assert "V-117" in checks.doubtful_code("Valve B one one seven leaks", k) and not checks.doubtful_code("V-117 and T-900", k)


def test_language(): assert [engines.language(x, ("en", "zh")) for x in ("Start P-304", "启动P-304", "这个valve关闭了")] == ["en", "zh", "mix"]


# ---- store
@pytest.fixture
def st(tmp_path): return Store(str(tmp_path / "a.db"))


def test_search_and_script(st):
    m = st.start("A", "daily", 0, ("en", "zh")); st.add_sentence(m, 0, 1, original="x", en="Pump P-304", zh="水泵停机"); st.add_sentence(m, 2, 3, original="y", en="100% done", zh="完成")
    assert len(st.search("水泵")) == 1 and len(st.search("停機")) == 1 and len(st.search("p-304")) == 1 and len(st.search("%")) == 1 and not st.search("_x_")
    assert st.search("水泵")[0]["zh_hant"] == "水泵停機"


def test_lock_and_sources(st):
    m = st.start("A", "daily", 0, ("en", "zh")); s = st.add_sentence(m, 0, 1, en="a"); st.edit(m, {"minutes_en": "E", "minutes_zh_hans": None, "minutes_zh_hant": "會議", "actions": [{"what_en": "a", "sid": s["id"]}, {"what_en": "b", "sid": 999}]})
    r = st.meeting(m); assert r["minutes_zh_hans"] == "会议" and [a["sid"] for a in r["actions"]] == [s["id"], None]
    st.set(m, status="approved")
    with pytest.raises(Locked): st.edit(m, {"minutes_en": "changed"})
    assert st.meeting(m)["minutes_en"] == "E"


def test_power_cut(st, tmp_path):
    m = st.start("A", "daily", 0, ("en", "zh")); st.add_sentence(m, 50, 61, en="a"); assert st.recover() == 1
    assert st.meeting(m)["status"] == "working" and st.meeting(m)["seconds"] == 61
    w = pipeline.WavFile(tmp_path / "x.wav"); w.write(b"\0" * 32000 * 11)   # not closed
    with wave.open(str(tmp_path / "x.wav")) as f: assert f.getnframes() >= 16000 * 10


# ---- language model, with a small stand-in server
class Fake(BaseHTTPRequestHandler):
    reply = staticmethod(lambda b: ""); seen = []
    def do_POST(self):
        b = json.loads(self.rfile.read(int(self.headers["content-length"]))); Fake.seen.append(b); o = json.dumps({"choices": [{"message": {"content": Fake.reply(b)}}]}).encode()
        if b.get("stream"): o = ("data: " + json.dumps({"choices": [{"delta": {"content": Fake.reply(b)}}]}) + "\n\ndata: [DONE]\n\n").encode()
        self.send_response(200); self.send_header("content-length", str(len(o))); self.end_headers(); self.wfile.write(o)
    def log_message(self, *a): pass


@pytest.fixture
def llm():
    s = HTTPServer(("127.0.0.1", 0), Fake); threading.Thread(target=s.serve_forever, daemon=True).start(); Fake.seen = []
    yield engines.Llm(f"http://127.0.0.1:{s.server_port}", "x"); s.shutdown()


def test_translator_uses_terms(llm):
    Fake.reply = staticmethod(lambda b: "<think></think>动火作业"); t = [{"en": "hot work", "zh": "动火作业"}, {"en": "crane", "zh": "吊车"}]
    assert engines.LlmTranslator(llm).translate("Hot work today", "zh", t) == "动火作业"; p = Fake.seen[0]["messages"][0]["content"]; assert "hot work" in p and "crane" not in p


def test_minutes_stop(st, llm):
    m = st.start("A", "daily", 0, ("en", "zh")); st.add_sentence(m, 0, 1, original="x", en="Replace the seal."); Fake.reply = staticmethod(lambda b: json.dumps({"summary_1": ["S", "T"], "summary_2": ["总"]}))
    r = minutes.write(llm, st.meeting(m)); assert r == {"minutes_en": "S\nT", "minutes_zh": "总"} and minutes.write(llm, st.meeting(m), lambda: True) is None


# ---- whole box, with stand-in models
class Speech:
    name = "test"; n = 0
    def __init__(self, texts): self.t = list(texts)
    def text(self, x, terms=()):
        r = self.t.pop(0) if self.t else ""
        if isinstance(r, Exception): raise r
        return r
class Tr:
    name = "test"
    def translate(self, t, to, terms=(), on=None):
        if "BREAK" in t: raise RuntimeError("x")
        return {"en": "Do not start pump P-304.", "zh": "启动P-304号泵。"}[to]


@pytest.fixture
def client(tmp_path, monkeypatch):
    sp = sorted((R / "tests/audio").glob("*.wav")); x = []
    for f in sp:
        with wave.open(str(f)) as w: x += [np.frombuffer(w.readframes(w.getnframes()), "<i2"), np.zeros(16000, "<i2")]
    with wave.open(str(tmp_path / "in.wav"), "wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(np.concatenate(x).tobytes())
    if "MB_DECK" not in os.environ: monkeypatch.setenv("MB_DECK", "http://127.0.0.1:9")  # never the real Deck of this box
    for k, v in {"MB_DATA": tmp_path / "d", "MB_AUDIO": f"file:{tmp_path}/in.wav", "MB_SPEED": "20", "MB_CAMERA": "lavfi:testsrc=size=320x240:rate=25"}.items(): monkeypatch.setenv(k, str(v))
    from app import main
    from fastapi.testclient import TestClient
    monkeypatch.setattr(main, "build", lambda st: (models.Models(st, tmp_path, R / "models.json", client.speech, Tr()), lambda: None, __import__("functools").partial(pipeline.sound_file, str(tmp_path / "in.wav"), speed=20.0), "file:x"))
    with TestClient(main.app) as c: yield c, tmp_path


def wait(f, s=15):
    t = time.time()
    while time.time() - t < s:
        if r := f(): return r
        time.sleep(.1)
    raise AssertionError("too slow")


def test_box(tmp_path, monkeypatch, request):
    client.speech = Speech(["不要启动P三零四号泵", "BREAK the valve is closed", RuntimeError("gpu"), ""]); c, d = request.getfixturevalue("client")
    assert c.get("/api/state").json()["live"] is None
    with c.websocket_connect("/ws") as w:
        assert w.receive_json()["type"] == "live"
        assert c.post("/api/start", json={"template": "daily", "title": "T", "langs": ["en", "zh"], "audio_only": False}).status_code == 200; assert c.post("/api/start", json={"title": "T"}).status_code == 409
        got = []
        while len([g for g in got if g["type"] == "sentence"]) < 2: got.append(w.receive_json())
    assert [g["s"].get("pending") for g in got if g["type"] == "sentence"] == [1, None]
    assert c.post("/api/mute", json={"on": True}).json()["on"] and c.get("/api/state").json()["live"]["muted"]; c.post("/api/mute", json={"on": False})
    wait(lambda: len(c.get("/api/state").json()["live"]["sentences"]) >= 3); time.sleep(1.5); mid = c.post("/api/stop").json()["id"]
    m = wait(lambda: (x := c.get(f"/api/meetings/{mid}").json())["status"] == "draft" and x); s = m["sentences"]
    assert s[0]["zh_hans"] == "不要启动P-304号泵" and s[0]["warn"] == "" and s[1]["en"].startswith("BREAK") and s[1]["warn"] == "Not translated" and s[2]["unclear"]
    v = [x for x in m["media"] if x["kind"] == "video"][0]; r = c.get(v["url"], headers={"range": "bytes=0-99"}); assert r.status_code == 206 and b"ftyp" in r.content
    with wave.open(str(d / f"d/meetings/{mid}/audio.wav")) as f: assert f.getnframes() > 16000
    assert c.get(f"/media/{mid}/..%2f..%2fmeetbox.db").status_code == 404
    assert s[0]["delay"] >= .4 and s[2]["delay"] > 0
    k = c.post(f"/api/sentences/{s[0]['id']}/mark", json={"wrong": "heard", "said": " 不要启动 P-305 "}).json(); assert k["wrong"] == "heard" and k["said"] == "不要启动 P-305" and k["zh_hans"] == s[0]["zh_hans"]
    assert c.post(f"/api/sentences/{s[0]['id']}/mark", json={"wrong": "x"}).status_code == 422 and c.post("/api/sentences/999/mark", json={"wrong": ""}).status_code == 404
    assert c.post(f"/api/sentences/{s[0]['id']}/mark", json={"wrong": "", "said": "x"}).json()["said"] == ""
    assert c.get("/api/search", params={"q": "启动"}).json()[0]["meeting_id"] == mid
    assert c.post(f"/api/meetings/{mid}/save", json={}).json()["status"] == "approved"; assert c.put(f"/api/meetings/{mid}", json={"minutes_en": "x"}).status_code == 409


def test_errors():
    assert models.errors("The load is 25 tons at 6.5 bar", "The load is twenty-five tons at six point five bar") == 0 and models.errors("需要45个工人", "需要四十五个工人") == 0
    assert models.errors("Do not start P-304", "do not start P 304.") == 0 and models.errors("不要启动", "不要啟動") == 0
    assert models.errors("请把 report 发给 owner", "请把 report 发给他") == 17 and models.errors("abc", "") == 100


def test_switch_and_compare(tmp_path, monkeypatch, request):
    client.speech = Speech(["start pump P three zero four"]); c, d = request.getfixturevalue("client")
    assert c.post("/api/models", json={"kind": "speech", "id": "whisper-medium"}).status_code == 400
    assert c.post("/api/try", json={"id": "whisper-medium"}).status_code == 400
    f = tmp_path / "whisper-medium"; f.mkdir(); (f / "medium-decoder.int8.onnx").write_bytes(b""); made = []
    monkeypatch.setattr(engines, "SherpaSpeech", lambda k, p, threads=2: made.append(k) or Speech(["Start P-304"] * 3))
    assert [m["id"] for m in c.get("/api/models").json()["speech"] if m["installed"]] == ["whisper-medium"]
    assert c.post("/api/sample/file", content=b"not a sound").status_code == 400
    assert c.post("/api/sample/file", content=(d / "in.wav").read_bytes()).json()["seconds"] > 5
    r = c.post("/api/try", json={"id": "whisper-medium", "said": "Start P-304", "langs": ["en", "zh"]}).json(); assert r["errors"] == 0 and r["other"]
    assert c.post("/api/models", json={"kind": "speech", "id": "whisper-medium"}).json()["now"]["speech"] == "whisper-medium"
    assert c.get("/api/status").json()["speech"] == "Whisper medium, processor (very slow)" and made[0] == "whisper-medium"
    assert c.post("/api/sample/mic", json={"seconds": 3}).json()["seconds"] >= 3
    c.post("/api/start", json={"title": "T"}); assert c.post("/api/models", json={"kind": "speech", "id": "whisper-medium"}).status_code == 409; c.post("/api/stop")


class Server:
    """Stand-in for the llama.cpp server that holds one model at a time."""
    def __init__(self, added): self.added, self.on, self.log, self.bad = added, {"gemma-4-e4b"}, [], {"broken"}
    def get(self, u, **k):
        ids = ["gemma-4-e4b", "qwen3-4b"] + [f.stem for f in self.added.glob("*.gguf")]
        return httpx.Response(200, json={"data": [{"id": i, "status": {"value": "loaded" if i in self.on else "unloaded", "failed": i in self.bad and ("load", i) in self.log}} for i in ids]}, request=httpx.Request("GET", u))
    def post(self, u, json=None, **k):
        w = u.rsplit("/", 1)[1]; self.log.append((w, json["model"])); assert w != "load" or not self.on, "two models in the memory"
        if w == "unload": self.on.discard(json["model"])
        elif json["model"] not in self.bad: self.on.add(json["model"])
        return httpx.Response(200, json={}, request=httpx.Request("POST", u))


@pytest.fixture
def shelf(tmp_path, monkeypatch):
    """Models with files, the stand-in server, and a translator that repeats the sentence."""
    d = tmp_path / "m"; (d / "gemma").mkdir(parents=True); (d / "gemma/gemma-4-E4B-it-Q4_0.gguf").write_bytes(b"GGUF"); (d / "llm.gguf").write_bytes(b"GGUF"); s = Server(d / "added"); monkeypatch.delenv("MB_ADDED", raising=False)
    monkeypatch.setattr(models.httpx, "get", s.get); monkeypatch.setattr(models.httpx, "post", s.post); monkeypatch.setattr(engines.LlmTranslator, "translate", lambda self, t, to, *a, **k: t)
    m = models.Models(Store(str(tmp_path / "s.db")), d, R / "models.json", speech=Speech([])); m.now["translate"] = "gemma-4-e4b"; time.sleep(.1); s.log.clear(); return m, s, d


def test_one_translation_model_at_a_time(shelf):
    m, s, d = shelf; m.switch("translate", "qwen3-4b"); assert s.on == {"qwen3-4b"} and s.log == [("unload", "gemma-4-e4b"), ("load", "qwen3-4b")] and m.now["translate"] == m.saved("translate") == "qwen3-4b" and m.tr.name == "Qwen3 4B"
    v = next(x for x in m.show()["translate"] if x["id"] == "qwen3-4b"); assert v["speed"]["of"] == len(models.TRY) and v["installed"] and not v["fixed"]
    (d / "added").mkdir(); (d / "added/broken.gguf").write_bytes(b"GGUF")
    with pytest.raises(ValueError, match="Qwen3 4B is on again"): m.switch("translate", "broken")
    assert s.on == {"qwen3-4b"} and m.now["translate"] == "qwen3-4b" and m.tr.name == "Qwen3 4B"


def test_delete_models(shelf):
    m, s, d = shelf
    with pytest.raises(ValueError, match="needs this model"): m.delete("translate", "gemma-4-e4b")
    m.switch("translate", "qwen3-4b")
    with pytest.raises(ValueError, match="in use"): m.delete("translate", "qwen3-4b")
    m.switch("translate", "gemma-4-e4b"); m.delete("translate", "qwen3-4b"); assert not (d / "llm.gguf").exists() and not m.saved("speed:qwen3-4b") and not next(x for x in m.show()["translate"] if x["id"] == "qwen3-4b")["installed"]
    for i in ("qwen3-4b", "../x", "nothing"):
        with pytest.raises(ValueError, match="not on the box"): m.delete("translate", i)
    (d / "qwen-1.7b").mkdir(); (d / "qwen-1.7b/decoder.onnx").write_bytes(b"x"); m.delete("speech", "qwen-1.7b"); assert not (d / "qwen-1.7b").exists() and (d / "gemma").exists()


def test_names_and_links_of_new_models(shelf, monkeypatch):
    m, s, d = shelf; assert m.new_name("Some-Model.Q4_K_M.gguf", 4e9) == "Some-Model.Q4_K_M.gguf"
    for n, z in (("a.bin", 0), ("a b.gguf", 0), (".gguf", 0), ("mmproj-x.gguf", 0), ("x-00001-of-00002.gguf", 0), ("big.gguf", 9e9), ("qwen3-4b.gguf", 0)):
        with pytest.raises(ValueError): m.new_name(n, z)
    for u in ("http://huggingface.co/a/b/resolve/main/x.gguf", "https://huggingface.co.evil.com/a/b/resolve/main/x.gguf", "https://example.com/x.gguf", "https://huggingface.co/a/b/resolve/main/../../x.gguf?y", "https://huggingface.co/a/b/tree/main"):
        with pytest.raises(ValueError, match="Paste the link"): m.download(u)
    for u in ("http://huggingface.co/x", "https://evil.com/x", "https://127.0.0.1/x"):
        with pytest.raises(ValueError, match="another place"): m.hop("GET", u)


def test_download_of_a_model(shelf, monkeypatch):
    m, s, d = shelf; data = b"GGUF" + bytes(5000); sha = __import__("hashlib").sha256(data).hexdigest(); box = {"data": data}
    monkeypatch.setattr(models.httpx, "head", lambda u, **k: httpx.Response(302, headers={"x-linked-size": str(len(data)), "x-linked-etag": f'"{sha}"'}))
    monkeypatch.setattr(m, "hop", lambda w, u: (httpx.Client(), httpx.Response(200, content=box["data"], request=httpx.Request("GET", u)))); L = "https://huggingface.co/a/b/blob/main/new-model.gguf"
    m.download(L); wait(lambda: not m.task["running"]); assert not m.task["error"] and (d / "added/new-model.gguf").read_bytes() == data and m.get("translate", "new-model")
    with pytest.raises(ValueError, match="there already"): m.download(L)
    m.delete("translate", "new-model"); box["data"] = data[:-1] + b"x"; m.download(L); wait(lambda: not m.task["running"]); assert "damaged" in m.task["error"] and not list((d / "added").iterdir())


def test_add_a_file(tmp_path, monkeypatch, request):
    monkeypatch.setenv("MB_ADDED", str(tmp_path / "added")); client.speech = Speech([]); c, d = request.getfixturevalue("client"); put = lambda n, b: c.put("/api/models/file", params={"name": n}, content=b)
    r = put("bad.gguf", b"no model"); assert r.status_code == 400 and "no GGUF model" in r.json()["detail"] and put("x.exe", b"GGUF").status_code == 400 and not list((tmp_path / "added").iterdir())
    r = put("fine.gguf", b"GGUF" + bytes(99)); assert r.status_code == 200 and "fine" in [m["id"] for m in r.json()["translate"]] and put("fine.gguf", b"GGUF").status_code == 400
    assert c.delete("/api/models/translate/fine").status_code == 200 and not list((tmp_path / "added").iterdir())


def test_translator_found_later(tmp_path, monkeypatch):
    up = []; monkeypatch.setattr(models.Models, "ready", lambda self, m: "dir" not in m and bool(up))
    m = models.Models(Store(str(tmp_path / "a.db")), tmp_path, R / "models.json", speech=Speech([])); assert m.now["translate"] is None and m.tr.name == "not connected"
    up.append(1); m.show(); assert m.now["translate"] == "gemma-4-e4b" and m.tr.name == "Gemma 4 E4B"


def test_old_data_gets_new_columns(tmp_path):
    import sqlite3
    d = sqlite3.connect(tmp_path / "o.db"); d.executescript("CREATE TABLE meeting(id INTEGER PRIMARY KEY, title TEXT, started TEXT, seconds REAL DEFAULT 0, minutes_en TEXT, minutes_zh TEXT); CREATE TABLE sentence(id INTEGER PRIMARY KEY, meeting_id INT, t_start REAL, t_end REAL, lang TEXT, original TEXT, en TEXT, zh TEXT DEFAULT '', warn TEXT, unclear INT); INSERT INTO meeting(id,minutes_zh) VALUES(1,'会议'); INSERT INTO sentence(id,meeting_id,t_start,zh) VALUES(1,1,0,'停机')"); d.commit(); d.close()
    s = Store(str(tmp_path / "o.db")); assert s.update_sentence(1, wrong="heard")["zh_hant"] == "停機" and s.meeting(1)["minutes_zh_hans"] == "会议"


# ---- Japanese
@pytest.mark.parametrize("en,ja,bad", [
    ("Do not start pump P-304 until the seal is replaced.", "シールを交換するまで、ポンプP-304を起動しないでください。", ""), ("Start pump P-304.", "ポンプP-304を起動しないでください。", "Not"),
    ("Do not open the valve.", "バルブを開けてください。", "Not"), ("We need 45 workers. We have 38 now.", "作業員は四十五人必要ですが、今は３８人しかいません。", ""),
    ("You must replace it.", "交換しなければなりません。", ""), ("Closed from 2 to 4 pm.", "14時から16時まで閉鎖します。", ""), ("Send it by December 28.", "12月28日までに送ってください。", ""),
    ("That is enough. Let's go together.", "十分です。一緒に行きましょう。", ""), ("Hot work is prohibited.", "火気厳禁です。", ""), ("The load is 18 tons.", "荷物は28トンです。", "Numbers"), ("Valve V-117 leaks.", "バルブＶ－１１７が漏れています。", "")])
def test_compare_ja(en, ja, bad): r = checks.compare(en, ja, "en", "ja"); assert (bad in r) if bad else r == "", r


def test_language_ja():
    assert [engines.language(x) for x in ("Start P-304", "ポンプを止めてください", "了解", "这个阀门已经关闭了", "このchange orderはまだです")] == ["en", "ja", "ja", "zh", "ja"]
    assert engines.language("ポンプを止めてください", ("en", "zh")) == "ja"


def test_japanese_is_not_converted(st):
    m = st.start("A", "daily", 0); s = st.add_sentence(m, 0, 1, original="x", ja="会議の写真と図面を発送します"); assert s["ja"] == "会議の写真と図面を発送します"
    st.edit(m, {"minutes_ja": "図面", "actions": [{"what_en": "a", "what_ja": "発送", "sid": s["id"]}]}); r = st.meeting(m)
    assert r["minutes_ja"] == "図面" and r["actions"][0]["what_ja"] == "発送" and r["langs"] == ["en", "ja"]


@pytest.mark.parametrize("a,b,la,lb,bad", [("不要启动P-304号泵。", "ポンプP-304を起動しないでください。", "zh", "ja", ""), ("ポンプP-304を起動してください。", "不要启动P-304号泵。", "ja", "zh", "Not"), ("下午2点", "14時", "zh", "ja", ""), ("我们有38个人。", "36人います。", "zh", "ja", "Numbers")])
def test_compare_zh_ja(a, b, la, lb, bad): r = checks.compare(a, b, la, lb); assert (bad in r) if bad else r == "", r


SAY = {"en": "Do not start pump P-304.", "ja": "ポンプP-304を起動しないでください。", "zh": "不要启动P-304号泵。"}


class All:
    name = "t"; seen = []
    def translate(self, t, to, terms=(), on=None): All.seen.append(to); return SAY[to]


def test_box_ja(monkeypatch, request):
    monkeypatch.setattr(sys.modules[__name__], "Tr", All); All.seen = []
    client.speech = Speech([SAY["ja"], SAY["en"], SAY["zh"]]); c, d = request.getfixturevalue("client")
    assert c.post("/api/terms", json={"en": "seal"}).status_code == 400 and c.post("/api/terms", json={"en": "seal", "ja": "シール"}).status_code == 200
    c.post("/api/start", json={"title": "T"}); wait(lambda: len(x := c.get("/api/state").json()["live"]["sentences"]) >= 3 and all(s["en"] and s["ja"] for s in x[:3])); mid = c.post("/api/stop").json()["id"]
    m = c.get(f"/api/meetings/{mid}").json(); s = m["sentences"]; assert m["langs"] == ["en", "ja"] and [x["lang"] for x in s[:3]] == ["ja", "en", "zh"] and not any(x["warn"] for x in s[:3])
    assert All.seen[:2] == ["en", "ja"] and sorted(All.seen[2:4]) == ["en", "ja"]  # Chinese: two at the same time


def test_switch_languages_in_a_meeting(monkeypatch, request):
    monkeypatch.setattr(sys.modules[__name__], "Tr", All)
    client.speech = Speech([SAY["en"]] * 9); c, d = request.getfixturevalue("client")
    assert c.post("/api/langs", json={"langs": ["zh", "ja"]}).status_code == 409 and c.post("/api/start", json={"title": "T", "langs": ["en", "en"]}).status_code == 422
    c.post("/api/start", json={"title": "T"}); now = lambda: c.get("/api/state").json()["live"]
    wait(lambda: now()["sentences"] and now()["sentences"][0]["ja"]); assert not now()["sentences"][0]["zh"]
    assert c.post("/api/langs", json={"langs": ["zh", "ja"]}).status_code == 200; wait(lambda: now()["sentences"][0]["zh"])
    assert now()["langs"] == ["zh", "ja"]; m = c.get(f"/api/meetings/{c.post('/api/stop').json()['id']}").json()
    assert m["langs"] == ["zh", "ja"] and all(s["zh_hant"] and s["ja"] and not s["warn"] for s in m["sentences"])


def test_terms_any_direction():
    class L:
        name = "x"
        def chat(self, system, user, n): L.s = system; return "x"
    T = [{"en": "hot work", "zh": "动火作业", "ja": "火気作業"}, {"en": "seal", "zh": "", "ja": "シール"}]; tr = engines.LlmTranslator(L())
    tr.translate("今天有动火作业", "ja", T); assert "动火作业 = 火気作業" in L.s and "シール" not in L.s
    tr.translate("Replace the seal", "zh", T); assert "Use these terms" not in L.s


@pytest.mark.parametrize("t,want", [
    ("밸브를 열지 마세요.", "Korean"), ("P-304 펌프를 멈추세요", "Korean"), ("ห้ามเปิดวาล์ว", "Thai"), ("Не открывайте клапан.", "Russian"), ("لا تفتح الصمام", "Arabic"), ("Không được mở van này.", "Vietnamese"),
    ("Esta prenda es amplia, recomiendo elegir una talla menor al habitual.", "Spanish"), ("Alice et moi sommes allés à Paris voyager en train au printemps, c'était très amusant.", "French"),
    ("Raptorium Bergbau scheint profitierter als Monroe als Reaktion auf die wirtschaftlichen Ausfälle zu sein.", "German"), ("Jangan buka katup ini, tidak aman.", "Indonesian"), ("ნუ გახსნით სარქველს", ""),
    ("Do not start pump P-304.", None), ("OK.", None), ("P-304", None), ("38", None), ("Pump room, valve V-117.", None), ("No, no, no.", None), ("Die casting is done in area 2.", None), ("José and Müller check the crane.", None), ("Check valve open. Pressure high. Stop.", None),
    ("ポンプを止めてください", None), ("不要启动P-304号泵。", None), ("这个valve关闭了", None), ("このchange orderはまだです", None)])
def test_other(t, want): assert engines.other(t) == want


def test_short_chinese():
    assert [engines.language(x) for x in ("不行", "好的", "可以", "谢谢", "不要", "没有")] == ["zh"] * 6
    assert [engines.language(x) for x in ("了解", "終了", "目的", "問題", "開始", "中止")] == ["ja"] * 6


def test_other_language_gets_a_label(monkeypatch, request):
    monkeypatch.setattr(sys.modules[__name__], "Tr", All); All.seen = []
    client.speech = Speech(["밸브를 열지 마세요."] * 9); c, d = request.getfixturevalue("client")
    c.post("/api/start", json={"title": "T"}); now = lambda: c.get("/api/state").json()["live"]["sentences"]
    wait(now); s = now()[0]; assert s["en"] == s["ja"] == "[Korean …]" and s["lang"] == "other" and s["original"].startswith("밸브") and not s["warn"]
    c.post("/api/langs", json={"langs": ["zh", "ja"]}); wait(lambda: now()[0]["zh"]); assert now()[0]["zh"] == "[Korean …]"; c.post("/api/stop"); assert not All.seen


def test_stereo_microphone(monkeypatch):
    import io, threading, numpy as np
    from app import pipeline
    class P:
        def __init__(self, a, **k): P.a = a; self.stdout = io.BytesIO(np.tile(np.array([100, 300], "<i2"), pipeline.BLOCK).tobytes())
        def terminate(self): pass
        def wait(self): pass
    monkeypatch.setattr(pipeline.subprocess, "Popen", P); g = pipeline.microphone("x", threading.Event(), channels=2); b = next(g); g.close()
    assert P.a[P.a.index("-c") + 1] == "2" and len(b) == pipeline.BLOCK and set(b) == {200}


def test_speech_without_a_pause_is_cut():
    import numpy as np
    from types import SimpleNamespace as N
    from app import pipeline as p
    class Vad:  # hears speech all the time and never finds a pause
        def __init__(self): self.n = self.a = 0; self.o = []
        def accept_waveform(self, x): self.n += len(x)
        def is_speech_detected(self): return True
        def empty(self): return not self.o
        front = property(lambda self: self.o[0])
        def pop(self): self.o.pop(0)
        def flush(self): self.o.append(N(start=self.a, samples=[0.] * (self.n - self.a))); self.a = self.n
    def cuts(quiet):
        c = p.Cutter.__new__(p.Cutter); c.vad, c.loud, c.waited, c.buf, c.n = Vad(), [], 0, [], 0; out = []
        for i in range(300): out += c.add(np.full(p.BLOCK, .001 if i in quiet else .1, dtype=np.float32))
        return [round(a) for a, x in out], sum(len(x) for _, x in out + c.end())
    assert cuts(()) == ([0, 10, 20], 300 * p.BLOCK)  # at the limit, and no sound is lost
    a, n = cuts((30, 70)); assert a[:2] == [0, 7] and n == 300 * p.BLOCK  # too early at 3 s, quiet moment at 7 s


def test_without_recording(monkeypatch, request):
    monkeypatch.setattr(sys.modules[__name__], "Tr", All)
    client.speech = Speech([SAY["en"]] * 9); c, d = request.getfixturevalue("client")
    s = c.post("/api/start", json={"title": "Secret", "record": False}).json(); assert s["record"] == 0; mid = s["id"]
    wait(lambda: (x := c.get("/api/state").json()["live"]["sentences"]) and x[0]["ja"])  # captions work
    assert c.get("/api/meetings").json() == [] and c.get("/api/search?q=P-304").json() == []
    assert c.post("/api/stop").json() == {"id": None} and c.get(f"/api/meetings/{mid}").status_code == 404
    assert not list((d / "d").rglob("*.wav")) and not any(b"P-304" in f.read_bytes() or b"Secret" in f.read_bytes() for f in (d / "d").rglob("*") if f.is_file())
    assert c.post("/api/start", json={"title": "T"}).json()["record"] == 1; mid = c.post("/api/stop").json()["id"]; assert mid and list((d / "d").rglob("audio.wav"))


def test_without_recording_after_a_power_cut(st):
    m = st.start("A", "daily", 1, record=False); st.add_sentence(m, 0, 1, original="x", en="x"); k = st.start("B", "daily", 1); st.recover()
    assert [x["id"] for x in st.meetings()] == [k] and not st.q("SELECT 1 FROM sentence")


def test_speech_server_that_starts_late(st, tmp_path, monkeypatch):
    up = {"on": False}; monkeypatch.setattr(models.Models, "ready", lambda self, m: up["on"] if "url" in m else m["id"] == "qwen-0.6b")
    monkeypatch.setattr(models.engines, "SherpaSpeech", lambda *a, **k: type("S", (), {})())
    m = models.Models(st, tmp_path, R / "models.json"); assert m.now["speech"] == "qwen-0.6b"
    up["on"] = True; m.find_speech(); assert m.now["speech"] == "qwen-0.6b-gpu" and "graphics" in m.speech.name
    m.switch("speech", "qwen-0.6b"); m.find_speech(); assert m.now["speech"] == "qwen-0.6b"  # the owner's choice stays


def test_microphone_comes_back(monkeypatch, st, tmp_path):
    monkeypatch.setattr(pipeline, "RETRY", .3); said = []; tries = []
    monkeypatch.setattr(pipeline, "Cutter", lambda m: type("C", (), {"waited": 0, "add": lambda s, x: [], "end": lambda s: []})())
    def source(stop):
        tries.append(1)
        if len(tries) < 3: raise RuntimeError("Microphone stopped")
        while not stop.is_set(): yield np.full(pipeline.BLOCK, 1000, "<i2"); time.sleep(.01)
    m = st.start("A", "daily", 1); v = pipeline.Live(st, m, tmp_path, source, "", None, None, [], said.append)
    wait(lambda: any("works again" in x.get("text", "") for x in said)); time.sleep(.1); v.stop()
    assert len(tries) == 3 and sum("keeps trying" in x.get("text", "") for x in said) == 1  # one warning, not one for each try
    w = np.frombuffer((tmp_path / "audio.wav").read_bytes()[44:], "<i2"); assert .4 < np.argmax(w > 0) / 16000 < 1.5  # silence for the lost time


# ---- words while somebody speaks
class Stream(BaseHTTPRequestHandler):
    end = True; sent = 0
    def do_POST(self):
        self.rfile.read(int(self.headers["content-length"])); self.send_response(200); self.end_headers(); Stream.sent = 0
        try:
            for w in ["<s>", "Do ", "not ", "start."] + (["</", "s>"] if Stream.end else ["x "] * 200):
                self.wfile.write(("data: " + json.dumps({"choices": [{"delta": {"content": w}}]}) + "\n\n").encode()); self.wfile.flush(); Stream.sent += 1; time.sleep(.01)
            if Stream.end: self.wfile.write(b"data: [DONE]\n\n")
        except OSError: pass
    def log_message(self, *a): pass


def test_translation_word_by_word():
    s = HTTPServer(("127.0.0.1", 0), Stream); threading.Thread(target=s.serve_forever, daemon=True).start(); tr = engines.LlmTranslator(engines.Llm(f"http://127.0.0.1:{s.server_port}", "x")); seen = []
    Stream.end = True; assert tr.translate("x", "en", on=lambda t: seen.append(t)) == "Do not start."
    assert "Do not" in seen and not any("<" in t for t in seen)
    Stream.end = False
    with pytest.raises(engines.Stopped): tr.translate("x", "en", on=lambda t: len(t) < 8)
    time.sleep(.3); assert Stream.sent < 100  # the server is stopped too
    with pytest.raises(RuntimeError): tr.translate("x", "en", on=lambda t: None)  # broke off: never half a sentence
    s.shutdown()


def talk(monkeypatch, st, tmp_path, text, langs=("en", "ja"), speech=None):
    """3 s of speech, then a pause. Returns everything the screen got."""
    class Cut:
        waited = n = 0
        def __init__(self, m): self.k = 0
        def add(self, x):
            self.k += 1
            if self.k != 30: return []
            self.n += 1; return [(0., np.ones(48000, np.float32))]
        def open(self): return (0, np.ones(self.k * 1600, np.float32)) if 5 < self.k < 30 else None
        def end(self): return []
    class T:
        name = "t"
        def translate(self, t, to, terms=(), on=None):
            for i in range(1, 4):
                time.sleep(.16)
                if on and on(SAY[to][:i * 6]) is False: raise engines.Stopped()
            return SAY[to]
    def source(stop):
        while not stop.is_set(): yield np.zeros(pipeline.BLOCK, "<i2"); time.sleep(.1)
    monkeypatch.setattr(pipeline, "Cutter", Cut); said = []; sp = speech or type("S", (), {"quick": True, "text": lambda s, x, t=(): text})()
    m = st.start("A", "daily", 1, langs); v = pipeline.Live(st, m, tmp_path, source, "", sp, T(), [], said.append, langs)
    wait(lambda: any(x["type"] == "sentence" and not x["s"].get("pending") for x in said)); v.stop()
    return [x for x in said if x["type"] != "level"], st.sentences(m)


def test_words_while_speaking(monkeypatch, st, tmp_path):
    d, s = talk(monkeypatch, st, tmp_path, SAY["en"]); kinds = [x["type"] for x in d]
    assert d[0] == {"type": "now", "s": {"lang": "en", "t": {"en": SAY["en"]}}} and kinds.index("sentence") < kinds.index("part") and kinds[-1] == "sentence"
    assert len(s) == 1 and s[0]["en"] == SAY["en"] and s[0]["ja"] == SAY["ja"]  # first looks are never saved


def test_words_while_speaking_a_language_not_on_the_screen(monkeypatch, st, tmp_path):
    d, s = talk(monkeypatch, st, tmp_path, SAY["zh"]); now = [x["s"] for x in d if x["type"] == "now" and x["s"]]
    assert now and all(set(x["t"]) <= {"en", "ja"} for x in now) and now[-1]["t"] == {"en": SAY["en"], "ja": SAY["ja"]}
    first = next(x["s"] for x in d if x["type"] == "sentence"); assert first["pending"] and first["part"] == now[-1]["t"]  # no empty box in between
    assert all(len(v) >= len(SAY[k]) for x in d if x["type"] == "part" for k, v in x["t"].items()) and s[0]["en"] and s[0]["ja"]


def test_slow_speech_model_shows_only_finished_sentences(monkeypatch, st, tmp_path):
    d, s = talk(monkeypatch, st, tmp_path, "", speech=type("S", (), {"text": lambda s, x, t=(): SAY["en"]})()); assert not any(x["type"] == "now" for x in d) and len(s) == 1


def test_open_sentence():
    c = pipeline.Cutter.__new__(pipeline.Cutter); c.n, c.loud, c.buf = 3, [.1] * 10, [np.ones(1600)] * 12; n, x = c.open(); assert n == 3 and len(x) == 19200
    c.loud = [.1] * 10 + [.001] * 2; assert c.open() is None  # a pause: the finished sentence comes in a moment


# ---- start window
def test_default_title(st):
    p = time.strftime("meeting_%Y-%m-%d_"); assert st.next_title() == p + "01"
    for x in (p + "01", p + "09", p + "pump", "meeting_2020-01-01_44"): st.start(x, "daily", 1)
    st.start(p + "30", "daily", 1, record=False); assert st.next_title() == p + "10"


def test_camera_is_off_unless_asked(monkeypatch, request, tmp_path):
    from app import recorder
    client.speech = Speech([]); c, d = request.getfixturevalue("client")
    assert c.get("/api/title").json()["title"].endswith("_01") and c.get("/api/camera").json() == {"found": True}
    c.post("/api/start", json={"title": "T"}); time.sleep(.5); mid = c.post("/api/stop").json()["id"]
    assert [x["kind"] for x in c.get(f"/api/meetings/{mid}").json()["media"]] == ["audio"]
    assert not recorder.found("") and not recorder.found("rtsp://127.0.0.1:1/x") and not recorder.found(str(tmp_path / "in.wav"))  # sound only is no camera


# ---- one to four boxes: one to three languages (Chinese in two scripts is one)
@pytest.mark.parametrize("langs", [["ja"], ["en", "ja", "zh"]])
def test_one_or_three_languages(langs, monkeypatch, request):
    monkeypatch.setattr(sys.modules[__name__], "Tr", All); All.seen = []
    client.speech = Speech([SAY["zh"], SAY["en"]]); c, d = request.getfixturevalue("client")
    assert c.post("/api/start", json={"title": "T", "langs": []}).status_code == 422 and c.post("/api/start", json={"title": "T", "langs": ["en", "ko"]}).status_code == 422
    c.post("/api/start", json={"title": "T", "langs": langs}); now = lambda: c.get("/api/state").json()["live"]
    wait(lambda: len(x := now()["sentences"]) >= 2 and all(s["zh_hant" if k == "zh" else k] for s in x[:2] for k in langs)); s = now()["sentences"][:2]
    assert now()["langs"] == langs and not any(x["warn"] for x in s) and [x["lang"] for x in s] == ["zh", "en"]
    assert sorted(All.seen[:4]) == (["ja", "ja"] if langs == ["ja"] else ["en", "ja", "ja", "zh"])[:4]  # never more than two for one sentence
    c.post("/api/stop")


def test_warning_between_any_two_languages():
    assert "Codes" in pipeline.differ({"en": SAY["en"], "ja": SAY["ja"], "zh": "不要启动P-305号泵。"}) and not pipeline.differ(SAY) and not pipeline.differ({"en": "x"})


@pytest.mark.parametrize("langs", [("ja",), ("en", "ja", "zh")])
def test_minutes_in_one_or_three_languages(st, llm, langs):
    m = st.start("A", "daily", 0, langs); a = st.add_sentence(m, 0, 1, original=SAY["en"], lang="en", **SAY); n = len(langs)
    Fake.reply = staticmethod(lambda b: json.dumps({f"summary_{i}": [f"S{i}"] for i in range(1, n + 1)}))
    r = minutes.write(llm, st.meeting(m)); assert [r[f"minutes_{k}"] for k in langs] == [f"S{i}" for i in range(1, n + 1)]
    assert Fake.seen[0]["response_format"]["json_schema"]["schema"]["required"][-1] == f"summary_{n}"; st.edit(m, r)


def test_silent_microphone_gives_a_warning(monkeypatch, st, tmp_path):
    monkeypatch.setattr(pipeline, "SILENT", .5); monkeypatch.setattr(pipeline, "Cutter", lambda m: type("C", (), {"waited": 0, "add": lambda s, x: [], "end": lambda s: []})())
    def run(level, muted):
        said = []
        def source(stop):
            for _ in range(30): yield np.full(pipeline.BLOCK, level, "<i2"); time.sleep(.01)
        m = st.start("A", "daily", 1); v = pipeline.Live(st, m, tmp_path, source, "", None, None, [], said.append); v.muted = muted; v.a.join(5); v.stop()
        return sum("only silence" in x.get("text", "") for x in said)
    assert run(0, False) == 1 and run(3, False) == 0 and run(0, True) == 0


# ---- microphone found by itself
JACK = "card 1: APE [NVIDIA Jetson Orin NX APE], device 0: tegra-dlink-0 XBAR-ADMAIF1-0 []\ncard 1: APE [NVIDIA Jetson Orin NX APE], device 1: tegra-dlink-1 XBAR-ADMAIF2-1 []\n"
USB = "card 2: USBMIC [USB-MIC], device 0: USB Audio [USB Audio]\n"


def test_microphone_is_found(monkeypatch):
    from types import SimpleNamespace as N
    from app import mic
    out = {"t": JACK}; monkeypatch.setattr(mic.subprocess, "run", lambda *a, **k: N(stdout=out["t"])); monkeypatch.setattr(mic, "LOOK", 0); used = []
    assert mic.cards() == [("plughw:CARD=APE,DEV=0", 2, "3.5 mm jack")]
    def sound(dev, stop, channels):
        used.append((dev, channels))
        for i in range(3): yield i
        raise RuntimeError("Microphone stopped")
    monkeypatch.setattr(mic.pipeline, "microphone", sound); F = mic.Finder(); g = F.sound(threading.Event()); next(g); out["t"] = JACK + USB; next(g); next(g)
    assert used == [("plughw:CARD=APE,DEV=0", 2), ("plughw:CARD=USBMIC,DEV=0", 1)]  # plugged in later: used at once
    with pytest.raises(RuntimeError): list(g)
    out["t"] = ""
    with pytest.raises(RuntimeError, match="no microphone"): next(mic.Finder().sound(threading.Event()))


# ---- AI usage
def test_usage(st):
    from app import usage
    class S:
        def read(self): return {"gpu": 40., "cpu": 10., "temp": 50., "power": 9., "mem_used": 8., "mem_total": 16.}
    u = usage.Usage(st, lambda: True, S(), step=99); assert u.now() is None and u.report(24, 1)["series"] == []
    for _ in range(3): u.sample(); time.sleep(.05)
    u.save(u.rows); r = u.report(1, 1); assert r["now"]["gpu"] == 40 and r["series"][0]["mem"] == 50 and r["series"][0]["gpu_ma"] == 40
    st.x("INSERT INTO usage VALUES(1,'{}')"); u.save(u.rows); assert len(st.q("SELECT * FROM usage")) == 1; u.stop.set()  # old rows go away
    w = engines.Work()
    with w:
        with w: time.sleep(.1)
    assert .09 < w.total()[0] < .2  # two at the same time count once
    assert set(usage.Sensors().read()) >= {"gpu", "temp", "power", "cpu", "mem_used"}


def test_usage_of_the_dla(st):
    from app import usage
    class S:
        dla = True
        def read(self): return {"gpu": 40., "cpu": 10., "temp": 50., "power": 9., "mem_used": 8., "mem_total": 16.}
    ms = [500.]; u = usage.Usage(st, lambda: True, S(), step=99, dla=lambda: ms[0]); u.meter = usage.Meter()
    time.sleep(.2); u.sample(); ms[0] += 20; time.sleep(.2); u.sample(); assert u.rows[0]["dla"] == 0 and 7 < u.rows[1]["dla"] < 10.1  # 20 ms of 200
    i = st.start("M", "daily", 1); st.x("INSERT INTO figures(meeting_id,seconds,gpu) VALUES(-1,100,50)"); u.save(u.rows); u.keep(i, 100, [2.], ("A", "B"))
    r = u.glance([]); assert 3 < r["now"]["dla"] < 5.1 and r["avg"]["dla"] is None and r["avg"]["gpu"] == 50  # meetings from before have no DLA figure
    st.x("INSERT INTO usage VALUES(?,?)", time.time() - 600, json.dumps({k: v for k, v in S().read().items()} | {"ts": time.time() - 600}))
    a = u.report(1, 1)["series"]; assert a[0]["dla"] is None and a[-1]["dla"] > 3
    ms[0] += 9e9; u.sample(); assert u.rows[-1]["dla"] == 100; u.stop.set()


def test_usage_page(request):
    client.speech = Speech([]); c, d = request.getfixturevalue("client")
    r = c.get("/api/ai?hours=1&ma=2").json(); assert {"now", "series", "glance", "calls", "models_gb", "speech"} <= set(r) and r["glance"]["kind"] == "none" and c.get("/api/ai?hours=5").status_code == 422
    assert {"calls", "delay", "recent"} <= set(c.get("/api/ai/now").json()) and c.get("/api/mic").json()["name"] == "test file"


def test_glance_this_meeting_and_average(st):
    from app import usage
    class S:
        def read(self): return {"gpu": g[0], "cpu": 10., "temp": 50., "power": 9., "mem_used": 8., "mem_total": 16.}
    g = [40.]; Q, G = ("ASR", "Qwen"), ("ASR", "Gemma"); u = usage.Usage(st, lambda: True, S(), step=99)
    def hold(gpu, sec, delay, names=G, keep=True):
        i = st.start("M", "daily", 1); g[0] = gpu; u.meter = usage.Meter(); u.sample(); engines.WORK["speech"].done(delay / 2); u.keep(i if keep else None, sec, delay and [delay], names); return i
    assert u.glance([])["kind"] == "none"; hold(90, 20, 9); hold(90, 600, 0); hold(90, 600, 9, keep=False)
    r = u.glance([]); assert r["kind"] == "none" and r["count"] == 0  # too short, nobody spoke, not recorded
    hold(40, 300, 2, Q); r = u.glance([]); assert r["kind"] == "last" and r["now"]["gpu"] == 40 and r["count"] == 0 and r["avg"]["gpu"] is None
    i = hold(60, 100, 4); r = u.glance([]); assert r["now"]["speech"] == 2 and r["avg"]["delay"] == 2 and r["count"] == 1
    g[0] = 70.; u.meter = usage.Meter(); u.sample(); r = u.glance([3.], "Now"); assert r["kind"] == "live" and r["now"] == {"gpu": 70, "peak": 70, "mem": 8, "dla": None, "dla_peak": None, "speech": None, "translate": None, "delay": 3}
    assert r["avg"]["gpu"] == 45 and r["avg"]["delay"] == 2.5 and r["total"] == 400  # 300 s count three times as much as 100 s
    st.x("INSERT INTO figures(meeting_id,speech_model,translate_model,seconds,gpu,peak,mem,speech,translate,delay) SELECT -1,speech_model,translate_model,seconds,gpu,peak,mem,speech,translate,delay FROM figures WHERE meeting_id=?", i); assert u.glance([3.])["count"] == 3  # a test without a meeting
    st.x("DELETE FROM figures WHERE meeting_id<0"); st.forget(i); assert u.glance([3.])["count"] == 1; u.meter = None; u.stop.set()


def test_figures_are_kept_after_stop(request, monkeypatch):
    client.speech = Speech(["stop pump P-304"] * 99); c, d = request.getfixturevalue("client"); from app import usage; monkeypatch.setattr(usage, "SHORT", 1); G = lambda: c.get("/api/ai").json()["glance"]
    i = c.post("/api/start", json={"title": "A"}).json()["id"]; wait(lambda: G()["now"]["delay"] is not None); assert G()["kind"] == "live" and G()["title"] == "A"; time.sleep(1); c.post("/api/stop"); assert G()["kind"] == "last" and G()["title"] == "A"
    c.post("/api/start", json={"title": "Demo", "record": False, "demo": i}); assert G()["kind"] == "demo" and G()["count"] == 1; c.post("/api/stop"); assert G()["kind"] == "last" and G()["count"] == 0
    wait(lambda: c.get(f"/api/meetings/{i}").json()["status"] != "working"); c.delete(f"/api/meetings/{i}"); assert G()["kind"] == "none"


def test_mute_before_a_meeting(request):
    client.speech = Speech(["stop pump P-304"] * 99); c, d = request.getfixturevalue("client"); from app import main
    assert c.post("/api/mute", json={"on": True}).json()["on"] and c.get("/api/state").json()["muted"] and c.post("/api/sample/mic", json={"seconds": 3}).status_code == 409
    i = c.post("/api/start", json={"title": "A"}).json(); assert i["muted"]; time.sleep(1); c.post("/api/stop")
    with wave.open(str(main.box.folder(i["id"]) / "audio.wav")) as w: assert w.getnframes() > 0 and not np.frombuffer(w.readframes(w.getnframes()), "<i2").any()  # not one sound before the mute
    assert not c.get("/api/state").json()["muted"] and c.get(f"/api/meetings/{i['id']}").json()["sentences"] == []
    c.post("/api/mute", json={"on": True}); assert not c.post("/api/start", json={"title": "D", "record": False, "demo": i["id"]}).json()["muted"]; c.post("/api/stop")  # a demo does not use the microphone


def test_page_names_are_used_once():
    """The dictionary and the box titles once shared the name t_en: Add read the wrong one and never worked."""
    import re
    t = (R / "static/index.html").read_text(); made = re.findall(r'id="([a-z0-9_]+)\$\{', t); assert len(made) > 3 and len(made) == len(set(made)), sorted(made)


def test_speech_answer_has_a_limit(monkeypatch):
    """Found in the 30 minute test: the model repeated itself for 23 s and every caption waited."""
    sent = {}
    class A:
        def raise_for_status(self): pass
        def json(self): return {"text": "Start." + "感謝しています。" * 40}
    monkeypatch.setattr(engines.HTTP, "post", lambda u, **k: sent.update(k["data"]) or A())
    assert engines.HttpSpeech("http://x").text(np.zeros(16000 * 10, "float32")) == "Start." and 150 <= sent["max_tokens"] <= 250


def test_documents_open_on_the_box(request):
    from app import papers
    client.speech = Speech([]); c, d = request.getfixturevalue("client")
    for k in papers.LIST:
        r = c.get("/doc/" + k); assert r.status_code == 200 and "<h1>" in r.text and "](" not in r.text.split("<main>")[1]; assert c.get(f"/doc/{k}/file").text.startswith("# ")
    r = c.get("/doc/REPORT").text; assert '<a href="/doc/BOX">' in r and "<table>" in r and "github.com" not in r
    for k in ("README", "..%2FREADME", "SPEC.md"): assert c.get("/doc/" + k).status_code == 404
    assert papers.body("<script>x</script> **b** `a*b*`\n\n- one\n  more\n- [z](javascript:x)\n\n|a|b|\n|---|---|\n|1|2|") == '<p>&lt;script&gt;x&lt;/script&gt; <b>b</b> <code>a*b*</code></p>\n<ul><li>one more</li><li>z</li></ul>\n<div class="t"><table><tr><th>a</th><th>b</th></tr><tr><td>1</td><td>2</td></tr></table></div>'


def test_health_check(request, monkeypatch):
    client.speech = Speech(["Good morning, daily site meeting"] * 9 + ["Hello"]); c, d = request.getfixturevalue("client"); from app import main; said = []
    monkeypatch.setattr(main.box.models.tr, "translate", lambda t, to, terms=(), on=None: "バルブV-117を閉めてください。", raising=False); assert c.get("/api/health").json()["last"] is None
    monkeypatch.setattr(main.box.usage, "now", lambda: {"mem_total": 15.3, "mem_used": 9., "temp": 50})  # not the real load of this box
    S = lambda: {x["name"]: x["state"] for x in c.post("/api/health").json()["last"]["checks"]}
    r = S(); assert len(r) == 9 and r["Speech to text"] == r["Translation"] == r["Meeting data"] == r["Minutes"] == r["Fault messages"] == "ok"
    m = main.box.store.start("No minutes", "daily", 1); main.box.store.add_sentence(m, 0, 1, original="x"); main.box.store.set(m, status="draft"); main.box.send({"type": "error", "text": "The disk"}); r = S(); assert r["Minutes"] == r["Fault messages"] == "warning"
    main.box.models.speech.text = lambda *a: "Hello"; monkeypatch.setattr(main.box, "send", said.append); assert S()["Speech to text"] == "problem" and S()["Speech to text"] == "problem" and len(said) == 1  # told once, not every hour
    def broken(*a): raise OSError
    main.box.models.speech.text = broken; h = c.post("/api/health").json(); assert h["last"]["checks"][0]["text"] == "No answer (OSError)" and h["count"] == 5 and len(h["bad"]) == 4


def test_the_jack_alone_is_never_fine(request, monkeypatch):
    """The board does not tell if something is plugged into its jack (owner's page said "no microphone" above and "Fine" below, 2027-01-02)."""
    client.speech = Speech([]); c, d = request.getfixturevalue("client"); from app import health, main
    def both(): r = c.get("/api/status").json(); return health.Health.microphone(main.box.health)[0], r["mic"], r["jack"]
    monkeypatch.setattr(main.box, "mic", "plughw:CARD=APE,DEV=0"); assert both() == ("warning", "No USB microphone", True)
    monkeypatch.setattr(main.box, "mic", "plughw:CARD=Array,DEV=0"); assert both() == ("ok", "plughw:CARD=Array,DEV=0", False)
    monkeypatch.setattr(main.box, "mic", "auto")
    for name, want in (("", ("warning", "Not found", False)), ("3.5 mm jack", ("warning", "No USB microphone", True)), ("USB-MIC", ("ok", "USB-MIC", False))): monkeypatch.setattr(main.finder, "show", lambda: {"name": name}); assert both() == want


def test_choose_a_microphone(monkeypatch):
    from types import SimpleNamespace as N
    from app import mic
    B = USB.replace("card 2: USBMIC [USB-MIC]", "card 3: Second [Table Mic]"); out = {"t": JACK + USB + B}; used = []
    monkeypatch.setattr(mic.subprocess, "run", lambda *a, **k: N(stdout=out["t"])); monkeypatch.setattr(mic, "LOOK", 0)
    def sound(dev, stop, channels):
        used.append(dev)
        while True: yield 0
    monkeypatch.setattr(mic.pipeline, "microphone", sound); F = mic.Finder(); g = F.sound(threading.Event()); [next(g) for _ in range(5)]; assert len(used) == 1  # does not jump by itself
    s = F.show(); assert s["auto"] and s["name"] == "USB-MIC" and [x["now"] for x in s["list"]] == [True, False, False]
    F.want = "plughw:CARD=APE,DEV=0"; next(g); next(g); assert used[-1] == F.want and F.show()["name"] == "3.5 mm jack"
    F.want = "plughw:CARD=Second,DEV=0"; next(g); next(g); assert used[-1] == F.want
    out["t"] = JACK + USB; assert F.pick(mic.cards())[2] == "USB-MIC"  # the chosen one is gone: the best of the others


def test_drop_a_meeting(request):
    client.speech = Speech(["stop pump P-304"] * 9); c, d = request.getfixturevalue("client")
    ids = []
    for _ in range(2):
        i = c.post("/api/start", json={"title": "Secret"}).json()["id"]; assert c.delete(f"/api/meetings/{i}").status_code == 409; time.sleep(.6); c.post("/api/stop"); ids.append(i)
    a, b = ids
    for i in ids: c.post(f"/api/meetings/{i}/save", json={}); assert (d / f"d/meetings/{i}/audio.wav").exists()  # a saved one can be discarded too
    n = len(c.get(f"/api/meetings/{b}").json()["sentences"]); ids_ = lambda u: [m["id"] for m in c.get(u).json()]
    assert c.delete(f"/api/meetings/{b}").status_code == 200 and c.get(f"/api/meetings/{b}").status_code == 404 and ids_("/api/meetings") == [a] and ids_("/api/deleted") == [b] and (d / f"d/meetings/{b}/audio.wav").exists()
    assert c.post("/api/start", json={"title": "x", "demo": b}).status_code == 404 and c.delete(f"/api/deleted/{a}").status_code == 404 and c.post(f"/api/deleted/{a}/undo").status_code == 404 and c.delete(f"/api/meetings/{b}").status_code == 404
    assert c.post(f"/api/deleted/{b}/undo").status_code == 200 and ids_("/api/meetings") == [b, a] and len(c.get(f"/api/meetings/{b}").json()["sentences"]) == n and c.get("/api/deleted").json() == []
    c.delete(f"/api/meetings/{b}"); assert c.delete(f"/api/deleted/{b}").status_code == 200 and not (d / f"d/meetings/{b}").exists() and ids_("/api/deleted") == [] and ids_("/api/meetings") == [a]
    assert c.delete("/api/meetings/99").status_code == 404 and c.post("/api/mic", json={"id": "x"}).status_code == 409


def test_save_scripts_only(request):
    client.speech = Speech(["stop pump P-304"] * 9); c, d = request.getfixturevalue("client")
    i = c.post("/api/start", json={"title": "A"}).json()["id"]; assert c.post(f"/api/meetings/{i}/save", json={}).status_code == 409; time.sleep(1); c.post("/api/stop")
    n = len(c.get(f"/api/meetings/{i}").json()["sentences"]); assert n and (d / f"d/meetings/{i}/audio.wav").exists()
    m = c.post(f"/api/meetings/{i}/save", json={"text_only": True}).json()
    assert m["approved_at"] and m["media"] == [] and len(m["sentences"]) == n and not (d / f"d/meetings/{i}").exists()
    assert c.put(f"/api/meetings/{i}", json={"minutes_en": "x"}).status_code == 409 and c.post(f"/api/meetings/{i}/save", json={}).status_code == 409


def test_save_while_minutes_are_written(st):
    m = st.x("INSERT INTO meeting(title,status) VALUES('A','working')"); st.lock_meeting(m, "2026-12-26 15:00")
    assert st.meeting(m)["status"] == "working"; st.edit(m, {"minutes_en": "done"}); st.ready(m)
    r = st.meeting(m); assert r["status"] == "approved" and r["minutes_en"] == "done"
    n = st.x("INSERT INTO meeting(title,status) VALUES('B','working')"); st.ready(n); assert st.meeting(n)["status"] == "draft"


def test_usage_chart_is_live(st):
    from app import usage
    class S:
        def read(self): return {"gpu": 40., "cpu": 10., "temp": 50., "power": 9., "mem_used": 8., "mem_total": 16.}
    u = usage.Usage(st, lambda: False, S(), step=99); t = time.time(); base = S().read() | {"live": False, "speech": 0, "translate": 0}
    for i in (50, 40, 30): st.x("INSERT INTO usage VALUES(?,?)", t - i * 60, json.dumps(base | {"ts": t - i * 60}))
    u.fine = [base | {"ts": t - i * 10} for i in range(120, 0, -1)]; u.sample(); time.sleep(.05); u.sample()
    a = u.report(1, 1)["series"]; assert len(a) == 124 and [x["ts"] for x in a] == sorted(x["ts"] for x in a) and time.time() - a[-1]["ts"] < 2
    b = u.report(24, 1)["series"]; assert len(b) == 4 and time.time() - b[-1]["ts"] < 2; u.stop.set()


def test_demo_plays_a_saved_meeting(request):
    client.speech = Speech(["stop pump P-304"] * 99); c, d = request.getfixturevalue("client"); from app import main
    i = c.post("/api/start", json={"title": "A"}).json()["id"]; assert c.get("/api/state").json()["live"]["demo"] == 0; time.sleep(1.6); c.post("/api/stop")
    b = {"title": "Demo", "record": False, "demo": i}; assert c.post("/api/start", json=b | {"demo": 999}).status_code == 404 and c.get("/api/state").json()["live"] is None
    m = c.post("/api/start", json=b).json(); assert m["demo"] > 4 and m["demo_of"] == i and c.get(m["demo_url"]).status_code == 200
    wait(lambda: c.get("/api/state").json()["live"]["sentences"]); r = c.post("/api/seek", json={"at": 9999}).json(); assert m["demo"] - 5 < r["at"] < m["demo"] - 3; r = c.post("/api/seek", json={"at": 1}).json()
    s = c.get("/api/state").json()["live"]; assert r["at"] == 1 and 1 <= s["elapsed"] < 1.5 and not s["sentences"] and c.post("/api/seek", json={"at": -1}).status_code == 422; wait(lambda: c.get("/api/state").json()["live"]["sentences"])
    assert c.delete(f"/api/meetings/{i}").status_code == 409 and main.box.folder(i).exists(); c.post("/api/stop"); assert [x["id"] for x in c.get("/api/meetings").json()] == [i]
    assert c.post("/api/seek", json={"at": 1}).status_code == 409


def test_demo_is_a_meeting_of_its_own(request):
    client.speech = Speech([f"stop pump P-{i}" for i in range(300, 500)]); c, d = request.getfixturevalue("client"); from app import main
    i = c.post("/api/start", json={"title": "A"}).json()["id"]; time.sleep(1.6); c.post("/api/stop"); wait(lambda: c.get(f"/api/meetings/{i}").json()["status"] == "draft"); old = c.get(f"/api/meetings/{i}").json()
    m = c.post("/api/start", json={"title": "Demo: A", "record": True, "demo": i}).json(); assert m["id"] != i and c.delete(f"/api/meetings/{i}").status_code == 409; l = main.box.live
    wait(lambda: len(c.get("/api/state").json()["live"]["sentences"]) > 0, 30); main.box.tape.again = True; wait(lambda: l.kept); time.sleep(.5); s = main.box.store.add_sentence(m["id"], l.kept + 1, l.kept + 2, en="second time")["id"]
    j = c.post("/api/stop").json()["id"]; new = c.get(f"/api/meetings/{j}").json(); assert j == m["id"] and new["title"] == "Demo: A" and new["sentences"] and s not in [x["id"] for x in new["sentences"]] and abs(new["seconds"] - l.kept) < .01
    with wave.open(str(d / f"d/meetings/{j}/audio.wav")) as w: assert abs(w.getnframes() / 16000 - l.kept) < .11
    c.delete(f"/api/meetings/{j}"); assert c.get(f"/api/meetings/{i}").json() == old  # the original is untouched


def test_jump_in_a_recording(tmp_path):
    import wave
    with wave.open(str(tmp_path / "a.wav"), "wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(np.repeat(np.arange(10, dtype="<i2"), 1600).tobytes())
    t = pipeline.Tape(); g = pipeline.sound_file(str(tmp_path / "a.wav"), threading.Event(), speed=1000, again=.1, tape=t); f = lambda n: [int(next(g)[0]) for _ in range(n)]
    assert f(2) == [0, 1] and not t.again; t.to = .7; assert f(5) == [7, 8, 9, 0, 0]; t.to = .3; assert f(2) == [3, 4]; t.to = 99; assert f(2) == [0, 0] and t.again


def test_licenses(request):
    c, d = request.getfixturevalue("client"); L = c.get("/api/licenses").json(); T = {x["name"].split()[0]: c.get(f"/api/licenses/{x['id']}").json()["text"] for x in L}
    assert L[0]["name"] == "MeetBox" and "Apache License" in T["MeetBox"] and "AFFERO" not in T["MeetBox"].upper()
    assert "ggml authors" in T["llama.cpp"] and "Alibaba" in T["Qwen3"] and "GNU GENERAL PUBLIC LICENSE" in T["FFmpeg"] and "NVIDIA" in T["NVIDIA"] and "Silero" in T["Silero"]
    assert all(len(t) > 200 for n, t in T.items()), [n for n, t in T.items() if len(t) <= 200]
    assert all(x["license"] for x in L) and c.get("/api/licenses/9999").status_code == 404
    from app import VERSION
    assert c.get("/api/status").json()["version"] == VERSION and "Conan Chang" in T["MeetBox"] and "WARRANTY" in T["MeetBox"].upper()


def test_sound_file_starts_over(tmp_path):
    import wave
    from app import pipeline
    with wave.open(str(tmp_path / "a.wav"), "wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(b"\1\0" * 3200)
    g = pipeline.sound_file(str(tmp_path / "a.wav"), threading.Event(), speed=1000, again=.1); assert [int(next(g)[0]) for _ in range(7)] == [1, 1, 0, 1, 1, 0, 1]


# ---- sentences cut in the middle, checked with the owner's 9 minute recording
def test_finish_a_cut_sentence():
    from app import pipeline as p
    assert p.split_end("It is done. Today we build two agents that learn and take.") == ("It is done.", "Today we build two agents that learn and take.")
    assert p.split_end("Set it up at zapier.com and version 5.5 of") == ("", "Set it up at zapier.com and version 5.5 of") and p.split_end("はい。友達は") == ("はい。", "友達は")
    full = "Figure it out. Today we build two agents that learn and take repetitive work off your hands. One runs."
    assert p.rest_from(full, "Today we build two agents that learn and take.") == "Today we build two agents that learn and take repetitive work off your hands. One runs."
    assert p.rest_from("確かに。もしここで真顔で言われたら変ですよね。", "もしこここで。").startswith("もしここで真顔") and p.rest_from("Something else", "全然違う話です") is None
    assert p.join("the end of.", "the pump") == "the end of the pump" and p.join("もしここで。", "真顔で") == "もしここで真顔で"


def test_stuck_speech_model():
    assert engines.unloop("私も同じ気持ちでそう。この技術を採用する。この技術を採用する。") == "私も同じ気持ちでそう。この技術を採用する。" and engines.unloop("これを使います。" + "この技術を採用している。" * 90) == "これを使います。"
    assert engines.unloop("はい、はい。No, no, no. Pump P-304 stops.") == "はい、はい。No, no, no. Pump P-304 stops."


def test_translation_in_the_wrong_language():
    said = []
    class M:
        name = "m"
        def chat(self, system, user, n, **k): said.append(system); return ["因为我们不会编写任何代码，那个文件夹很重要。", "コードは書きません。"][len(said) - 1]
    assert engines.LlmTranslator(M()).translate("We won't write code.", "ja") == "コードは書きません。" and len(said) == 2
    assert engines.foreign("Yes,ですね. Living in Japan", "en") and not engines.foreign("安全第一", "ja") and not engines.foreign("打开Claw Desktop", "zh")


def test_small_number_words_are_no_mistake():
    e = checks.number_error
    assert not e("One link is in the description, for the second time, twice.", "説明にリンクが1つあります。") and not e("这期我翻两遍", "I translated it for this episode.") and not e("3,000 code changes per month", "一个月三千次代码改动")
    assert e("Open valve 2 now", "バルブを開けてください") and e("two pumps", "3台のポンプ") and e("Wait 20 minutes", "お待ちください") and e("P-304 at 6.5 bar", "P-304は5.6バール") and not checks.codes("it should be 100% correct")
    assert not e("十七分半", "17 minutes and 30 seconds") and not e("We'll use it for the second agent in one folder", "1つのフォルダ、2番目のエージェント") and not e("一个月三千次", "1か月に3,000回")
    assert checks.compare("他不可能每一次都盯着看", "he couldn't watch every time", "zh", "en") == "" and checks.compare("头衔一点都不可爱", "The title is rather harsh", "zh", "en") == ""


def test_joined_text_must_agree():
    from app import pipeline as p
    parts = "one of them even runs every morning and you won't need to write. A single line of code."
    assert p.agrees("One of them even runs every morning, and you won't need to write a single line of code.", parts)
    assert not p.agrees("このエンジニアが台上で言う。", "私も同じ気持ちで。他干了一件很疯狂的事") and not p.agrees("One of them even runs.", parts)
    assert engines.western("Back in the folder， the first file。It is") == "Back in the folder, the first file. It is" and engines.western("好，走。") == "好，走。"


def test_minutes_of_a_long_meeting(st):
    import httpx
    from app import minutes as mi
    asked = []
    class M:
        def chat(self, system, user, n, **k):
            asked.append(user)
            if mi.tokens(system + user) + n > mi.ROOM: raise httpx.HTTPStatusError("too long", request=None, response=None)
            if len(asked) == 1: return '{"summary_1": "cut'  # broken answer once
            return json.dumps({"summary_1": ["A"], "summary_2": ["B"], "summary_3": ["C"]})
    S = [{"id": i, "unclear": 0, "lang": "ja", "original": "今日はポンプの点検をして、午後二時から四時まで二番エリアに入りません。" * 2, "en": "", "ja": "", "zh": ""} for i in range(1, 200)]
    r = mi.write(M(), {"sentences": S, "langs": ["en", "ja", "zh"], "template": "daily"}); assert r["minutes_en"].startswith("A") and r["minutes_zh"]
    assert all(any(f"[{i}]" in u for u in asked[1:]) for i in range(1, 200))  # nothing left out


def test_write_minutes_again(request):
    client.speech = Speech(["stop pump P-304"] * 9); c, d = request.getfixturevalue("client")
    i = c.post("/api/start", json={"title": "A"}).json()["id"]; time.sleep(1); c.post("/api/stop"); time.sleep(.5)
    from app import main
    main.box.store.x("UPDATE meeting SET minutes_en='',minutes_ja='',minutes_zh='',status='approved',approved_at='x' WHERE id=?", i); main.box.writer.llm = lambda: None
    assert c.post(f"/api/meetings/{i}/rewrite").json()["status"] == "working"; time.sleep(.7); assert c.get(f"/api/meetings/{i}").json()["status"] == "approved"
    main.box.store.set(i, minutes_en="x"); assert c.post(f"/api/meetings/{i}/rewrite").status_code == 409


def test_output_on_the_monitor(request, tmp_path):
    import wave
    from app import main, speaker
    f = tmp_path / "a.wav"; o = tmp_path / "out"
    with wave.open(str(f), "wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(np.arange(48000, dtype="<i2").tobytes())
    p = speaker.Player(lambda: ("x", "TV"), ("sh", "-c", f"cat > {o}")); assert p.play(str(f), 1.0) == "TV"; p.now["t"].join(5)
    x = np.frombuffer(o.read_bytes(), "<i2"); assert len(x) == 32000 and x[0] == speaker.louder(np.array([16000], "<i2"))[0]  # from second 1 to the end
    q = speaker.Player(lambda: ("x", "TV"), ("sh", "-c", "exec sleep 9")); q.play(str(f), 0); t = q.now; q.play(str(f), 0.1); assert q.now is t; q.play(str(f), 2); assert q.now is not t; q.stop(); assert q.now is None and not t["t"].is_alive()
    c, d = request.getfixturevalue("client"); i = c.post("/api/start", json={"title": "A"}).json()["id"]; time.sleep(1); c.post("/api/stop")
    main.player.find = lambda: None; assert c.post("/api/out", json={"meeting": i, "at": 0}).status_code == 409 and c.post("/api/out", json={"meeting": 999}).status_code == 404 and c.post("/api/out", json={"meeting": 0}).status_code == 200
    assert abs(int(speaker.louder(np.array([32767, -32768], "<i2"))[1])) <= 32000


def test_box_itself_can_always_open_the_page():
    from app import serve
    assert serve.addresses("100.64.0.9") == ["100.64.0.9", "127.0.0.1"] and serve.addresses("0.0.0.0") == ["0.0.0.0"]
    for h in serve.addresses("100.64.0.9"): s = serve.listen(h, 0); s.listen(); s.close()  # the first address does not exist here


# ---- a saved meeting of the owner, 2026-12-27: three false warnings
@pytest.mark.parametrize("a,b,la,lb,bad", [
    ("馆内收藏了多达七十余万件的珍贵。", "The museum houses more than 700,000 precious items.", "zh", "en", ""), ("館内には70万点以上の貴重な品があります。", "More than 700,000 items.", "ja", "en", ""),
    ("馆内收藏了多达七十余万件的珍贵。", "館内には70万点以上の貴重な品が収蔵されております。", "zh", "ja", ""), ("馆内收藏了七十余万件。", "The museum houses 70,000 items.", "zh", "en", "Numbers"),
    ("It cost 1.2 million.", "120万円かかりました。", "en", "ja", ""), ("It cost 1.2 million.", "12万円かかりました。", "en", "ja", "Numbers"),
    ("映画の舞台にもなり、九分のレトロで独特な街並み", "It became a setting for movies, and the retro townscape", "ja", "en", ""), ("九州は夜に美しいです。", "Kyushu is beautiful at night.", "ja", "en", ""), ("九分間待ってください。", "Please wait.", "ja", "en", "Numbers"),
    ("民主主義と自由が容易に得られたものではないことを思い出す", "reminisce about the hard-won democracy", "ja", "en", ""), ("バルブを開けないこと。", "Open the valve.", "ja", "en", "Not")])
def test_false_warnings_of_a_saved_meeting(a, b, la, lb, bad): r = checks.compare(a, b, la, lb); assert (bad in r) if bad else r == "", r


def test_save_chosen_transcripts(request):
    client.speech = Speech(["stop pump P-304"] * 9); c, d = request.getfixturevalue("client"); st = __import__("app.main", fromlist=["x"]).box.store
    i = c.post("/api/start", json={"title": "A", "langs": ["en"]}).json()["id"]; time.sleep(1); c.post("/api/langs", json={"langs": ["en", "zh"]}); c.post("/api/langs", json={"langs": ["zh"]}); time.sleep(.5); c.post("/api/stop")
    wait(lambda: c.get(f"/api/meetings/{i}").json()["status"] == "draft"); m = c.get(f"/api/meetings/{i}").json(); assert m["shown"] == ["en", "zh"] and m["kept"] == [] and m["seconds"] > 1 and "t_speech" in m
    st.edit(i, {"minutes_zh": "总"}); s = st.add_sentence(m["id"], 90, 91, lang="zh", original="停", zh="停", en="Stop")["id"]
    assert c.post(f"/api/meetings/{i}/save", json={"transcripts": ["ja"]}).status_code == 400 and c.post(f"/api/meetings/{i}/save", json={"transcripts": ["xx"]}).status_code == 422
    m = c.post(f"/api/meetings/{i}/save", json={"transcripts": ["en"]}).json(); assert m["kept"] == ["en"] and m["minutes_zh"] == "总" and all(not x["zh"] and x["en"] for x in m["sentences"]) and m["media"]
    assert st.sentence(s)["original"] == "" and m["sentences"][0]["original"] and not c.get("/api/search", params={"q": "停"}).json()


def test_transcripts_wait_for_the_minutes(st):
    m = st.start("A", "daily", 1, ("en", "ja")); st.add_sentence(m, 0, 1, lang="ja", original="止", ja="止", en="Stop"); st.set(m, status="working"); st.lock_meeting(m, "x", ["en"])
    assert st.meeting(m)["sentences"][0]["ja"] == "止"; st.ready(m); s = st.meeting(m)["sentences"][0]; assert not s["ja"] and not s["original"] and s["en"] == "Stop"
    assert minutes.said(s) == "Stop"


# ---- both pieces of a cut sentence are corrected when the rest has arrived
def mend(monkeypatch, st, tmp_path, pieces, full, mark=False):
    """pieces: (seconds, cut, text). Returns what the screen got and the saved sentences."""
    monkeypatch.setattr(pipeline, "WHOLE", False); said = []
    class Sp:
        name = "s"; n = 0
        def text(self, x, terms=()): return next((t for (s, _, t) in pieces if len(x) == int(s * 16000)), full)
    class T:
        name = "t"
        def translate(self, t, to, terms=(), on=None):
            time.sleep(.03)
            if on and on("x") is False: raise engines.Stopped()
            return f"{to}: {t}"
    class Cut:
        waited = n = 0; cut = False; loud = []
        def __init__(self, m): self.k = 0; self.left = list(pieces); self.t = 0
        def add(self, x):
            self.k += 1; self.cut = False
            if not self.left or self.k % 20: return []
            if mark and len(self.left) == 1: v.store.x("UPDATE sentence SET wrong='heard'")
            s, self.cut, _ = self.left.pop(0); a = self.t; self.t += s; self.n += 1; return [(a, np.ones(int(s * 16000), np.float32))]
        def end(self): return []
    def source(stop):
        while not stop.is_set(): yield np.zeros(pipeline.BLOCK, "<i2"); time.sleep(.02)
    monkeypatch.setattr(pipeline, "Cutter", Cut); m = st.start("A", "daily", 1, ("en", "ja")); v = pipeline.Live(st, m, tmp_path, source, "", Sp(), T(), [], said.append, ("en", "ja"))
    time.sleep(.02 * 20 * len(pieces) + 1.2); v.stop(); return [x for x in said if x["type"] == "mend"], st.sentences(m)

def test_translation_of_the_first_sentences_is_used_again():
    f = pipeline.first_sentences; assert f("It is so. That is why three or.", "It is so.", "そうです。だから三つか。") == "そうです。" and f("はい。友達は。", "はい。", "Yes. My friend.") == "Yes."
    assert f("It is so. That is why three or.", "It is so.", "そうで、だから三つか。") == "" and f("A. B. C.", "A. B.", "あ。い。う。") == "あ。い。"


P1, P2 = "It is an island. That is why a lot of places will have three or.", "Four different historical names."
FULL = "It is an island. That is why a lot of places will have three or four different historical names."

def test_cut_sentence_is_corrected(monkeypatch, st, tmp_path):
    d, s = mend(monkeypatch, st, tmp_path, [(6, True, P1), (4, False, P2)], FULL)
    assert [x["en"] for x in s] == ["It is an island.", "That is why a lot of places will have three or four different historical names."] and s[1]["ja"] == "ja: " + s[1]["en"] and s[0]["t_end"] == s[1]["t_start"] < 6
    assert len(d) == 1 and d[0]["gone"] == 0 and [x["id"] for x in d[0]["s"]] == [x["id"] for x in s] and s[1]["delay"]


def test_cut_sentence_without_a_stop_becomes_one(monkeypatch, st, tmp_path):
    d, s = mend(monkeypatch, st, tmp_path, [(6, True, "A lot of places will have three or."), (4, False, P2)], "A lot of places will have three or four different historical names.")
    assert len(s) == 1 and s[0]["en"].endswith("three or four different historical names.") and s[0]["t_start"] == 0 and d[0]["gone"] and d[0]["gone"] != s[0]["id"]


@pytest.mark.parametrize("k", ["ended", "not cut", "marked", "other words", "too long"])
def test_pieces_that_stay_as_they_are(monkeypatch, st, tmp_path, k):
    a, b, full, sec = P1, P2, FULL, 6
    if k == "ended": a, b, full = "These changes are on the map.", "So let us go there now.", "These changes are on the map. So let us go there now."
    if k == "other words": full = "Something completely different was heard here this time."
    if k == "too long": a, full, sec = "A lot of places will have three or.", "A lot of places will have three or four different historical names.", 14
    d, s = mend(monkeypatch, st, tmp_path, [(sec, k != "not cut", a), (4, False, b)], full, mark=k == "marked"); assert not d and [x["en"] for x in s] == [a, b]


def test_meeting_goes_to_another_box(st, tmp_path):
    from app import demo
    m = st.start("D", "daily", 1, ("en", "ja")); st.add_sentence(m, 0, 1, lang="ja", original="止", ja="止", en="Stop", delay=2.1); st.set(m, status="approved", approved_at="x", minutes_en="M", seconds=9)
    (tmp_path / "a/meetings/1").mkdir(parents=True); (tmp_path / "a/meetings/1/audio.wav").write_bytes(b"RIFFx"); st.x("INSERT INTO media(meeting_id,kind,file) VALUES(?,'audio','audio.wav')", m); demo.pack(st, tmp_path / "a", m, tmp_path / "p")
    n = Store(str(tmp_path / "b.db")); n.start("other", "daily", 1); i = demo.unpack(n, tmp_path / "b", tmp_path / "p"); r = n.meeting(i)
    assert i == 2 and r["title"] == "D" and r["minutes_en"] == "M" and r["sentences"][0]["ja"] == "止" and r["media"][0]["url"] == "/media/2/audio.wav" and (tmp_path / "b/meetings/2/audio.wav").read_bytes() == b"RIFFx"
    assert demo.unpack(n, tmp_path / "b", tmp_path / "p") is None and [x["sound"] for x in n.meetings()] == [1, 0]


# ---- save folders
@pytest.fixture
def fold(st, tmp_path, monkeypatch):
    """Folders with a box and a pretend USB disk, without the background thread."""
    from app import folders
    import types
    (tmp_path / "usb").mkdir(); monkeypatch.setenv("MB_SAVED", str(tmp_path / "saved")); monkeypatch.setenv("MB_PLACES", f"STICK={tmp_path}/usb"); sent = []; kept_ = {}
    b = types.SimpleNamespace(store=st, data=tmp_path / "d", models=types.SimpleNamespace(saved=kept_.get, save=kept_.__setitem__), send=sent.append, folder=lambda i: tmp_path / "d/meetings" / str(i)); f = folders.Folders(b, start=False); f.sent = sent
    def meet(title="Site / A: 1?", t0=100., kept=()):
        i = st.start(title, "daily", 0, ("en", "zh")); st.set(i, t0=t0, started="2026-12-28 09:00", seconds=70); b.folder(i).mkdir(parents=True); (b.folder(i) / "audio.wav").write_bytes(b"RIFF"); (b.folder(i) / "video1.mp4").write_bytes(b"film")
        st.x("INSERT INTO media(meeting_id,kind,file) VALUES(?,'audio','audio.wav')", i); st.x("INSERT INTO media(meeting_id,kind,file,offset) VALUES(?,'video','video1.mp4',1.5)", i)
        a = st.add_sentence(i, 61, 62, lang="zh", original="水泵", en="Pump", zh="水泵停机"); st.edit(i, {"minutes_en": "Done", "minutes_zh_hans": "会议", "actions": [{"who": "Li", "what_en": "Check", "sid": a["id"]}]}); st.set(i, status="draft"); f.want(i); st.lock_meeting(i, "2026-12-28 10:00", kept); return i
    f.meet = meet; return f


def test_folder_of_a_saved_meeting_and_back(fold, st, tmp_path):
    i = fold.meet(); before = st.meeting(i); fold.work(); d = tmp_path / "saved/Site _ A_ 1_"; n = {x.name for x in d.iterdir()}
    assert n == {"audio.wav", "video1.mp4", "meeting.json", "Minutes - English.txt", "Minutes - Chinese Simplified.txt", "Minutes - Chinese Traditional.txt", "Transcript - English.txt", "Transcript - Chinese Simplified.txt", "Transcript - Chinese Traditional.txt"}
    t = (d / "Transcript - Chinese Traditional.txt").read_text(encoding="utf-8-sig"); assert "[0:01:01] 水泵停機" in t and "- Li: Check" in (d / "Minutes - English.txt").read_text(encoding="utf-8-sig")
    assert "is in the folder" in fold.sent[-1]["text"] and st.meeting(i)["copied"].endswith("Site _ A_ 1_") and not fold.waiting() and [x["here"] for x in fold.saved()] == ["list"]
    with pytest.raises(ValueError, match="already"): fold.bring("box", d.name)
    st.set(i, deleted="x"); assert fold.saved()[0]["here"] == "deleted"
    with pytest.raises(ValueError, match="Undo"): fold.bring("box", d.name)
    st.forget(i); shutil.rmtree(tmp_path / "d/meetings"); j = fold.bring("box", d.name); r = st.meeting(j)
    for k in ("title", "t0", "started", "minutes_en", "minutes_zh_hant", "seconds", "langs", "approved_at", "status"): assert r[k] == before[k], k
    assert r["sentences"][0]["original"] == "水泵" and r["actions"][0]["sid"] == r["sentences"][0]["id"] and [(x["kind"], x["offset"]) for x in r["media"]] == [("audio", 0), ("video", 1.5)] and (tmp_path / f"d/meetings/{j}/video1.mp4").read_bytes() == b"film" and d.is_dir()


def test_folder_only_what_was_chosen(fold, st, tmp_path):
    i = fold.meet(kept=("en",)); shutil.rmtree(tmp_path / f"d/meetings/{i}"); st.x("DELETE FROM media WHERE meeting_id=?", i); fold.work(); d = tmp_path / "saved/Site _ A_ 1_"
    n = {x.name for x in d.iterdir()}; assert "Transcript - English.txt" in n and not any("Transcript - Chinese" in x for x in n) and not n & {"audio.wav", "video1.mp4"} and "水泵" not in (d / "meeting.json").read_text(encoding="utf-8")


def test_folder_on_a_disk_that_is_away(fold, st, tmp_path):
    P = lambda: [x["id"] for x in fold.places()]; assert P() == ["box", "USB disk:STICK"]; fold.choose("USB disk:STICK"); (tmp_path / "usb").rename(tmp_path / "x"); assert P() == ["box"]
    i = fold.meet(); fold.work(); fold.work(); assert len(fold.sent) == 1 and "not in the folder yet" in fold.sent[0]["text"] and fold.show()["waiting"][0]["note"] == "Waiting for USB disk STICK: connect it" and not (tmp_path / "usb").exists()
    (tmp_path / "x").rename(tmp_path / "usb"); fold.work(); assert (tmp_path / "usb/MeetBox/Site _ A_ 1_/audio.wav").is_file() and not fold.waiting() and [x["place"] for x in fold.saved()] == ["USB disk:STICK"]
    with pytest.raises(ValueError): fold.choose("USB disk:OTHER")
    fold.choose("off"); st.set(i, copied=""); assert not fold.want(i) and not fold.waiting()


def test_folder_never_overwrites_another_one(fold, st, tmp_path):
    r = tmp_path / "saved"; (r / "Site _ A_ 1_").mkdir(parents=True); (r / "Site _ A_ 1_/mine.txt").write_text("keep"); i = fold.meet(); fold.work(); assert (r / "Site _ A_ 1_/mine.txt").read_text() == "keep" and (r / "Site _ A_ 1_ (2)/audio.wav").is_file()
    st.set(i, minutes_en="New"); fold.want(i); fold.work(); assert sorted(x.name for x in r.iterdir()) == ["Site _ A_ 1_", "Site _ A_ 1_ (2)"] and "New" in (r / "Site _ A_ 1_ (2)/Minutes - English.txt").read_text(encoding="utf-8-sig")
    fold.meet(t0=200.); fold.work(); assert (r / "Site _ A_ 1_ (3)").is_dir()


def test_folder_when_the_disk_is_full(fold, st, tmp_path, monkeypatch):
    from app import demo
    i = fold.meet(); real = demo.shutil.copyfile
    def full(a, b): real(a, b); raise OSError(28, "No space left on device")
    monkeypatch.setattr(demo.shutil, "copyfile", full); fold.work(); assert fold.note[i] == "No room there" and list((tmp_path / "saved").iterdir()) == []
    monkeypatch.setattr(demo.shutil, "copyfile", real); fold.work(); assert not fold.waiting() and i not in fold.note


def test_folder_from_a_stranger(fold, st, tmp_path):
    r = tmp_path / "saved"; fold.meet(); fold.work(); d = r / "Site _ A_ 1_"; j = json.loads((d / "meeting.json").read_text(encoding="utf-8")); n = len(st.q("SELECT 1 FROM meeting"))
    def bad(name, f=None, raw=None): x = json.loads(json.dumps(j)); x["meeting"]["t0"] = 999; f and f(x); (r / name).mkdir(); (r / name / "meeting.json").write_text(raw or json.dumps(x)); return name
    for name, raw in (("a", "nonsense"), ("b", "[]"), ("c", '{"meeting":5}'), ("e", "{}")): bad(name, raw=raw)
    for x in ("a", "b", "c", "e", "../saved", ".", "", "/etc", "missing"):
        with pytest.raises(ValueError): fold.bring("box", x)
    assert len(fold.saved()) == 1 and len(st.q("SELECT 1 FROM meeting")) == n
    def f(x): x["media"] = [{"kind": "video", "file": "../../../etc/passwd"}, {"kind": "video", "file": "video1.mp4"}, {"kind": "audio", "file": "audio.wav", "offset": float("nan")}]; x["meeting"] |= {"status": "live", "langs": "en,<b>", "seconds": float("inf"), "started": "<img>"}; x["sentences"][0] |= {"t_start": "x", "lang": "\"><b>"}
    bad("f", f); (r / "f/video1.mp4").symlink_to("/etc/passwd"); m = st.meeting(fold.bring("box", "f")); assert m["media"] == [] and m["status"] == "approved" and m["langs"] == ["en"] and m["started"] == "" and m["sentences"][0]["lang"] == "" and m["sentences"][0]["t_start"] == 0; json.dumps(m, allow_nan=False)


def test_connected_disks():
    from app import folders as F
    t = "1 2 8:1 / /plug/media rw shared:1 - ext4 /dev/a rw\n1 2 8:2 / /plug/media/MY\\040STICK rw master:1 - exfat /dev/b rw\n1 2 8:3 / /plug/mnt/share rw - cifs //x/y rw\n1 2 8:4 / /plug/media/CD ro - iso9660 /dev/c ro\n1 2 8:5 / /media/frigate rw - ext4 /dev/d rw"
    assert F.mounts(t) == [("/plug/media/MY STICK", "exfat"), ("/plug/mnt/share", "cifs")] and F.safe('a/b:c*?. ') == "a_b_c__" and F.safe("CON") == "_CON" and F.safe("..") == "meeting" and len(F.safe("会" * 200).encode()) <= 180


def test_disks_of_nvs_are_not_offered(fold, tmp_path):
    (tmp_path / "usb/nvs-backup").mkdir(); assert [x["id"] for x in fold.places()] == ["box"]


def test_folder_on_the_page(request, tmp_path, monkeypatch):
    monkeypatch.setenv("MB_SAVED", str(tmp_path / "saved")); client.speech = Speech(["stop pump P-304"] * 99); c, d = request.getfixturevalue("client")
    i = c.post("/api/start", json={"title": "A"}).json()["id"]; time.sleep(1.5); c.post("/api/stop"); assert c.post(f"/api/meetings/{i}/folder").status_code == 409; c.post(f"/api/meetings/{i}/save", json={})
    wait(lambda: c.get(f"/api/meetings/{i}").json()["copied"]); assert (tmp_path / "saved/A/audio.wav").is_file() and c.get("/api/folders").json()["now"] == "box" and c.get("/api/folders/saved").json()[0]["here"] == "list"
    assert c.post("/api/folders", json={"id": "nothing"}).status_code == 409 and c.post("/api/folders/bring", json={"place": "box", "folder": "A"}).status_code == 409
    c.delete(f"/api/meetings/{i}"); assert c.get("/api/deleted").json()[0]["copied"]; c.delete(f"/api/deleted/{i}"); assert (tmp_path / "saved/A").is_dir(); j = c.post("/api/folders/bring", json={"place": "box", "folder": "A"}).json()["id"]; assert c.get(f"/media/{j}/audio.wav").status_code == 200
    c.post("/api/folders", json={"id": "off"}); assert c.post(f"/api/meetings/{j}/folder").status_code == 409


# ---- cameras
CAM = {"type": "ip", "name": "Room", "address": "192.0.2.7", "user": "me", "password": "p@ss/#1$", "main": "/stream1", "sub": "/stream2"}


SEEN = []
@pytest.fixture
def cams(tmp_path, monkeypatch):
    from app import cameras
    monkeypatch.setattr(cameras, "look", lambda url: SEEN.append(url) or {"w": 1280, "h": 720, "codec": "H.264"}); SEEN.clear()
    monkeypatch.setattr(cameras.shutil, "which", lambda n: None); c = cameras.Cameras(tmp_path); yield c; c.close()


def test_camera_login_stays_on_the_box(cams, tmp_path):
    i = cams.put(CAM); assert "p@ss" not in json.dumps(cams.show()) and cams.show()[0]["has_password"] and (cams.file.stat().st_mode & 0o777) == 0o600
    assert cams.direct(cams.get(i), "sub") == "rtsp://me:p%40ss%2F%231%24@192.0.2.7:554/stream2"; assert "192.0.2.7" not in cams.url(i)
    cams.put(CAM | {"password": "", "name": "Hall"}, i); assert cams.get(i)["password"] == CAM["password"] and cams.get(i)["name"] == "Hall"
    for k in ({"address": "192.0.2.8"}, {"user": "other"}):  # the kept password must not go to another place
        with pytest.raises(ValueError, match="password again"): cams.put(CAM | {"password": ""} | k, i)
    with pytest.raises(ValueError, match="this name"): cams.put(CAM | {"name": "HALL"})
    from app import cameras
    again = cameras.Cameras(tmp_path); assert again.items == cams.items; again.close(); cams.delete(i); assert not cams.show() and cams.url() == ""


@pytest.mark.parametrize("k,v", [("main", "exec:rm -rf /"), ("main", "ffmpeg:x"), ("main", "/a#exec:id"), ("main", "/a b"), ("main", "/${HOME}"), ("main", "http://192.0.2.7/x"), ("sub", "echo:id"), ("address", "exec:id"), ("address", "a@b"), ("address", "1.2.3.4/x"), ("address", "-i"), ("address", "")], ids=range(12))
def test_only_camera_addresses_are_taken(cams, k, v):
    with pytest.raises(ValueError): cams.put(CAM | {k: v})
    assert not cams.items and not SEEN


def test_stream_address_by_hand():
    from app.cameras import clean_path
    assert clean_path("/s1") == ":554/s1" and clean_path("rtsp://u:p@10.0.0.2:8554/a?x=1&y=2") == ":8554/a?x=1&y=2" and clean_path("rtsp://10.0.0.2/a") == ":554/a"


def test_usb_camera_must_be_there(cams):
    with pytest.raises(ValueError, match="not connected"): cams.put({**CAM, "type": "usb", "address": "/dev/video0; id"})


def test_camera_streams_and_wrong_password(monkeypatch):
    from app import cameras; asked = []
    def soap(url, body, u, p):
        asked.append(url)
        if p != "ok": raise ValueError("The camera does not accept this user name and password")
        if "GetDeviceInformation" in body: return "<a:Manufacturer>Acme</a:Manufacturer><a:Model>C1</a:Model>"
        if "GetCapabilities" in body: return "<a:XAddr>http://10.9.9.9:2020/onvif/media</a:XAddr>"
        if "GetProfiles" in body: return "".join(f'<t:Profiles token="{k}"><t:VideoEncoderConfiguration token="e"><t:Encoding>{'JPEG' if k == 'j' else 'H264'}</t:Encoding><t:Width>{w}</t:Width><t:Height>{h}</t:Height></t:VideoEncoderConfiguration></t:Profiles>' for k, w, h in (("s", 640, 360), ("m", 1280, 720), ("j", 320, 180)))
        return f"<t:Uri>rtsp://10.9.9.9:554/{'big' if '>m<' in body else 'small'}?a=1&amp;b=2</t:Uri>"
    monkeypatch.setattr(cameras, "soap", soap); monkeypatch.setattr(cameras, "is_open", lambda *a: a[1] == 2020)
    n, s = cameras.streams("192.0.2.7", "u", "ok"); assert n == "Acme C1" and [x["path"] for x in s] == [":554/big?a=1&b=2", ":554/small?a=1&b=2"] and all("//192.0.2.7:" in a for a in asked)
    with pytest.raises(ValueError, match="does not accept"): cameras.streams("192.0.2.7", "u", "no")


def test_video_with_sound_live_picture_and_no_change_in_a_meeting(request):
    import subprocess
    client.speech = Speech([]); c, d = request.getfixturevalue("client"); L = c.get("/api/cameras").json(); assert [x["type"] for x in L] == ["test"]; i = L[0]["id"]
    with c.websocket_connect(f"/live/{i}/sub") as w:
        w.send_json({"value": "avc1.640029"}); assert w.receive_json()["value"].startswith("video/mp4") and len(w.receive_bytes()) > 100
    mid = c.post("/api/start", json={"title": "T", "audio_only": False, "camera": i}).json()["id"]
    assert c.delete(f"/api/cameras/{i}").status_code == 409 and c.post("/api/cameras", json=CAM).status_code == 409; time.sleep(3.5); c.post("/api/stop"); f = d / "d/meetings" / str(mid) / "video1.mp4"
    kinds = lambda: subprocess.run(["ffprobe", "-loglevel", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(f)], capture_output=True, text=True).stdout.split()
    wait(lambda: kinds() == ["video", "audio"]); wait(lambda: not list(f.parent.glob("new_*"))); assert c.delete(f"/api/cameras/{i}").json() == [] and c.get("/api/camera").json() == {"found": False}


def test_main_stream_without_a_size_is_measured(cams, monkeypatch):
    from app import cameras
    monkeypatch.setattr(cameras, "streams", lambda *a: ("Acme", [{"path": ":554/sub", "w": 704, "h": 480, "codec": "H264"}, {"path": ":554/main", "w": 0, "h": 0, "codec": ""}]))
    r = cams.connect(CAM)["streams"]; assert [k["path"] for k in r] == [":554/main", ":554/sub"] and r[0]["w"] == 1280 and SEEN == ["rtsp://me:p%40ss%2F%231%24@192.0.2.7:554/main"]


def test_demo_of_a_meeting_with_video_shows_its_video(request):
    client.speech = Speech([]); c, d = request.getfixturevalue("client"); F = d / "d/meetings"
    a = c.post("/api/start", json={"title": "T", "audio_only": False}).json(); assert a["camera"] == 1; time.sleep(3); c.post("/api/stop"); a = a["id"]; src = F / str(a) / "video1.mp4"; wait(lambda: src.exists() and not list(src.parent.glob("new_*")) and c.get(f"/api/meetings/{a}").json()["status"] != "working")
    s = c.post("/api/start", json={"title": "Demo", "demo": a}).json(); assert s["camera"] == 0 and s["video"][0]["url"] == f"/media/{a}/video1.mp4"; b = s["id"]; assert c.get(s["video"][0]["url"]).status_code == 200; time.sleep(2); c.post("/api/stop")
    assert {x["kind"] for x in c.get(f"/api/meetings/{b}").json()["media"]} == {"audio", "video"}; wait(lambda: not list((F / str(b)).glob("new_*"))); size = src.stat().st_size
    b2 = c.post("/api/start", json={"title": "Demo", "demo": a}).json()["id"]; c.post("/api/seek", json={"at": .5}); c.post("/api/stop"); assert [x["kind"] for x in c.get(f"/api/meetings/{b2}").json()["media"]] == ["audio"] and not (F / str(b2) / "video1.mp4").exists()
    c.delete(f"/api/meetings/{b}"); c.delete(f"/api/deleted/{b}"); assert src.stat().st_size == size


def test_h265_video_is_made_playable(tmp_path):
    import subprocess
    from app import recorder
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=10", "-f", "lavfi", "-i", "sine=duration=2", "-map", "0:v", "-t", "2", "-c:v", "libx265", "-x265-params", "log-level=none", str(tmp_path / "video1.mp4"), "-map", "1:a", str(tmp_path / "audio.wav")], check=True)
    done = []; recorder.Finish().start(1, tmp_path, [("video1.mp4", 0)], lambda: done.append(1)); wait(lambda: done)
    assert subprocess.run(["ffprobe", "-loglevel", "error", "-show_entries", "stream=codec_name", "-of", "csv=p=0", str(tmp_path / "video1.mp4")], capture_output=True, text=True).stdout.split() == ["h264", "aac"]


def test_minutes_go_on_after_a_meeting_was_deleted(st, monkeypatch):
    from app import minutes
    a, b = (st.start(x, "daily", 1) for x in "ab"); told = []
    for m in (a, b): st.set(m, status="working")
    w = minutes.Writer.__new__(minutes.Writer); w.store, w.llm, w.is_live, w.send, w.wake = st, lambda: None, lambda: False, told.append, __import__("threading").Event()
    real = st.q; monkeypatch.setattr(st, "q", lambda sql, *k: (lambda r: (st.forget(a), r)[1] if "status='working' AND deleted=''" in sql and len(r) == 2 else r)(real(sql, *k)))
    __import__("threading").Thread(target=w.run, daemon=True).start(); w.wake.set(); wait(lambda: told); assert told[0]["id"] == b


def test_a_new_meeting_stops_the_minutes_at_once():
    from app import minutes
    n = []
    class L:
        def chat(self, *a, on=None, **k):
            for i in range(100):
                n.append(i)
                if on("x" * i) is False: raise engines.Stopped()
            return "{}"
    m = {"sentences": [{"id": 1, "unclear": 0, "lang": "en", "original": "Hello there", "en": "Hello there", "zh": "", "ja": ""}], "langs": ["en"], "template": "daily"}
    assert minutes.write(L(), m, lambda: len(n) >= 3) is None and len(n) == 3


def test_microphone_test_shows_only_the_level(request, monkeypatch):
    from app import main
    client.speech = Speech(["must not be read"]); c, d = request.getfixturevalue("client"); told = []; monkeypatch.setattr(main.box, "send", told.append)
    assert c.post("/api/mic/test", json={"on": True}).json() == {"on": True}; wait(lambda: any(x["type"] == "level" and x["v"] > 8 for x in told)); c.post("/api/mic/test", json={"on": False}); assert told[-1] == {"type": "mictest", "error": ""} and told[-2]["v"] == 0
    c.post("/api/mic/test", json={"on": True}); mid = c.post("/api/start", json={"title": "T"}).json()["id"]; assert main.box.test is None and c.post("/api/mic/test", json={"on": True}).status_code == 409; c.post("/api/stop")
    c.post("/api/mute", json={"on": True}); assert c.post("/api/mic/test", json={"on": True}).status_code == 409 and c.get("/api/meetings").json()[0]["id"] == mid


# ---- faces
@pytest.fixture
def face_box(monkeypatch):
    """A pretend face service: one face in the middle of every picture. Keeps the pictures it got."""
    import socketserver
    got = []
    class H(socketserver.StreamRequestHandler):
        def handle(self):
            while len(b := self.rfile.read(480 * 288 * 3)) == 480 * 288 * 3: got.append(b); self.wfile.write(b'{"faces":[[0.9,192.0,99.0,96.0,108.0]],"ms":6.0}\n')
    class S(socketserver.ThreadingTCPServer): allow_reuse_address = daemon_threads = True
    s = S(("127.0.0.1", 0), H); threading.Thread(target=s.serve_forever, daemon=True).start(); monkeypatch.setenv("MB_FACE", f"127.0.0.1:{s.server_address[1]}"); yield got; s.shutdown(); s.server_close()


def test_face_boxes_fit_the_picture():
    from app import faces
    assert faces.area(1280, 720) == faces.area(0, 0) == (0, 18, 480, 270) and faces.area(640, 480) == (60, 18, 360, 270) and faces.area(720, 1280)[2:] == (152, 270)
    assert faces.boxes([[.9, 0, 18, 240, 135]], (0, 18, 480, 270)) == [[0, 0, .5, .5]] and faces.boxes([[.9, -50, -20, 100, 60]], (0, 18, 480, 270)) == [[0, 0, round(50 / 480, 4), round(22 / 270, 4)]]
    assert faces.boxes([[.9, 0, 0, 50, 15]], (0, 18, 480, 270)) == []  # only in the border


def test_faces_of_a_film(request, face_box):
    import subprocess
    from starlette.websockets import WebSocketDisconnect
    from app import main
    client.speech = Speech([]); c, d = request.getfixturevalue("client"); mid = c.post("/api/start", json={"title": "F"}).json()["id"]; c.post("/api/stop"); f = main.box.folder(mid) / "video1.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=10:duration=6", "-pix_fmt", "yuv420p", str(f)], check=True); main.box.store.x("INSERT INTO media(meeting_id,kind,file,offset) VALUES(?,?,?,?)", mid, "video", "video1.mp4", 0)
    assert c.get("/api/faces").json() == {"on": True, "ready": True} and c.get("/api/state").json()["faces"]
    with c.websocket_connect(f"/faces/film/{mid}?file=video1.mp4&at=3") as w:
        a, b = w.receive_json(), w.receive_json(); assert a["t"] == 3 and b["t"] == 3.5 and a["faces"] == [[.4, .3, .2, .4]]
        assert face_box[0][:3] == bytes([128] * 3)  # the grey border
        c.post("/api/faces", json={"on": False})
        with pytest.raises(WebSocketDisconnect):
            for _ in range(9): w.receive_json()
    wait(lambda: main.box.faces.n == 0); assert main.box.faces.busy >= 12  # 6 ms for each picture
    def shut(u):
        with c.websocket_connect(u) as w, pytest.raises(WebSocketDisconnect): w.receive_json()
    shut(f"/faces/film/{mid}?file=video1.mp4"); c.post("/api/faces", json={"on": True}); assert main.box.models.saved("face") == "on"
    for u in ("/faces/film/999?file=video1.mp4", f"/faces/film/{mid}?file=../../meetbox.db", f"/faces/film/{mid}?file=audio.wav", f"/faces/film/{mid}?file=video1.mp4&at=-1", f"/faces/film/{mid}?file=video1.mp4&at=nan", "/faces/cam/0", "/faces/cam/77"): shut(u)
    with pytest.raises(WebSocketDisconnect):
        with c.websocket_connect(f"/faces/film/{mid}?file=video1.mp4", headers={"origin": "http://bad.example"}): pass
    c.delete(f"/api/meetings/{mid}"); shut(f"/faces/film/{mid}?file=video1.mp4")


def test_without_the_face_service(request):
    client.speech = Speech([]); c, d = request.getfixturevalue("client"); assert c.get("/api/faces").json() == {"on": True, "ready": False}


# ---- the light of the box
def test_box_lights(tmp_path, monkeypatch):
    from app.light import Lights
    import types
    kept = {}; b = types.SimpleNamespace(models=types.SimpleNamespace(saved=kept.get, save=kept.__setitem__)); f, w = tmp_path / "led", tmp_path / "wifi"; monkeypatch.setenv("MB_LIGHT", str(f)); monkeypatch.setenv("MB_LIGHT_WIFI", str(w)); new = lambda: Lights(b, again=())
    none = {"box": None, "wifi": None}; assert new().show() == none and not new().set("box", False) and not new().set("wifi", False) and not f.exists() and not kept  # a box without them
    monkeypatch.setenv("MB_LIGHT", "/dev/null"); monkeypatch.setenv("MB_LIGHT_WIFI", "/dev/null"); assert new().show() == none and not new().set("wifi", False) and not kept
    monkeypatch.setenv("MB_LIGHT", str(f)); monkeypatch.setenv("MB_LIGHT_WIFI", str(w)); f.write_text("1\n"); w.mkdir(); W = lambda t: [(w / x).write_text(v + "\n") for x, v in zip(("link", "tx", "rx"), t)]; W("110")
    l = new(); assert l.show() == {"box": True, "wifi": True} and l.set("wifi", False) and l.show() == {"box": True, "wifi": False} and kept == {"light_wifi": "off"}
    W("110"); assert new().on("wifi") is False and l.on("box")  # the box was restarted: the choice is set again
    W("110"); late = Lights(b, again=(.05, .1)); W("110"); time.sleep(.6); assert late.on("wifi") is False  # the box's own start-up came later
    assert l.set("box", False) and l.set("wifi", True) and [(w / x).read_text().strip() for x in ("link", "tx", "rx")] == ["1", "1", "0"] and new().show() == {"box": False, "wifi": True}


# ---- the Device page that all apps of the box share
class FakeDeck:
    """Answers like the Deck. A light is switched through the app itself, while the call of the app still waits."""
    def __init__(self, sign=True):
        import http.server
        me = self; self.asked = []; self.app = None; self.code = 200
        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do(self):
                b = self.rfile.read(int(self.headers.get("content-length") or 0)); me.asked.append((self.command, self.path, dict((k.lower(), v) for k, v in self.headers.items()), b)); a = {"from": "deck"}
                if self.path.endswith("/settings"): a = {"name": "box", "ports": [{"name": "LAN 2", "up": True, "ip": "192.168.7.7", "text": "1 Gbit/s"}, {"name": "LAN 1", "up": False, "ip": "", "text": ""}, {"name": "Wi-Fi", "up": True, "ip": "192.168.7.8", "text": "Home, signal 5 %, signal 72 %"}]}
                if self.path.endswith("/light"): a = me.app.post("/api/light", json=json.loads(b)).json()
                t = json.dumps(a).encode(); self.send_response(me.code); self.send_header("content-type", "application/json"); self.send_header("content-length", str(len(t)))
                if sign: self.send_header("x-deck", "1")
                self.end_headers(); self.wfile.write(t)
            do_GET = do_POST = do
        self.s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=self.s.serve_forever, daemon=True).start(); self.url = f"http://127.0.0.1:{self.s.server_port}"


@pytest.fixture
def leds(tmp_path, monkeypatch):
    f, w = tmp_path / "led", tmp_path / "wifi"; f.write_text("1\n"); w.mkdir(); [(w / x).write_text(v) for x, v in (("link", "1"), ("tx", "1"), ("rx", "0"))]
    monkeypatch.setenv("MB_LIGHT", str(f)); monkeypatch.setenv("MB_LIGHT_WIFI", str(w)); return f


def test_device_from_the_deck(request, monkeypatch, leds):
    d = FakeDeck(); monkeypatch.setenv("MB_DECK", d.url); monkeypatch.setenv("MB_HOST", "100.100.1.2"); client.speech = Speech([]); c, _ = request.getfixturevalue("client"); d.app = c
    r = c.get("/shared/device/usage?hours=24&ma=1"); assert r.json() == {"from": "deck"} and r.headers["cache-control"] == "no-store" and d.asked[-1][:2] == ("GET", "/shared/device/usage?hours=24&ma=1")
    for w in ("state", "summary", "alerts", "disks"): assert c.get("/shared/device/" + w).status_code == 200 and d.asked[-1][1] == "/shared/device/" + w
    n = len(d.asked)  # only the fixed list goes on
    for p in ("light", "apps", "../api/apps", "%2e%2e/%2e%2e/api/apps", "state/x", ""): assert c.get("/shared/device/" + p).status_code in (404, 405, 422)
    for b in ({"which": "fan", "on": True}, {"on": True}, {"which": "box"}): assert c.post("/shared/device/light", json=b).status_code == 422
    assert c.post("/shared/device/light", content='{"which":"box","on":false}', headers={"content-type": "text/plain"}).status_code == 422 and len([a for a in d.asked[n:] if a[1] != "/shared/device/state"]) == 0
    r = c.post("/shared/device/light", json={"which": "box", "on": False}, headers={"origin": "http://x", "host": "evil"}); h = d.asked[-1][2]
    assert r.json() == {"box": False, "wifi": True} and leds.read_text().strip() == "0" and h["x-deck"] == "1" and "origin" not in h and h["host"] in d.url
    d.code = 409; assert c.post("/shared/device/light", json={"which": "box", "on": True}).status_code == 409


def test_device_hides_the_network_from_strangers(request, monkeypatch):
    from app import device
    d = FakeDeck(); monkeypatch.setenv("MB_DECK", d.url); client.speech = Speech([]); c, _ = request.getfixturevalue("client"); S = lambda: c.get("/shared/device/settings")
    for host in ("", "0.0.0.0", "192.168.7.7", "box.local"):
        monkeypatch.setenv("MB_HOST", host); t = S().text; assert "192.168" not in t and "Home" not in t and "signal 5" not in t, host
        assert S().json()["ports"] == [{"name": "LAN 2", "up": True, "ip": "Connected", "text": "1 Gbit/s"}, {"name": "LAN 1", "up": False, "ip": "", "text": ""}, {"name": "Wi-Fi", "up": True, "ip": "Connected", "text": "signal 72 %"}]
    for host in ("127.0.0.1", "100.64.0.1", "localhost"): monkeypatch.setenv("MB_HOST", host); assert "192.168.7.8" in S().text and "Home" in S().text, host
    assert device.hide({"name": "x", "ports": None}) == {"name": "x", "ports": None}
    from fastapi.testclient import TestClient
    from app import main
    monkeypatch.setenv("MB_HOST", ""); assert "192.168.7.8" in TestClient(main.app, client=("127.0.0.1", 5)).get("/shared/device/settings").text  # the screen of the box itself


def test_device_without_the_deck(request, monkeypatch, leds, tmp_path):
    from app import device
    wrong = FakeDeck(sign=False)  # something else has the port
    for url in ("http://127.0.0.1:9", wrong.url):
        s = device.Shared(tmp_path / "x", None, url, every=99); assert s.get("state")[0] == 503 and s.own is None and b"customElements" in s.page()[1]; s.close()
    d = FakeDeck(); s = device.Shared(tmp_path / "y", None, d.url, every=.05, misses=3); time.sleep(.5); assert s.own is None and not (tmp_path / "y").exists()  # the Deck is there: nothing is measured twice
    d.s.shutdown(); d.s.server_close(); wait(lambda: s.own); s.close()  # it stays away
    monkeypatch.setenv("MB_DECK", ""); monkeypatch.setenv("MB_HOST", ""); client.speech = Speech([]); c, dd = request.getfixturevalue("client")
    for w in ("state", "summary", "usage?hours=1", "alerts", "disks", "settings"): assert c.get("/shared/device/" + w).status_code == 200, w
    assert c.get("/shared/device/state").json()["running"] == ["MeetBox"] and (dd / "d/device/usage.db").is_file() and c.get("/shared/device/usage?hours=5").status_code == 400
    assert all(p["ip"] in ("", "Connected") for p in c.get("/shared/device/settings").json()["ports"] or [])
    assert c.post("/shared/device/light", json={"which": "wifi", "on": False}).json() == {"box": True, "wifi": False} and c.get("/shared/device-page.js").headers["content-type"].startswith("text/javascript")
