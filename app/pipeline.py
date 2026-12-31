# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
"""Live meeting: sound -> file, sentences -> text -> other language -> screen. Sound is always saved first."""
import collections, difflib, itertools, os, queue, re, struct, subprocess, threading, time
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from . import checks, engines
from .store import split
RATE, BLOCK = 16000, 1600
PAUSE = .6  # seconds of silence that end a sentence. .4 cuts Japanese at commas, and the verb comes last

SOFT, HARD = 6, 10  # seconds of speech without a pause: from SOFT cut at a quiet moment, at HARD cut anyway
SILENT = 5  # seconds of perfect silence before a warning: a real microphone always has some noise
RETRY = 2  # seconds between two tries to open the microphone
NEW = .8  # seconds of new speech before the words of an unfinished sentence are read again
HOLD = 1.5  # seconds without speech after which the held end of a sentence is shown as it is
KEEP = 5  # sentences translated again after a language switch


WHOLE = os.environ.get("MB_WHOLE", "0") == "1"  # finish a sentence that was cut in the middle of speech; 0 = show every piece at once (2 s faster)
MEND = os.environ.get("MB_MEND", "1") == "1"  # with WHOLE = 0: when the rest of a cut sentence has arrived, both pieces are corrected on the screen, in the idle time between two pieces
ROOM = 3  # seconds of new speech after which no correction is started: the next piece comes soon and must not wait
LONG = 16  # seconds: a sentence without any stop is not put together beyond this


def both(t): return split(dict(t), "zh") if "zh" in t else t  # the page shows Chinese in either script


def differ(t):
    """First warning between any two languages of a sentence, {language: text}."""
    return next(filter(None, (checks.compare(t[a], t[b], a, b) for a, b in itertools.combinations(t, 2))), "")


STOP = re.compile(r"[。！？!?]+[」』)]*|\.(?=\s)")


def split_end(t):
    """(finished sentences, unfinished rest) of a text whose sound was cut while somebody spoke. The last stop is not sure, the model always writes one."""
    e = [m.end() for m in STOP.finditer(t.rstrip(" .。！？!?…"))]; i = e[-1] if e else 0
    return t[:i].strip(), t[i:].strip()


def rest_from(full, tail):
    """full is the text of the last two pieces read together. Give it back from where tail begins, None if tail is not in it."""
    norm = lambda s: s.lower(); m = difflib.SequenceMatcher(None, norm(full), norm(tail), autojunk=False); b = m.find_longest_match(0, len(full), 0, len(tail))
    if b.size < min(8, .4 * len(tail)) or b.b - b.a > 5: return None  # not found, or its beginning is not in the sound
    i = max(0, b.a - b.b); near = [0] + [x.end() for x in STOP.finditer(full)]; j = min(near, key=lambda x: abs(x - i))
    if abs(j - i) <= 10: i = j
    else:  # else the beginning of a word
        while i and full[i - 1].isascii() and full[i - 1].isalnum(): i -= 1
    return full[i:].strip()


def agrees(whole, parts):
    """The text read in one go has everything that was heard piece by piece. When the language changes, the model may drop or invent words."""
    n = lambda s: re.sub(r"[\W_]+", "", s).lower(); a, b = n(whole), n(parts)
    m = difflib.SequenceMatcher(None, a, b, autojunk=False); same = sum(x.size for x in m.get_matching_blocks())
    return same >= .75 * len(b) and same >= .75 * len(a)


def first_sentences(old, head, done):
    """The translation of head, taken from the translation of the whole piece when both have the same number of sentences. Else ""."""
    cut = lambda t: [m.end() for m in STOP.finditer(t.strip() + " ")]; n = len(cut(head)); d = cut(done)
    return done.strip()[:d[n - 1]].strip() if 0 < n < len(d) and len(d) == len(cut(old)) else ""


def ended(whole, tail):
    """The piece had really ended where it was cut: there is a stop at that place in the text read in one go."""
    return any(abs(len(whole[:m.start()].strip()) - len(tail.rstrip(" .。！？!?…"))) <= 2 for m in STOP.finditer(whole)) and len(whole) > len(tail) + 2


def join(a, b):
    a = a.rstrip(" .。"); return a + (" " if a[-1:].isascii() and b[:1].isascii() else "") + b


