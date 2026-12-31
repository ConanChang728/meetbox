# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
"""Choose, switch, compare, add and delete AI models. The list is models.json plus the files in models/added; a model counts as installed when its files or server are there."""
import hashlib, json, os, pathlib, re, shutil, subprocess, threading, time, urllib.parse
import httpx, numpy as np
from . import checks, engines
RATE, LONGEST = engines.RATE, 28  # seconds; Whisper reads at most 30


def words(t):
    """Chinese by character, other languages by word."""
    return re.findall(r"[\u3400-\u9fff\u3040-\u30ff\u0e00-\u0e7f]|[^\W_\u3400-\u9fff\u3040-\u30ff\u0e00-\u0e7f]+(?:['.\-][^\W_\u3400-\u9fff\u3040-\u30ff\u0e00-\u0e7f]+)*", checks.digits(t).lower())


def errors(said, heard):
    """Percent of words wrong, missing or added."""
    from .store import hans
    a, b = words(hans(said)), words(hans(heard)); row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        old, row[0] = row[0], i
        for j, y in enumerate(b, 1): old, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, old + (x != y))
    return round(100 * row[-1] / max(1, len(a)))


# The short test of a translation model: the same for each, so the times can be compared
TRY = (("Do not start pump P-304 until the seal is replaced.", "ja"), ("We need 45 workers, but only 38 are here today.", "zh"), ("午後2時から4時まで、エリア2に入らないでください。", "en"), ("更换密封之前，不要启动P-304号泵。", "ja"),
       ("The crane can lift 25 tons and the load is 18 tons, so we start at 9 in the morning.", "ja"), ("コンクリートの打設は金曜日に延期します。", "zh"), ("阀门V-117泄漏，压力降到6.5巴。", "en"), ("Close valve V-117 before you open valve V-118.", "zh"))
BIGGEST, SPARE = 6.5e9, 10e9  # bytes: a larger translation model does not fit into the memory beside the rest; room that stays free on the disk
HF = re.compile(r"https://huggingface\.co/([\w.\-]+/[\w.\-]+)/(?:resolve|blob)/([\w.\-]+)/((?:[\w.\-]+/)*[\w.\-]+\.gguf)(?:\?download=true)?")


