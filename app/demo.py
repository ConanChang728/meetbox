# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
"""A meeting as a folder (meeting.json, audio.wav), to give it to another box.

  python -m app.demo export 15 FOLDER      python -m app.demo import FOLDER"""
import json, math, os, pathlib, re, shutil, sys
from .store import Store
M = ("started", "t0", "title", "template", "audio_only", "seconds", "status", "keep", "approved_at", "minutes_en", "minutes_zh", "minutes_ja", "langs", "record", "shown", "kept", "t_speech", "t_translate")
S = ("t_start", "t_end", "lang", "original", "en", "zh", "ja", "warn", "unclear", "delay", "wrong", "said")
A = ("who", "what_en", "what_zh", "what_ja", "due")
FIG = ("speech_model", "translate_model", "seconds", "gpu", "peak", "mem", "speech", "translate", "delay", "dla", "dla_peak")
NUM, MOST = {"t0", "audio_only", "seconds", "keep", "record", "t_speech", "t_translate", "t_start", "t_end", "unclear", "delay", "gpu", "peak", "mem", "speech", "translate", "dla", "dla_peak"}, 40e6  # MOST: bytes of meeting.json


def pack(st, data, mid, to):
    m = st.q("SELECT * FROM meeting WHERE id=?", mid)[0]; to = pathlib.Path(to); to.mkdir(parents=True, exist_ok=True); rows = st.q("SELECT * FROM sentence WHERE meeting_id=? ORDER BY t_start,id", mid); no = {s["id"]: i for i, s in enumerate(rows)}
    d = {"meeting": {k: m[k] for k in M}, "sentences": [{k: s[k] for k in S} for s in rows], "media": [],
         "actions": [{k: a[k] for k in A} | {"sentence": no.get(a["sid"])} for a in st.q("SELECT * FROM action WHERE meeting_id=? ORDER BY id", mid)]}
    if f := st.q("SELECT * FROM figures WHERE meeting_id=?", mid): d["figures"] = {k: v for k, v in f[0].items() if k != "meeting_id"}
    for f in st.q("SELECT kind,file,offset FROM media WHERE meeting_id=? ORDER BY id", mid):
        if (src := data / "meetings" / str(mid) / f["file"]).is_file(): shutil.copyfile(src, to / f["file"]); d["media"].append(f)
    (to / "meeting.json").write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def tidy_title(t): return "".join(c for c in t if c.isprintable())[:200] or "meeting"


def tidy(d):
    """A folder may come from anywhere: only the known fields, each of its own kind."""
    def num(v): return v if isinstance(v, (int, float)) and math.isfinite(v) and abs(v) < 1e12 else None
    def row(r, names): return {k: num(r.get(k)) if k in NUM else str(r.get(k) or "")[:200000] for k in names}
    langs = lambda t: ",".join(dict.fromkeys(k for k in t.split(",") if k in ("en", "zh", "ja")))
    m = row(d["meeting"], M); m |= {k: m[k] or 0 for k in ("t0", "audio_only", "seconds", "keep")} | {"record": 1, "title": tidy_title(m["title"]), "langs": langs(m["langs"]) or "en", "shown": langs(m["shown"]), "kept": langs(m["kept"]), "seconds": max(0, m["seconds"] or 0)}
    if m["status"] not in ("draft", "approved"): m["status"] = "approved" if m["approved_at"] else "draft"
    if m["template"] not in ("daily", "visit"): m["template"] = "daily"
    for k in ("started", "approved_at"): m[k] = m[k] if re.fullmatch(r"\d{4}-\d\d-\d\d( \d\d:\d\d(:\d\d)?)?", m[k]) else ""
    s = [row(x, S) for x in d["sentences"]]
    for x in s: x |= {k: x[k] or 0 for k in ("t_start", "t_end", "unclear", "delay")} | {"lang": x["lang"] if re.fullmatch(r"[A-Za-z-]{0,12}", x["lang"]) else "", "wrong": x["wrong"] if x["wrong"] in ("heard", "translated", "missing") else ""}
    return {"meeting": m, "sentences": s, "actions": [row(x, A) | {"sentence": x.get("sentence")} for x in d.get("actions") or []], "figures": row(d["figures"], FIG) if d.get("figures") else None}


def films(of, d):
    """Sound and video that are really there. Folders from before v0.9 name only the sound."""
    out = []
    for f in d.get("media", [{"kind": "audio", "file": "audio.wav"}]):
        n, o = str(f.get("file")), f.get("offset") or 0; kind = "audio" if n == "audio.wav" else "video" if re.fullmatch(r"video\d{1,4}\.mp4", n) else ""
        if kind and (p := pathlib.Path(of) / n).is_file() and not p.is_symlink() and isinstance(o, (int, float)) and math.isfinite(o): out.append({"kind": kind, "file": n, "offset": o})
    return out


def unpack(st, data, of):
    """The number of the new meeting, None when it is there already."""
    of = pathlib.Path(of); raw = json.loads((of / "meeting.json").read_text(encoding="utf-8")); d = tidy(raw); m = d["meeting"]
    if st.q("SELECT 1 FROM meeting WHERE title=? AND t0=?", m["title"], m["t0"]): return None
    put = lambda tab, r: st.x(f"INSERT INTO {tab}({','.join(r)}) VALUES({','.join('?' * len(r))})", *r.values())
    mid = put("meeting", m | {"deleted": "copying"}); f = data / "meetings" / str(mid)  # hidden until it is complete
    try:
        shutil.rmtree(f, ignore_errors=True); f.mkdir(parents=True); ids = []
        for x in films(of, raw): shutil.copyfile(of / x["file"], f / x["file"]); put("media", x | {"meeting_id": mid})
        for s in d["sentences"]: ids.append(put("sentence", s | {"meeting_id": mid}))
        for a in d["actions"]: n = a.pop("sentence"); put("action", a | {"meeting_id": mid, "sid": ids[n] if type(n) is int and 0 <= n < len(ids) else None})
        if d["figures"]: put("figures", {"meeting_id": mid} | d["figures"])
    except BaseException: shutil.rmtree(f, ignore_errors=True); st.forget(mid); raise
    st.set(mid, deleted=""); return mid


if __name__ == "__main__":
    data = pathlib.Path(os.environ.get("MB_DATA", pathlib.Path(__file__).resolve().parent.parent / "data")); (data / "meetings").mkdir(parents=True, exist_ok=True); st = Store(str(data / "meetbox.db"))
    if sys.argv[1] == "export": pack(st, data, int(sys.argv[2]), sys.argv[3])
    else: print("Demo meeting added to Meetings." if unpack(st, data, sys.argv[2]) else "The demo meeting is there already.")
