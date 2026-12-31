# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
"""All meeting data in one SQLite file."""
import sqlite3, threading, time
from opencc import OpenCC
_S, _T = OpenCC("t2s"), OpenCC("s2t")
hans, hant = _S.convert, _T.convert


def split(r, *names):
    """Chinese in both scripts, for example zh -> zh_hans and zh_hant. Japanese is never converted: its characters would be damaged."""
    return r | {f"{n}_hans": hans(r[n]) for n in names} | {f"{n}_hant": hant(r[n]) for n in names}


SCHEMA = """
CREATE TABLE IF NOT EXISTS meeting(id INTEGER PRIMARY KEY, started TEXT, t0 REAL, title TEXT, template TEXT, audio_only INT DEFAULT 0, seconds REAL DEFAULT 0, status TEXT DEFAULT 'live', keep INT DEFAULT 0, approved_at TEXT DEFAULT '', minutes_en TEXT DEFAULT '', minutes_zh TEXT DEFAULT '', minutes_ja TEXT DEFAULT '', langs TEXT DEFAULT 'en,ja', record INT DEFAULT 1);
CREATE TABLE IF NOT EXISTS sentence(id INTEGER PRIMARY KEY, meeting_id INT REFERENCES meeting(id), t_start REAL, t_end REAL, lang TEXT DEFAULT '', original TEXT DEFAULT '', en TEXT DEFAULT '', zh TEXT DEFAULT '', ja TEXT DEFAULT '', warn TEXT DEFAULT '', unclear INT DEFAULT 0, delay REAL DEFAULT 0, wrong TEXT DEFAULT '', said TEXT DEFAULT '');
CREATE INDEX IF NOT EXISTS s_m ON sentence(meeting_id, t_start);
CREATE TABLE IF NOT EXISTS action(id INTEGER PRIMARY KEY, meeting_id INT REFERENCES meeting(id), who TEXT DEFAULT '', what_en TEXT DEFAULT '', what_zh TEXT DEFAULT '', what_ja TEXT DEFAULT '', due TEXT DEFAULT '', sid INT);
CREATE TABLE IF NOT EXISTS media(id INTEGER PRIMARY KEY, meeting_id INT REFERENCES meeting(id), kind TEXT, file TEXT, offset REAL DEFAULT 0);
CREATE TABLE IF NOT EXISTS term(id INTEGER PRIMARY KEY, en TEXT, zh TEXT DEFAULT '', ja TEXT DEFAULT '', note TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS figures(meeting_id INTEGER PRIMARY KEY REFERENCES meeting(id), speech_model TEXT, translate_model TEXT, seconds REAL, gpu REAL, peak REAL, mem REAL, speech REAL, translate REAL, delay REAL);
"""