class Models:
    def __init__(self, store, folder, listfile, speech=None, tr=None):
        self.added = pathlib.Path(os.environ.get("MB_ADDED") or pathlib.Path(folder) / "added"); self.task = None  # task: the download that is running, or how the last one ended
        self.store, self.dir = store, pathlib.Path(folder); self.list = json.loads(pathlib.Path(listfile).read_text()); self.lock = threading.Lock()
        self.store.db.execute("CREATE TABLE IF NOT EXISTS setting(k TEXT PRIMARY KEY, v TEXT)"); self.sample = None
        self.now = {"speech": None, "translate": None}; self.speech, self.tr = speech, tr or engines.NoTranslator()
        if speech is None:
            s = self.get("speech", self.saved("speech")); s = s if s and self.ready(s) else next((x for x in self.list["speech"] if self.ready(x)), None)
            if not s: raise RuntimeError("No speech model found in " + str(folder))
            self.speech = self.load(s); self.now["speech"] = s["id"]
        self.fixed_tr, self.fixed_sp = tr is not None, speech is not None; self.find_translator()

    def find_speech(self):
        """The graphics chip server may start later than the app. Before every meeting: use the owner's choice, else the first of the list."""
        if self.fixed_sp: return
        a = self.get("speech", self.saved("speech")); s = next((x for x in ([a] if a else []) + self.list["speech"] if self.ready(x)), None)
        if s and s["id"] != self.now["speech"]: self.speech = self.load(s); self.now["speech"] = s["id"]

    def find_translator(self):
        """The translation server often starts later than the app, so look again before every meeting."""
        if self.fixed_tr or self.now["translate"]: return
        t = self.get("translate", self.saved("translate")); t = t if t and self.ready(t) else next((x for x in self.list["translate"] if self.ready(x)), None)
        if t:
            self.tr = self.load(t); self.now["translate"] = t["id"]
            if self.path(t): threading.Thread(target=self.wake, args=(t,), daemon=True).start()

    def save(self, k, v): self.store.x("INSERT INTO setting VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", k, v)
    def saved(self, k): r = self.store.q("SELECT v FROM setting WHERE k=?", k); return r[0]["v"] if r else None
    def get(self, kind, i): return next((m for m in self.all(kind) if m["id"] == i), None)

    def all(self, kind):
        """The list and, for translation, the files added on the page. The model server names those after the file."""
        new = sorted(self.added.glob("*.gguf")) if kind == "translate" and "server" in self.list else []
        return self.list[kind] + [{"id": f.stem, "name": f.stem, "url": self.list["server"], "model": f.stem, "path": str(f), "note": "Added by you"} for f in new]

    def path(self, m): return pathlib.Path(m["path"]) if "path" in m else self.dir / m["file"] if "file" in m else None
    def installed(self, m): p = self.path(m); return p.is_file() if p else self.ready(m)

    def size(self, m):
        p = self.path(m); f = [p] if p else [self.dir / x for x in m.get("files", ())] or [x for x in (self.dir / m["dir"]).rglob("*") if x.is_file()] if "dir" in m or p or "files" in m else []
        return round(sum(x.stat().st_size for x in f if x.is_file()) / 1e9, 1) or None

    # ---- the model server of the translation holds one model at a time
    def states(self, url): return {m["id"]: m.get("status") or {"value": "loaded"} for m in httpx.get(url + "/models?reload=1", timeout=10).json()["data"]}

    def start(self, m, wait=90):
        """Take the other model out of the memory, then load this one."""
        u, i = m["url"], m["model"]; s = self.states(u); order = lambda w, k: httpx.post(f"{u}/models/{w}", json={"model": k}, timeout=30)
        if i not in s: raise ValueError("The model server does not find this file")
        if s[i]["value"] == "loaded": return
        for k in s:
            if k != i and s[k]["value"] != "unloaded": order("unload", k)
        t = time.time()
        while any(v["value"] != "unloaded" for k, v in self.states(u).items() if k != i) and time.time() - t < 20: time.sleep(.3)
        order("load", i); t = time.time(); seen = False
        while time.time() - t < wait:
            v = self.states(u)[i]
            if v["value"] == "loaded": return
            seen = seen or v["value"] == "loading"
            if v["value"] == "unloaded" and v.get("failed") and (seen or time.time() - t > 3): break
            time.sleep(.4)
        raise ValueError("The model server cannot load this file")

    def wake(self, m):
        try: self.start(m)
        except Exception as e: print("model:", m["id"], type(e).__name__, str(e)[:120], flush=True)  # the health check and the captions report it

    def measure(self, m, e):
        """Typical seconds for one sentence, and how many of them kept their numbers, codes and "not"."""
        d, good = [], 0; e.translate("Good morning.", "ja")
        for x, to in TRY:
            t = time.time(); r = e.translate(x, to); d.append(time.time() - t)
            if not r.strip(): raise ValueError("This model gives no translation")
            good += not checks.compare(x, r, engines.main(x, ("en", "ja", "zh")), to) and not engines.foreign(r, to)
        self.save("speed:" + m["id"], json.dumps({"s": round(sorted(d)[len(d) // 2], 1), "good": good, "of": len(TRY), "at": time.strftime("%Y-%m-%d")}))

    # ---- add and delete
    def new_name(self, name, size=0):
        name = pathlib.PurePath(name).name
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._\-]{0,90}\.gguf", name): raise ValueError("Choose a model file that ends with .gguf and has only letters, numbers, dots and dashes in its name")
        if "mmproj" in name.lower() or re.search(r"-\d{5}-of-\d{5}", name): raise ValueError("This is only a part of a model. Choose a model that is one file")
        if self.get("translate", name[:-5]): raise ValueError("A model with this name is there already")
        if size > BIGGEST: raise ValueError(f"This model has {size / 1e9:.1f} GB. The memory of the box has room for {BIGGEST / 1e9:.1f} GB")
        self.added.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(self.added).free < size + SPARE: raise ValueError("Not enough room on the disk")
        return name

    def take(self, part, name):
        """The file is complete: is it a model at all? Only then it gets its real name."""
        with open(part, "rb") as f: good = f.read(4) == b"GGUF"
        if not good: part.unlink(); raise ValueError("This file is no GGUF model")
        part.rename(self.added / name)

    def hop(self, method, u):
        """Follow the way of a download, only inside Hugging Face."""
        for _ in range(5):
            p = urllib.parse.urlsplit(u); h = p.hostname or ""
            if p.scheme != "https" or not (h == "huggingface.co" or h.endswith((".hf.co", ".huggingface.co"))): break
            r = httpx.Client(timeout=30); s = r.send(r.build_request(method, u), stream=True)
            if s.status_code not in (301, 302, 303, 307, 308): return r, s
            s.close(); r.close(); u = urllib.parse.urljoin(u, s.headers["location"])
        raise ValueError("The link leads to another place than Hugging Face")

    def download(self, url):
        m = HF.fullmatch(url.strip())
        if not m: raise ValueError("Paste the link of a .gguf file on huggingface.co")
        if self.task and self.task["running"]: raise ValueError("Another model is being loaded")
        u = f"https://huggingface.co/{m[1]}/resolve/{m[2]}/{m[3]}"
        try: h = httpx.head(u, timeout=20)
        except httpx.HTTPError: raise ValueError("No internet, or Hugging Face does not answer. You can add a file from this computer instead")
        if h.status_code in (401, 403): raise ValueError("This model needs an account at Hugging Face. Load it on your computer and add the file")
        if h.status_code >= 400: raise ValueError("This file does not exist at Hugging Face")
        size = int(h.headers.get("x-linked-size") or h.headers.get("content-length") or 0); sha = h.headers.get("x-linked-etag", "").strip('"'); name = self.new_name(m[3], size)
        self.task = {"name": name, "got": 0, "total": size, "running": True, "error": ""}; threading.Thread(target=self.fetch, args=(self.task, u, name, sha), daemon=True).start()

    def fetch(self, k, u, name, sha):
        part = self.added / (name + ".part"); c = s = None
        try:
            c, s = self.hop("GET", u); s.raise_for_status(); d = hashlib.sha256()
            with open(part, "wb") as f:
                for b in s.iter_bytes(1 << 20):
                    if not k["running"]: raise ValueError("Stopped")
                    f.write(b); d.update(b); k["got"] += len(b)
                    if k["got"] > BIGGEST: raise ValueError("The file is too large")
            if len(sha) == 64 and d.hexdigest() != sha: raise ValueError("The file arrived damaged. Try again")
            self.take(part, name)
        except Exception as e: k["error"] = str(e) if isinstance(e, ValueError) else "The connection broke. Try again"
        finally:
            for x in (s, c):
                if x: x.close()
            part.unlink(missing_ok=True); k["running"] = False

    def stop_download(self):
        if self.task: self.task["running"] = False

    def delete(self, kind, i):
        m = self.get(kind, i)
        if not m or not self.installed(m): raise ValueError("This model is not on the box")
        if m.get("standard") or not (self.path(m) or "dir" in m): raise ValueError("MeetBox needs this model, it cannot be deleted")
        if i == self.now[kind]: raise ValueError("This model is in use. Use another one first")
        if p := self.path(m): p.unlink()
        else: shutil.rmtree(self.dir / m["dir"])
        self.store.x("DELETE FROM setting WHERE k=?", "speed:" + i)

    def ready(self, m):
        if "dir" in m: return any((self.dir / m["dir"]).glob("*decoder*.onnx"))
        if (p := self.path(m)) and not p.is_file(): return False
        try: return httpx.get(m["url"] + "/v1/models", timeout=1).status_code == 200
        except httpx.HTTPError: return False

    def load(self, m):
        if m.get("engine") == "http": e = engines.HttpSpeech(m["url"], m["model"]); e.name = m["name"]; return e
        e = engines.SherpaSpeech(m["engine"], str(self.dir / m["dir"]), threads=int(os.environ.get("MB_THREADS", 2))) if "dir" in m else engines.LlmTranslator(engines.Llm(m["url"], m["model"])); e.name = m["name"]; return e

    def show(self): self.find_speech(); self.find_translator(); return {k: [self.line(k, m) for m in self.all(k)] for k in ("speech", "translate")} | {"now": self.now, "sample": self.sample is not None, "task": self.task}

    def line(self, k, m):
        v = self.saved("speed:" + m["id"]) if k == "translate" else None
        return {"id": m["id"], "name": m["name"], "installed": self.installed(m), "size": self.size(m), "note": m.get("note", ""), "test": m.get("test", {}), "speed": json.loads(v) if v else None, "fixed": bool(m.get("standard")) or not (self.path(m) or "dir" in m)}

    def memory(self):
        """GB of the two normal model servers together, measured on the box (bench/BOX.md). None when others are in use."""
        return 6.2 if (self.now["speech"], self.now["translate"]) == ("qwen-0.6b-gpu", "gemma-4-e4b") else None

    def switch(self, kind, i):
        m = self.get(kind, i)
        if not m or not self.ready(m): raise ValueError("This model is not installed on the box")
        with self.lock:
            e = self.load(m)  # fails before anything changes
            if self.path(m) and i != self.now[kind]:
                old = self.get(kind, self.now[kind])
                try: self.start(m); self.measure(m, e)
                except Exception as x:
                    if old and self.path(old): self.wake(old)
                    raise ValueError(f"{m['name']} could not be started: {x if isinstance(x, ValueError) else 'it does not answer'}." + (f" {old['name']} is on again." if old else ""))
            if kind == "speech": self.speech = e
            else: self.tr = e
            self.now[kind] = i; self.save(kind, i)

    # ---- comparison: one sample, every model
    def set_sample(self, x):
        x = np.asarray(x, dtype=np.float32)[:RATE * LONGEST]
        if len(x) < RATE // 2 or np.abs(x).max() < .003: raise ValueError("No sound in the sample. Check the microphone.")
        self.sample = x; return round(len(x) / RATE, 1)

    def from_file(self, data):
        p = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-protocol_whitelist", "pipe", "-i", "pipe:0", "-t", str(LONGEST), "-vn", "-ac", "1", "-ar", str(RATE), "-f", "s16le", "pipe:1"], input=data, capture_output=True, timeout=60)
        if p.returncode or not p.stdout: raise ValueError("This file has no readable sound. Use WAV or MP3.")
        return self.set_sample(np.frombuffer(p.stdout, "<i2") / 32768)

    def from_mic(self, source, seconds):
        stop, out, n = threading.Event(), [], 0
        g = source(stop)
        try:
            for b in g:
                out.append(b); n += len(b)
                if n >= RATE * seconds: break
        finally: stop.set(); g.close()
        return self.set_sample(np.concatenate(out) / 32768)

    def try_one(self, i, said="", terms=(), langs=("en", "ja")):
        if self.sample is None: raise ValueError("Record or choose a sample first")
        m = self.get("speech", i)
        if not m or not self.ready(m): raise ValueError("This model is not installed on the box")
        with self.lock:
            e = self.speech if self.now["speech"] == i else self.load(m); t = time.time(); text = checks.tidy_codes(e.text(self.sample, terms)); s = time.time() - t
        r = {"id": i, "text": text, "seconds": round(s, 1), "sound": round(len(self.sample) / RATE, 1), "errors": errors(said, text) if said.strip() else None, "other": ""}
        lang = engines.main(text, langs)
        to = next((k for k in langs if k != lang), "")
        try: r["other"] = self.tr.translate(text, to, terms) if text and to else ""
        except Exception: pass
        return r
