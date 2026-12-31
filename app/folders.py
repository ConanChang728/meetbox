# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
"""A saved meeting as a folder with its name: on this box, a USB disk or a network drive. And back again.

What was chosen when saving is in it: minutes and transcripts to read, sound, video, and meeting.json, from which MeetBox reads the meeting again.
A place that is not connected is waited for: the meeting is always complete on the box first. Disks of NVS are never offered."""
import json, os, pathlib, re, shutil, threading, time
from . import demo
PLUG = "/plug/"  # compose.yaml: the folders of the box where USB disks (media) and network drives (mnt) appear
NVS, DEAD = ("nvs-backup", "storage/recordings", "recordings", "frigate.db"), {"iso9660", "udf", "squashfs", "tmpfs", "overlay", "autofs"}
NET = {"cifs", "smb3", "nfs", "nfs4", "fuse.sshfs"}
LANG = {"en": ("English", "minutes_en", "en"), "ja": ("Japanese", "minutes_ja", "ja"), "zh": ("Chinese Simplified", "minutes_zh_hans", "zh_hans"), "zt": ("Chinese Traditional", "minutes_zh_hant", "zh_hant")}


def safe(t):
    """A name that Windows, macOS and USB disks accept too."""
    t = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', "_", t).strip(" ."); t = t.encode()[:180].decode(errors="ignore").strip(" .") or "meeting"
    return "_" + t if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", t) else t


def mounts(text=None):
    """[(path, kind of file system)] of what is connected below PLUG."""
    out = {}
    for l in (text if text is not None else open("/proc/self/mountinfo").read()).splitlines():
        a, _, b = l.partition(" - "); p = re.sub(r"\\(\d{3})", lambda m: chr(int(m[1], 8)), a.split()[4]).encode("latin-1", "ignore").decode(errors="replace") if "\\" in a else a.split()[4]
        if p.startswith(PLUG) and p.count("/") > 2 and b.split()[0] not in DEAD: out[p] = b.split()[0]
    return sorted(out.items())


STUCK = {}
def soon(key, f, sec=3):
    """A network drive that went away can block for minutes: then it counts as not connected."""
    t, since = STUCK.get(key, (None, 0))
    if t and t.is_alive() and time.monotonic() - since > sec: return None
    out = []
    def go():
        try: out.append(f())
        except OSError: pass
    t = threading.Thread(target=go, daemon=True); STUCK[key] = t, time.monotonic(); t.start(); t.join(sec); return out[0] if out else None


def stamp(s): s = int(s); return f"{s // 3600}:{s // 60 % 60:02}:{s % 60:02}"


def texts(m):
    """{file name: text} for people. Chinese in both scripts."""
    out, head = {}, f"{m['title']}\n{m['started']}, {m['minutes_len']} min\n\n"; keep = m["kept"] or m["shown"]; L = lambda ks: [k for k in ks for k in ((k, "zt") if k == "zh" else (k,))]
    for k in L(["en", "ja", "zh"]):
        n, mf, sf = LANG[k]; what = "what_" + sf; acts = [f"- {a['who'] + ': ' if a['who'] else ''}{a[what]}{' (' + a['due'] + ')' if a['due'] else ''}" for a in m["actions"] if a.get(what)]
        if m[mf] or acts: out[f"Minutes - {n}.txt"] = head + m[mf] + ("\n\nActions\n" + "\n".join(acts) if acts else "") + "\n"
    for k in L(keep):
        rows = [f"[{stamp(s['t_start'])}] {s[LANG[k][2]]}" for s in m["sentences"] if s[LANG[k][2]]]
        if rows: out[f"Transcript - {LANG[k][0]}.txt"] = head + "\n".join(rows) + "\n"
    return out


def flush(f):
    fd = os.open(f, os.O_RDONLY)
    try: os.fsync(fd)
    finally: os.close(fd)