class Locked(Exception): pass


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path, check_same_thread=False); self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.db.execute("PRAGMA journal_mode=WAL"); self.db.execute("PRAGMA synchronous=FULL"); self.db.execute("PRAGMA secure_delete=ON"); self.db.executescript(SCHEMA)
        def cols(tab): return {r["name"] for r in self.db.execute(f"PRAGMA table_info({tab})")}
        T = "TEXT DEFAULT ''"  # columns added after the first version
        for tab, c, d in (("sentence", "delay", "REAL DEFAULT 0"), ("sentence", "wrong", T), ("sentence", "said", T), ("sentence", "ja", T), ("meeting", "minutes_ja", T), ("meeting", "langs", "TEXT DEFAULT 'en,zh'"), ("meeting", "record", "INT DEFAULT 1"), ("meeting", "deleted", T), ("meeting", "copy_to", T), ("meeting", "copied", T), ("meeting", "shown", T), ("meeting", "kept", T), ("meeting", "t_speech", "REAL"), ("meeting", "t_translate", "REAL"), ("figures", "dla", "REAL"), ("figures", "dla_peak", "REAL"), ("action", "what_ja", T), ("term", "ja", T)):
            if c not in cols(tab): self.db.execute(f"ALTER TABLE {tab} ADD COLUMN {c} {d}")

    def q(self, sql, *a):
        with self.lock: return [dict(r) for r in self.db.execute(sql, a).fetchall()]

    def x(self, sql, *a):
        with self.lock, self.db: return self.db.execute(sql, a).lastrowid

    # meetings
    def start(self, title, template, audio_only, langs=("en", "ja"), record=True):
        now = time.time()
        return self.x("INSERT INTO meeting(started,t0,title,template,audio_only,langs,record,shown) VALUES(?,?,?,?,?,?,?,?)", time.strftime("%Y-%m-%d %H:%M", time.localtime(now)), now, title, template, int(audio_only), ",".join(langs), int(record), ",".join(langs))

    def show_langs(self, mid, langs):
        """Languages changed during the meeting. shown: all that were ever on the screen."""
        o = self.q("SELECT langs,shown FROM meeting WHERE id=?", mid)[0]; self.set(mid, langs=",".join(langs), shown=",".join(dict.fromkeys((o["shown"] or o["langs"]).split(",") + list(langs))))

    def next_title(self):
        """meeting_2026-12-26_01, _02 ... for each day."""
        p = time.strftime("meeting_%Y-%m-%d_"); n = [m["title"][len(p):] for m in self.q("SELECT title FROM meeting WHERE record=1") if m["title"].startswith(p)]
        return f"{p}{max([int(x) for x in n if x.isascii() and x.isdigit()], default=0) + 1:02}"

    def set(self, mid, **k):
        self.x(f"UPDATE meeting SET {','.join(c + '=?' for c in k)} WHERE id=?", *k.values(), mid)

    def forget(self, mid):
        """A meeting without recording: remove every trace, also from the database's own log file."""
        for t, c in (("sentence", "meeting_id"), ("action", "meeting_id"), ("media", "meeting_id"), ("figures", "meeting_id"), ("meeting", "id")): self.x(f"DELETE FROM {t} WHERE {c}=?", mid)
        self.q("PRAGMA wal_checkpoint(TRUNCATE)")

    def recover(self):
        """After a power cut: close meetings that were still open."""
        for m in self.q("SELECT id FROM meeting WHERE record=0"): self.forget(m["id"])
        n = 0
        for m in self.q("SELECT id FROM meeting WHERE status IN ('live','working')"):
            end = self.q("SELECT MAX(t_end) e FROM sentence WHERE meeting_id=?", m["id"])[0]["e"] or 0
            self.set(m["id"], status="working", seconds=end); n += 1
        return n

    def head(self, m): 
        m["minutes_len"] = max(1, round(m["seconds"] / 60)); m["langs"] = m["langs"].split(","); return m

    def cut_off(self, mid, at):
        """Sentences after this second are not kept: a played recording had started over."""
        self.x("DELETE FROM sentence WHERE meeting_id=? AND t_start>=?", mid, at)

    def meetings(self, deleted=False):
        """deleted: those in Settings > Deleted, from where they can come back."""
        return [self.head(m) for m in self.q("SELECT id,started,title,template,langs,seconds,status,keep,approved_at,EXISTS(SELECT 1 FROM media WHERE meeting_id=meeting.id AND kind='audio') sound,deleted,copied FROM meeting WHERE record=1 AND (deleted!='')=? ORDER BY id DESC", int(deleted))]

    def meeting(self, mid):
        r = self.q("SELECT * FROM meeting WHERE id=?", mid)
        if not r: return None
        m = split(self.head(r[0]), "minutes_zh"); m["shown"] = m["shown"].split(",") if m["shown"] else m["langs"]; m["kept"] = m["kept"].split(",") if m["kept"] else []
        for f in self.q("SELECT speech,translate FROM figures WHERE meeting_id=?", mid):  # meetings before these two were kept with the meeting
            if m["t_speech"] is None and m["t_translate"] is None: m["t_speech"], m["t_translate"] = f["speech"], f["translate"]
        m["sentences"] = self.sentences(mid)
        m["actions"] = [split(a, "what_zh") for a in self.q("SELECT * FROM action WHERE meeting_id=? ORDER BY id", mid)]
        m["media"] = [{"kind": f["kind"], "url": f"/media/{mid}/{f['file']}", "offset": f["offset"]} for f in self.q("SELECT * FROM media WHERE meeting_id=?", mid)]
        return m

    def lock_meeting(self, mid, at, kept=()):
        """kept: languages of the transcript to keep, () = all. The minutes need all of them: while they are written, the others wait."""
        with self.lock:
            self.x("UPDATE meeting SET approved_at=?, kept=?, status=CASE status WHEN 'draft' THEN 'approved' ELSE status END WHERE id=?", at, ",".join(kept), mid)
            self.trim(mid)

    def trim(self, mid):
        """Delete the transcripts that were not chosen when the meeting was saved. Minutes and sound stay."""
        m = self.q("SELECT status,kept FROM meeting WHERE id=?", mid)
        if not m or m[0]["status"] != "approved" or not m[0]["kept"]: return
        keep = m[0]["kept"].split(","); gone = [k for k in ("en", "zh", "ja") if k not in keep]
        for s in self.q("SELECT id,lang,original FROM sentence WHERE meeting_id=?", mid) if gone else []:
            own = s["lang"] in keep  # the spoken words stay only when their language is kept
            self.update_sentence(s["id"], **dict.fromkeys(gone, ""), **({} if own else {"original": ""}))
        self.q("PRAGMA wal_checkpoint(TRUNCATE)")

    def ready(self, mid):
        """The minutes are written. Saved in the meantime: locked now."""
        with self.lock: self.x("UPDATE meeting SET status=CASE WHEN approved_at!='' THEN 'approved' ELSE 'draft' END WHERE id=? AND status='working'", mid); self.trim(mid)  # in one step: nothing may copy the meeting in between

    def edit(self, mid, body):
        with self.lock:
            m = self.q("SELECT * FROM meeting WHERE id=?", mid)[0]
            if m["status"] == "approved": raise Locked()
            def texts(b, p, old):  # Chinese may come back in either script
                z = next((b[k] for k in (p + "zh_hans", p + "zh_hant", p + "zh") if b.get(k) is not None), old.get(p + "zh", ""))
                return b.get(p + "en", old.get(p + "en")) or "", z, b.get(p + "ja", old.get(p + "ja")) or ""
            with self.db:
                self.db.execute("UPDATE meeting SET minutes_en=?,minutes_zh=?,minutes_ja=? WHERE id=?", (*texts(body, "minutes_", m), mid))
                if "actions" in body:
                    ok = {s["id"] for s in self.q("SELECT id FROM sentence WHERE meeting_id=?", mid)}
                    self.db.execute("DELETE FROM action WHERE meeting_id=?", (mid,))
                    for a in body["actions"]:
                        self.db.execute("INSERT INTO action(meeting_id,who,what_en,what_zh,what_ja,due,sid) VALUES(?,?,?,?,?,?,?)", (mid, a.get("who") or "", *texts(a, "what_", {}), a.get("due") or "", a.get("sid") if a.get("sid") in ok else None))

    # sentences
    def shape(self, s): return split(s, "zh")

    def add_sentence(self, mid, a, b, **k):
        i = self.x("INSERT INTO sentence(meeting_id,t_start,t_end) VALUES(?,?,?)", mid, a, b); return self.update_sentence(i, **k)

    def update_sentence(self, sid, **k):
        if k: self.x(f"UPDATE sentence SET {','.join(c + '=?' for c in k)} WHERE id=?", *k.values(), sid)
        return self.shape(self.q("SELECT * FROM sentence WHERE id=?", sid)[0])

    def sentence(self, sid): return self.shape(self.q("SELECT * FROM sentence WHERE id=?", sid)[0])
    def sentences(self, mid): return [self.shape(s) for s in self.q("SELECT * FROM sentence WHERE meeting_id=? ORDER BY t_start,id", mid)]

    def search(self, text, limit=200):
        """Scan, not an index: SQLite's trigram index misses two-character Chinese words. Fast enough for one site."""
        out = []
        for w in {text, hans(text), hant(text)}:
            k = "%" + w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            out += self.q("SELECT s.*,m.title,m.started,m.langs FROM sentence s JOIN meeting m ON m.id=s.meeting_id WHERE m.record=1 AND m.deleted='' AND (s.en LIKE ? ESCAPE '\\' OR s.zh LIKE ? ESCAPE '\\' OR s.ja LIKE ? ESCAPE '\\' OR s.original LIKE ? ESCAPE '\\') ORDER BY s.id DESC LIMIT ?", k, k, k, k, limit)
        return [self.shape(s) | {"langs": s["langs"].split(",")} for s in sorted({s["id"]: s for s in out}.values(), key=lambda s: -s["id"])[:limit]]
