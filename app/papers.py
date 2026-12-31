# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
"""The documents of docs/ and bench/ as pages of the app, readable on the box without internet. Only the files in LIST."""
import html, pathlib, re
ROOT = pathlib.Path(__file__).parent.parent
LIST = {"SPEC": ("docs/SPEC.md", "Specification"), "REPORT": ("docs/REPORT.md", "Technical report"), "BOX": ("bench/BOX.md", "All measurements"), "RESULTS": ("bench/RESULTS.md", "First speech tests")}
CSS = """body{margin:0;background:#d5dae1;color:#0b0d0e;font:17px/1.55 system-ui,"Noto Sans","Noto Sans CJK TC",sans-serif}nav{background:#0b0d0e;padding:14px max(16px,calc(50vw - 460px));display:flex;gap:8px 22px;flex-wrap:wrap}nav a{color:#fff;text-decoration:none;padding:6px 0}nav a[aria-current]{border-bottom:3px solid #E8650A}
main{max-width:920px;box-sizing:border-box;margin:24px auto;background:#fff;border-radius:10px;padding:16px 40px 40px;overflow-wrap:anywhere}h1{font-size:32px;line-height:1.2}h2{font-size:23px;margin:32px 0 8px}h3{font-size:18px;margin:24px 0 6px}
.t{overflow-x:auto}table{border-collapse:collapse;width:100%;margin:12px 0;font-size:16px}th,td{overflow-wrap:break-word;text-align:left;vertical-align:top;padding:8px 10px;border-bottom:1px solid #c3cad3}pre{background:#eef1f4;padding:12px;border-radius:6px;overflow-x:auto;font-size:14px}code{background:#eef1f4;padding:1px 4px;border-radius:4px}pre code{padding:0}a{color:#0b57d0}
@media(max-width:600px){main{padding:8px 16px 24px;margin:0;border-radius:0}}@media print{nav{display:none}body{background:#fff}main{margin:0;padding:0;max-width:none}}"""


def inline(t):
    """Code, bold, italics and links. Everything is escaped first; a link leads to a document of the list or to a web address."""
    def link(m):
        u = m[2]; k = pathlib.PurePosixPath(u).stem
        if re.match(r"https?://", u): return f'<a href="{u}" target="_blank" rel="noopener noreferrer">{m[1]}</a>'
        return f'<a href="/doc/{k}">{m[1]}</a>' if k in LIST else m[1]
    out = []
    for i, p in enumerate(re.split(r"`([^`]+)`", html.escape(t))):
        out.append(f"<code>{p}</code>" if i % 2 else re.sub(r"(?<!\w)\*([^*\s][^*]*)\*(?!\w)", r"<em>\1</em>", re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", link, p))))
    return "".join(out)


def body(text):
    out, L, i = [], text.split("\n"), 0
    kind = lambda s: re.match(r"(#{1,4} |```|\||\s*[-*] |\s*\d+\. |---+$)", s)
    while i < len(L):
        s = L[i]
        if s.startswith("```"):
            j = next((k for k in range(i + 1, len(L)) if L[k].startswith("```")), len(L)); out.append("<pre><code>" + html.escape("\n".join(L[i + 1:j])) + "</code></pre>"); i = j + 1; continue
        if m := re.match(r"(#{1,4}) (.*)", s): out.append(f"<h{len(m[1])}>{inline(m[2])}</h{len(m[1])}>")
        elif s.startswith("|"):
            rows = []
            while i < len(L) and L[i].startswith("|"): rows.append([c.strip() for c in L[i].strip().strip("|").split("|")]); i += 1
            head = len(rows) > 1 and all(re.fullmatch(r":?-+:?", c) for c in rows[1])
            if head: del rows[1]
            out.append('<div class="t"><table>' + "".join("<tr>" + "".join(f"<{t}>{inline(c)}</{t}>" for c in r) + "</tr>" for n, r in enumerate(rows) for t in ["th" if head and not n else "td"]) + "</table></div>"); continue
        elif m := re.match(r"\s*([-*]|\d+\.) ", s):
            tag = "ul" if m[1] in "-*" else "ol"; items = []
            while i < len(L) and L[i].strip() and (n := re.match(r"\s*([-*]|\d+\.) (.*)", L[i]) or (items and not kind(L[i]) and L[i])):
                if isinstance(n, str): items[-1] += " " + n.strip()
                else: items.append(n[2])
                i += 1
            out.append(f"<{tag}>" + "".join(f"<li>{inline(x)}</li>" for x in items) + f"</{tag}>"); continue
        elif re.match(r"---+$", s): out.append("<hr>")
        elif s.strip():
            p = [s]
            while i + 1 < len(L) and L[i + 1].strip() and not kind(L[i + 1]): i += 1; p.append(L[i])
            out.append(f"<p>{inline(' '.join(p))}</p>")
        i += 1
    return "\n".join(out)


def page(k):
    f, title = LIST[k]; nav = "".join(f'<a href="/doc/{x}"{" aria-current=page" if x == k else ""}>{LIST[x][1]}</a>' for x in ("SPEC", "REPORT", "BOX"))
    return f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>MeetBox: {title}</title><style>{CSS}</style></head><body><nav><a href="/">MeetBox</a>{nav}<a href="/doc/{k}/file" download="MeetBox-{k}.md">Download</a></nav><main>{body((ROOT / f).read_text())}</main></body></html>'