class Cutter:
    """Cuts sound into sentences at pauses. Silero's own length limit does not work when nobody pauses, so there is one here."""
    def __init__(self, model):
        import sherpa_onnx as so
        c = so.VadModelConfig(); c.silero_vad.model = model; c.silero_vad.threshold = .5; c.silero_vad.min_silence_duration = PAUSE; c.silero_vad.min_speech_duration = .25; c.silero_vad.max_speech_duration = 12; c.sample_rate = RATE
        self.vad = so.VoiceActivityDetector(c, buffer_size_in_seconds=60); self.loud = []; self.waited = 0; self.buf = []; self.n = 0; self.cut = False  # cut: the last piece ended in the middle of speech. buf: sound of the unfinished sentence, n: sentences cut so far

    def add(self, x):
        """Take one block, return the finished sentences as (start in seconds, sound)."""
        self.cut = False; self.vad.accept_waveform(x); out = self.take(); self.waited = PAUSE  # silence that passed before the sentence came out
        self.buf.append(x)
        if out or not self.vad.is_speech_detected():
            if self.loud: self.n += 1
            self.loud = []; self.buf = self.buf[-4:]; return out  # the first sound of a word comes before the detection
        self.loud.append(float(np.sqrt((x * x).mean()))); n = len(self.loud) * BLOCK / RATE
        if n >= HARD or n >= SOFT and self.loud[-1] < .4 * float(np.median(self.loud)): self.cut = True; return self.end()
        return out

    def end(self): self.vad.flush(); self.loud = []; self.buf = []; self.n += 1; self.waited = 0; return self.take()

    def open(self):
        """(number of the sentence, sound so far) while somebody speaks, else None. Not in a pause: then the sentence is probably ending."""
        n, l, b = self.n, self.loud[:], self.buf[:]
        if len(l) < 5 or np.mean(l[-2:]) < .25 * np.median(l): return None
        return n, np.concatenate(b)

    def take(self):
        out = []
        while not self.vad.empty():
            s = self.vad.front; x = np.array(s.samples, dtype=np.float32); a = s.start / RATE; self.vad.pop()
            if len(x) >= .25 * RATE: out.append((a, x))  # a shorter rest is no word
        return out


class WavFile:
    """WAV whose header is kept current, so the file is good after a power cut."""
    def __init__(self, path): self.f = open(path, "wb"); self.n = 0; self.last = 0; self._head()
    def _head(self):
        self.f.seek(0); self.f.write(b"RIFF" + struct.pack("<I", 36 + self.n) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, RATE, RATE * 2, 2, 16) + b"data" + struct.pack("<I", self.n)); self.f.seek(0, 2)
    def write(self, b):
        self.f.write(b); self.n += len(b)
        if self.n - self.last >= RATE * 2 * 5: self.sync()
    def sync(self): self._head(); self.f.flush(); os.fsync(self.f.fileno()); self.last = self.n
    def close(self): self.sync(); self.f.close()


def microphone(device, stop, channels=1):
    """channels=2: for sound cards that record only in stereo (the 3.5 mm jack). Both sides are averaged."""
    p = subprocess.Popen(["arecord", "-q", "-D", device, "-f", "S16_LE", "-r", str(RATE), "-c", str(channels), "-t", "raw"], stdout=subprocess.PIPE)
    try:
        while not stop.is_set():
            b = p.stdout.read(BLOCK * 2 * channels)
            if len(b) < BLOCK * 2 * channels: raise RuntimeError("Microphone stopped")
            x = np.frombuffer(b, "<i2"); yield x if channels == 1 else x.reshape(-1, channels).mean(1).astype("<i2")
    finally: p.terminate(); p.wait()


class Tape:
    """Where a recording is played from. to: jump to this second, None = just go on. again: it has started over; only the first time is kept."""
    to = None; again = False