def brief(d):
    """What is in a saved folder, or None when it is not one."""
    f = d / "meeting.json"
    try:
        if d.is_symlink() or f.is_symlink() or not f.is_file() or f.stat().st_size > demo.MOST: return None
        x = json.loads(f.read_text(encoding="utf-8")); m = demo.tidy(x)["meeting"]; have = {k["kind"] for k in demo.films(d, x)}
        return {"folder": d.name, "title": m["title"], "started": m["started"], "t0": m["t0"], "minutes_len": max(1, round(m["seconds"] / 60)), "sound": "audio" in have, "video": "video" in have}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError): return None


class Folders:
    def __init__(self, box, start=True):
        self.box, self.note, self.lock, self.wake, self.stop = box, {}, threading.Lock(), threading.Event(), threading.Event()
        if start: threading.Thread(target=self.run, daemon=True).start()

    # ---- places
    def places(self):
        """This box, then what is connected now."""
        E = os.environ.get; P = [{"id": "box", "name": "This box", "shown": E("MB_SAVED_SHOWN", "Documents/MeetBox"), "root": pathlib.Path(E("MB_SAVED", "") or self.box.data / "saved"), "top": None}]
        for x in filter(None, E("MB_PLACES", "").split(";")): n, p = x.split("=", 1); P.append(("USB disk", n, p))  # only for the tests
        P += [("Network drive" if t in NET else "USB disk" if p.startswith(PLUG + "media/") else "Disk", pathlib.Path(p).name, p) for p, t in mounts()]
        out = [P[0]]
        for kind, n, p in P[1:]:
            top = pathlib.Path(p)
            if soon(p, lambda top=top: top.is_dir() and os.access(top, os.W_OK) and not any((top / x).exists() for x in NVS)): out.append({"id": f"{kind}:{n}", "name": f"{kind} {n}", "shown": f"{n}/MeetBox", "root": top / "MeetBox", "top": top})
        for x in out:
            base = x["top"] or x["root"]
            if not x["top"]: base.mkdir(parents=True, exist_ok=True)
            x["free_gb"] = soon(str(base), lambda base=base: round(shutil.disk_usage(base).free / 1e9, 1))
        return [x for x in out if x["free_gb"] is not None]

    def now(self): return self.box.models.saved("folder") or "box"
    def place(self, i): return next((x for x in self.places() if x["id"] == i), None)
    def waiting(self): return self.box.store.q("SELECT id,title,copy_to FROM meeting WHERE copy_to!='' AND copied='' AND deleted='' AND approved_at!=''")
    def show(self): return {"now": self.now(), "places": [{k: x[k] for k in ("id", "name", "shown", "free_gb")} for x in self.places()], "waiting": [w | {"note": self.note.get(w["id"], "")} for w in self.waiting()]}

    def choose(self, i):
        if i != "off" and not self.place(i): raise ValueError("This disk is not connected any more")
        self.box.models.save("folder", i)

    # ---- into a folder
    def want(self, mid):
        """Called when a meeting is saved. The copy is made when its minutes are ready and the place is there."""
        i = self.now(); self.note.pop(mid, None); self.box.store.set(mid, copy_to="" if i == "off" else i, copied=""); return i != "off"

    def run(self):
        while not self.stop.is_set():
            self.wake.wait(5); self.wake.clear()
            try: self.work()
            except Exception as e: print("folders:", type(e).__name__, str(e)[:120], flush=True)  # one bad meeting or disk must not end the work for the others

    def work(self):
        W = self.box.store.q("SELECT id,title,copy_to FROM meeting WHERE copy_to!='' AND copied='' AND deleted='' AND status='approved'")
        if not W: return
        P = {x["id"]: x for x in self.places()}
        for w in W:
            i = w["id"]; p = P.get(w["copy_to"]); old = self.note.get(i)
            if not p: self.note[i] = f"Waiting for {w['copy_to'].replace(':', ' ', 1)}: connect it"
            else:
                try:
                    d = self.put(i, p); self.note.pop(i, None); self.box.store.set(i, copied=f"{p['name']}: {p['shown']}/{d}"); self.box.send({"type": "folder", "id": i, "text": f"“{w['title']}” is in the folder: {p['name']}, {p['shown']}/{d}"}); continue
                except (OSError, ValueError) as e: self.note[i] = "No room there" if getattr(e, "errno", 0) == 28 else f"Could not write there: {getattr(e, 'strerror', None) or e}"
            if self.note[i] != old: self.box.send({"type": "folder", "id": i, "text": f"“{w['title']}” is saved on the box, not in the folder yet. {self.note[i]}"})

    def put(self, mid, p):
        with self.lock:
            st, root = self.box.store, p["root"]; m = st.meeting(mid); root.mkdir(exist_ok=True); name = safe(m["title"]); d, n = root / name, 1
            def mine(d): b = brief(d); return b and b["title"] == demo.tidy_title(m["title"]) and b["t0"] == m["t0"]
            while (d.exists() or d.is_symlink()) and not mine(d): n += 1; d = root / f"{name} ({n})"
            size = sum(f.stat().st_size for f in self.box.folder(mid).glob("*") if f.is_file())
            if shutil.disk_usage(root).free < size + 5e6: raise OSError(28, "No space")
            part, old = root / f".meetbox-{mid}.part", root / f".meetbox-{mid}.old"; shutil.rmtree(part, ignore_errors=True)
            try:
                demo.pack(st, self.box.data, mid, part)
                for f, t in texts(m).items(): (part / f).write_text(t, encoding="utf-8-sig", newline="\r\n")
                o = root.stat()
                for f in (part, *part.iterdir()):
                    try: os.chown(f, o.st_uid, o.st_gid)  # the owner of the disk can move and delete it
                    except OSError: pass
                    if f != part: flush(f)
                shutil.rmtree(old, ignore_errors=True)
                if d.exists(): d.rename(old)
                part.rename(d); shutil.rmtree(old, ignore_errors=True)
            except BaseException:
                shutil.rmtree(part, ignore_errors=True)
                if old.exists() and not d.exists(): old.rename(d)
                raise
            try: flush(root)
            except OSError: pass
            return d.name

    # ---- and back
    def saved(self):
        """All meetings in the folders of this box and of what is connected."""
        have = {(r["title"], r["t0"]): r for r in self.box.store.q("SELECT id,title,t0,deleted FROM meeting WHERE record=1")}; out = []
        for p in self.places():
            def look(p=p): return [b for d in sorted(p["root"].iterdir())[:3000] if not d.name.startswith(".") and d.is_dir() and (b := brief(d))] if p["root"].is_dir() else []
            for b in soon("look " + p["id"], look, 20) or []:
                r = have.get((b["title"], b.pop("t0"))); out.append(b | {"place": p["id"], "place_name": p["name"], "here": "" if not r else "deleted" if r["deleted"] else "list"})
        return sorted(out, key=lambda b: b["started"], reverse=True)

    def bring(self, place, folder):
        """The meeting of a folder comes into the list again, saved and locked. The folder stays as it is."""
        p = self.place(place)
        if not p: raise ValueError("This disk is not connected any more")
        if folder.startswith(".") or folder not in (os.listdir(p["root"]) if p["root"].is_dir() else ()): raise ValueError("This folder is not there any more")
        with self.lock:
            d = p["root"] / folder; b = brief(d); st = self.box.store
            if not b: raise ValueError("This folder cannot be read as a meeting")
            for r in st.q("SELECT id,deleted FROM meeting WHERE title=? AND t0=? AND record=1", b["title"], b["t0"]):
                if not r["deleted"]: raise ValueError("This meeting is in Meetings already")
                raise ValueError("This meeting is in Settings > Deleted. Undo brings it back")
            size = sum(f.stat().st_size for f in d.iterdir() if f.is_file())
            if shutil.disk_usage(self.box.data).free < size + 2e9: raise ValueError("The disk of the box is full. Delete old meetings first")
            mid = demo.unpack(st, self.box.data, d); st.set(mid, status="approved", deleted="", copy_to=place, copied=f"{p['name']}: {p['shown']}/{folder}")
            if not st.q("SELECT 1 FROM meeting WHERE id=? AND approved_at!=''", mid): st.set(mid, approved_at=time.strftime("%Y-%m-%d %H:%M"))
            return mid