def sound_file(path, stop, speed=1.0, again=0, tape=None):
    """Play a sound file as if it were the microphone, for the demo and for tests. again: seconds of silence, then it starts over."""
    import wave
    with wave.open(path) as w: x = np.frombuffer(w.readframes(w.getnframes()), "<i2")
    if again: x = np.concatenate([x, np.zeros(int(again * RATE), "<i2")])
    x = x[:len(x) // BLOCK * BLOCK]; t = time.time(); n = 0
    while n == 0 or again:
        i = 0
        if n and tape: tape.again = True
        while i < len(x):
            if stop.is_set(): return
            if tape and tape.to is not None: i, tape.to = min(int(tape.to * RATE) // BLOCK * BLOCK, len(x) - BLOCK), None
            yield x[i:i + BLOCK]
            i += BLOCK; n += BLOCK; d = t + n / RATE / speed - time.time()
            if d > 0: time.sleep(d)
    while not stop.is_set(): yield np.zeros(BLOCK, "<i2"); time.sleep(BLOCK / RATE / speed)


class Live:
    def __init__(self, store, mid, folder, source, vad_model, speech, translator, terms, send, langs=("en", "ja"), record=True, muted=False, tape=None):
        self.record = record; self.tape, self.seconds, self.kept = tape, 0, None  # seconds of sound so far, kept: where a played recording started over
        self.store, self.mid, self.folder, self.source = store, mid, folder, source
        self.langs = tuple(langs); self.speech, self.tr, self.terms, self.send = speech, translator, terms, send
        self.cutter = Cutter(vad_model)
        self.known = checks.codes(" , ".join(t["en"] for t in terms))
        self.muted = muted; self.stop_ev = threading.Event(); self.q = queue.Queue(); self.delays = []; self.told = set()
        self.a = threading.Thread(target=self._audio, daemon=True); self.w = threading.Thread(target=self._work, daemon=True)
        self.busy = self.hearing = False; self.guess = {}; self.held = None; self.last = (-1, 0, ""); self.shown = 0; self.early = {}  # held: (sound, start, unfinished text, time), early: its first translations
        self.gen = self.job = 0; self.jumped = False  # gen: counts the jumps in a played recording, job: the one the piece in work belongs to
        self.prev = None; self.todo = collections.deque(maxlen=4)  # last piece, and pairs of pieces that may be one sentence
        self.pool = ThreadPoolExecutor(2)  # two translations at the same time
        self.g = threading.Thread(target=self._guess, daemon=True) if getattr(speech, "quick", False) else None
        self.a.start(); self.w.start()
        if self.g: self.g.start()

    def _tell(self, key, text):
        if not self.record: text = text.replace(" Sound is still recorded.", "").replace(" and saved", "")
        if key not in self.told: self.told.add(key); self.send({"type": "error", "text": text})

    def _audio(self):
        wav = WavFile(self.folder / "audio.wav") if self.record else None; k = zero = 0; t0 = time.time()

        def add(b):
            nonlocal k
            if self.jumped: self.jumped = False; self.cutter.end(); self._now(None)  # half a sentence from the old place
            if self.tape and self.tape.again and self.kept is None: self.kept = self.seconds
            if wav and self.kept is None: wav.write(b.tobytes())
            self.seconds += len(b) / RATE
            x = b.astype(np.float32) / 32768; k += 1; n = getattr(self.cutter, "n", 0); p = self.cutter.add(x); self._put(p, n)
            if not p and getattr(self.cutter, "n", 0) != n: self._now(None)  # it was no sentence
            return x
        try:
            while not self.stop_ev.is_set():
                try:
                    for b in self.source(self.stop_ev):
                        if b.any(): self.told.discard("silent")
                        if "mic" in self.told and b.any(): self.told.discard("mic"); self.send({"type": "error", "text": "The microphone works again."})
                        zero = 0 if self.muted or b.any() else zero + 1
                        if zero * BLOCK / RATE >= SILENT: self._tell("silent", "The microphone sends only silence. Is it the right one, and is it switched on?")
                        x = add(np.zeros_like(b) if self.muted else b)  # silence keeps the time line right
                        if k % 3 == 0: self.send({"type": "level", "v": round(min(100, 400 * float(np.sqrt((x * x).mean()))))})
                    break
                except (RuntimeError, OSError) as e:  # busy or unplugged: keep trying, the meeting goes on
                    self._tell("mic", f"No sound: {e}. Check the cable, and close other programs that use the microphone. The box keeps trying.")
                    self.stop_ev.wait(RETRY)
                    while (k + 1) * BLOCK / RATE < time.time() - t0 and not self.stop_ev.is_set(): add(np.zeros(BLOCK, "<i2"))
        except Exception as e: self._tell("audio", f"Sound problem: {e}. Stop and start the meeting again.")
        finally:
            if wav: wav.close()
            self._put(self.cutter.end()); self.q.put(None)

    def _put(self, parts, n=-1):
        cut = getattr(self.cutter, "cut", False)
        for a, x in parts: self.q.put((a, a + len(x) / RATE, x, time.time() - self.cutter.waited, cut, n, self.gen))

    def _work(self):
        while True:
            try: j = self.q.get(timeout=.3)
            except queue.Empty:
                if self.held and time.time() - self.held[3] > HOLD and not getattr(self.cutter, "loud", None): self._let_go()
                self._mend(); continue
            if j is None:
                self._let_go()
                for _ in range(3 if self.record else 0): self._mend()
                return
            if isinstance(j, int): self._fill(j); continue
            a, b, x, t, cut, n, self.job = j
            if self.job != self.gen: continue
            sid = None; self.busy = self.hearing = True
            try: sid = self._one(a, b, x, cut, n)
            except Exception as e: self._tell("work", f"A sentence was not saved as text: {e}. Sound is still recorded.")
            finally: self.busy = self.hearing = False
            if self.job != self.gen: continue
            d = (self.shown if self.shown > t else time.time()) - t; self.delays.append(d)
            if sid: self.store.x("UPDATE sentence SET delay=? WHERE id=?", round(d, 2), sid)

    def _let_go(self):
        """Nobody goes on speaking: show the held end of the sentence as it is."""
        h, self.held = self.held, None
        if h:
            try: self._show(h[1], h[1] + len(h[0]) / RATE, h[2])
            except Exception as e: self._tell("work", f"A sentence was not saved as text: {e}. Sound is still recorded.")

    def _one(self, a, b, x, cut=False, n=-1):
        h, self.held = self.held, None; heard = lambda s: checks.tidy_codes(self.speech.text(s, self.terms)); main = lambda s: engines.main(s, self.langs)
        try:
            g = self.last if self.last[0] == n and self.last[1] > len(x) - 1.2 * RATE else None  # the live words of this piece, nearly complete
            own = g[2] if h and g else heard(x); text = None
            if h and not checks.unclear(own, b - a) and engines.other(own) is None and main(own) == main(h[2]):
                full = heard(np.concatenate([h[0], x])); whole = None if checks.unclear(full, (len(h[0]) + len(x)) / RATE) else rest_from(full, h[2])
                if whole and main(whole) == main(own) and agrees(whole, join(h[2], own)): text = whole
                else: text = join(h[2], heard(x) if g else own)
                a, x = h[1], np.concatenate([h[0], x])
            if text is None:
                if h: self._show(h[1], a, h[2])  # another language or no words: the held end stands alone
                text = heard(x) if h and g else own
        except Exception as e:
            if h: self._show(h[1], a, h[2])
            self._now(None); self._tell("speech", f"Speech model does not answer. Sound is still recorded."); return self.store.add_sentence(self.mid, a, b, unclear=1, warn="No text: speech model did not answer")["id"]
        self.hearing = False
        if cut and WHOLE and not checks.unclear(text, b - a) and engines.other(text) is None:
            head, tail = split_end(text)
            if tail and (head or not h):  # never held twice: a very long sentence is shown in parts
                mid = b - (b - a) * len(tail) / len(text); sid = self._show(a, mid, head) if head else None
                keep = min(len(x), max(int(HARD * RATE), int(1.3 * len(x) * len(tail) / len(text))))  # enough sound for the whole rest
                self._hold(x[-keep:], mid, tail); return sid
        sid = self._show(a, b, text)
        if MEND and not WHOLE: self._chain(sid, a, b, x, text, cut)
        return sid

    def _chain(self, sid, a, b, x, text, cut):
        """Remember a piece. When the one before was cut in the middle of speech, the two may be one sentence."""
        r = None if checks.unclear(text, b - a) or engines.other(text) is not None else {"sid": sid, "a": a, "b": b, "x": x, "text": text, "cut": cut, "gen": self.job}
        p, self.prev = self.prev, r
        if r and sid and p and p["cut"] and p["gen"] == r["gen"] and a - p["b"] < .8 and engines.main(text, self.langs) == engines.main(p["text"], self.langs): self.todo.append((p, r, 0))

    def _mend(self):
        """Read two pieces again in one go. The unfinished end of the first moves to the second, both are translated again. A new piece always goes first."""
        if not self.todo or len(getattr(self.cutter, "loud", ())) * BLOCK / RATE > ROOM and not self.stop_ev.is_set(): return
        try: p, r, n = self.todo.popleft()
        except IndexError: return
        if r["gen"] != self.gen: return
        row = lambda q: self.store.sentence(q["sid"]); go = lambda k=0, t=0: False if not self.q.empty() or self.stop_ev.is_set() and not self.record else None
        try:
            head, tail = split_end(p["text"]); share = len(tail) / len(p["text"])
            if not tail or not head and len(p["x"]) + len(r["x"]) > LONG * RATE: return
            keep = min(len(p["x"]), max(int(HARD * RATE), int(1.3 * len(p["x"]) * share))); x = np.concatenate([p["x"][-keep:], r["x"]])
            full = checks.tidy_codes(self.speech.text(x, self.terms)); whole = None if checks.unclear(full, len(x) / RATE) else rest_from(full, tail)
            if not whole or engines.main(whole, self.langs) != engines.main(r["text"], self.langs) or not agrees(whole, join(tail, r["text"])) or ended(whole, tail): return
            if go() is False: raise engines.Stopped()
            old = [row(p), row(r)]; to = [k for k in ("en", "zh", "ja") if k in self.langs or any(o[k] for o in old)]
            new = self._again(whole, to, go); first = self._again(head, to, go, {k: first_sentences(p["text"], head, old[0][k]) for k in to}) if head else None
            if any(row(q)["wrong"] for q in (p, r)): return  # marked by a person: stays as it was
            mid = p["b"] - (p["b"] - p["a"]) * share; S = [self.store.update_sentence(r["sid"], t_start=mid, **new)]
            if head: S.insert(0, self.store.update_sentence(p["sid"], t_end=mid, **first))
            else: self.store.x("DELETE FROM sentence WHERE id=?", p["sid"])
            self.send({"type": "mend", "s": S, "gone": 0 if head else p["sid"]})
            r.update(a=mid, text=whole, x=np.concatenate([p["x"][-max(1, int(1.1 * len(p["x"]) * share)):], r["x"]]))
        except engines.Stopped:
            if n < 2 and len(self.todo) < self.todo.maxlen: self.todo.appendleft((p, r, n + 1))
        except Exception: pass  # both pieces are on the screen and saved already

    def _again(self, text, to, go, have={}):
        """All fields of a corrected sentence, or an error: never half of them."""
        lang, base = engines.language(text, self.langs), engines.main(text, self.langs)
        f = {k: self.pool.submit(self._tr1, text, k, go) for k in to if k != lang and not have.get(k)}; up = {k: v for k, v in have.items() if v and k != lang} | {k: x.result() for k, x in f.items()}
        if not all(up.values()): raise RuntimeError("no translation")
        if lang != "mix": up[lang] = text
        t = {k: up[k] for k in self.langs}
        return up | {"original": text, "lang": lang, "warn": self._warn(text, t if base in t else t | {base: text})}

    def _warn(self, text, t): return " ".join(filter(None, [differ(t), checks.doubtful_code(text, self.known)]))

    def _hold(self, x, a, tail):
        """The unfinished end waits for the next piece. Until then it is on the screen like words being spoken, with a first translation."""
        lang = engines.main(tail, self.langs); self.held = (x, a, tail, time.time()); self.early = {}; self._now({"lang": lang, "t": {lang: tail} if lang in self.langs else {}})
        for k in self.langs:
            if k == lang or not self.q.empty(): continue
            try: self.early[k] = self._tr1(tail, k, None)
            except Exception: return  # only a first look
            if self.held: self._now({"lang": lang, "t": {lang: tail, **self.early} if lang in self.langs else dict(self.early)})

    def jump(self):
        """The recording goes on at another place: what was said at the old one is not wanted any more."""
        self.gen += 1; self.jumped = True; self.todo.clear()

    def _show(self, a, b, text):
        if self.job != self.gen: return None
        try: return self._say(a, b, text)
        finally: self.shown = time.time()  # for the caption delay: without the first look at the next sentence

    def _say(self, a, b, text):
        seen, self.guess = self.guess, {}
        if checks.unclear(text, b - a):
            s = self.store.add_sentence(self.mid, a, b, unclear=1, original=text); self.send({"type": "sentence", "s": s}); return s["id"]
        far = engines.other(text)
        if far is not None:  # not translated in the first build: a label in both boxes, the heard words stay in "original"
            s = self.store.add_sentence(self.mid, a, b, original=text, lang="other", **{k: engines.label(far) for k in self.langs}); self.send({"type": "sentence", "s": s}); return s["id"]
        show = self.langs; lang, base = engines.language(text, show), engines.main(text, show)
        s = self.store.add_sentence(self.mid, a, b, original=text, lang=lang, **({} if lang == "mix" else {lang: text}))
        self.send({"type": "sentence", "s": s | {"pending": 1, "part": both({k: v for k, v in seen.items() if k != lang})}})  # original first, translation follows

        def on(k, t):  # the first translation of the unfinished sentence stays until the new one is as long
            if len(t) >= len(seen.get(k, "")): self.send({"type": "part", "id": s["id"], "t": both({k: t})})
        up = self._translate(text, [k for k in show if k != lang], on)
        if lang == "mix" and not up.get(base): up[base] = text
        t = {k: up.get(k) or s[k] for k in show}
        w = self._warn(text, t if base in show else t | {base: text})
        if w: up["warn"] = w
        self.send({"type": "sentence", "s": self.store.update_sentence(s["id"], **up)}); return s["id"]

    def _translate(self, text, to, on=None):
        up = {}; f = {k: self.pool.submit(self._tr1, text, k, on) for k in to}
        for k, x in f.items():
            try: up[k] = x.result()
            except Exception: self._tell("tr", "Translation does not answer. Original text is still shown and saved."); up["warn"] = "Not translated"
        return up

    def _tr1(self, text, k, on):
        last = 0

        def some(t):  # not more than 7 times a second, the screen needs no more
            nonlocal last
            if time.time() - last < .15: return
            last = time.time(); return on(k, checks.tidy_codes(t))
        return checks.tidy_codes(self.tr.translate(text, k, self.terms, **({"on": some} if on else {})))

    def _now(self, s):
        """The sentence somebody is speaking now. Only on the screen, never saved."""
        if s is None: self.guess = {}
        self.send({"type": "now", "s": s and s | {"t": both(s["t"])}})

    def _guess(self):
        """Words while somebody speaks. Finished sentences always go first."""
        done = (-1, 0); old = ""
        while not self.stop_ev.wait(.1):
            if self.hearing or not self.q.empty() or not (o := self.cutter.open()): continue
            n, x = o
            if n == done[0] and len(x) - done[1] < NEW * RATE: continue
            if n != done[0]: old = ""
            done = (n, len(x)); here = lambda: n == self.cutter.n and not self.stop_ev.is_set()
            try:
                text = checks.tidy_codes(self.speech.text(x, self.terms))
                if not here() or text == old or checks.unclear(text, len(x) / RATE) or engines.other(text) is not None: continue
                self.last = (n, len(x), text); old = text; show = self.langs; base = engines.main(text, show)
                h = self.held
                if base in show: self.guess = {}; self._now({"lang": base, "t": {**self.early, base: join(h[2], text)} if h and engines.main(h[2], show) == base else {base: text}}); continue
                # the spoken language is not on the screen: a first translation instead, and the heard words are not shown
                if self.busy: continue
                was = dict(self.guess)

                def on(k, t):
                    if not here(): return False
                    if len(t) >= len(was.get(k, "")): self.guess[k] = t; self._now({"lang": base, "t": dict(self.guess)})
                f = [(k, self.pool.submit(self._tr1, text, k, on)) for k in show]
                for k, r in f:
                    t = r.result()
                    if here() and show == self.langs: self.guess[k] = t; self._now({"lang": base, "t": dict(self.guess)})
            except Exception: pass  # only a first look: the finished sentence reports real problems

    def switch(self, langs):
        """Other languages on the screen, also during a meeting. The last sentences follow, older ones stay as they are."""
        self.langs = tuple(langs)
        for s in self.store.sentences(self.mid)[-KEEP:]: self.q.put(s["id"])

    def _fill(self, sid):
        s = self.store.sentence(sid); to = [k for k in self.langs if not s[k]]
        if s["unclear"] or not to: return
        if s["lang"] == "other": self.send({"type": "sentence", "s": self.store.update_sentence(sid, **{k: engines.label(engines.other(s["original"])) for k in to})}); return
        try:
            up = {k: v for k, v in self._translate(s["original"], to).items() if v}
            w = differ({k: up.get(k) or s[k] for k in self.langs})
            if w: up["warn"] = w
            if up: self.send({"type": "sentence", "s": self.store.update_sentence(sid, **up)})
        except Exception as e: self._tell("fill", f"An older sentence was not translated: {e}")

    def stop(self):
        self.stop_ev.set(); self.a.join(15)
        if not self.record:  # nothing is kept, so do not finish the waiting sentences
            while not self.q.empty(): self.q.get()
            self.q.put(None)
        self.w.join(60)
        if self.g: self.g.join(5)
        self.pool.shutdown(wait=False)
