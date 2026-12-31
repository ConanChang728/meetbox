# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
"""Plain rules that compare the two languages. No AI: the same input always gives the same answer."""
import re, unicodedata
_D = {c: i for i, c in enumerate("零一二三四五六七八九")} | {"两": 2, "兩": 2, "〇": 0}
_U = {"十": 10, "百": 100, "千": 1000}
_EN = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {w: (i + 2) * 10 for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split())}
CODE = re.compile(r"(?<![A-Za-z])([A-Za-z]{1,3})[\s\-–]*(\d{2,5})(?![\d%])")
_NOTCODE = {"at", "in", "to", "of", "is", "by", "on", "the", "for", "and", "are", "was", "all", "per", "has", "am", "pm", "no", "or", "up", "a", "we", "dn"}
NEG_EN = re.compile(r"\b(not|never|no|cannot|don'?t|can'?t|won'?t|mustn'?t|\w+n't|isnt|hasnt|havent|didnt|without|until|unless|prohibited|forbidden|banned)\b", re.I)
NEG_JA = re.compile(r"ない|なく|なかっ|ません|禁止|厳禁|ずに|するな|だめ|ダメ|無し|なし(?!で)|不要|不可|未")
ORDER_JA = re.compile(r"ないで|てはいけ|てはなら|では(?:いけ|なら)|禁止|厳禁|(?<!ものでは)(?<!わけでは)(?<!ものじゃ)ないこと|するな|てはだめ|できません|できない|不可")
NEG_ZH = re.compile(r"不(?!过|過|同|错|錯|但|仅|僅)|没|沒|未|禁止|勿|别(?!的)|別(?!的)|无法|無法")
ORDER_EN = re.compile(r"\b(do not|don'?t|must not|cannot|can'?t|never)\b", re.I)
ORDER_ZH = re.compile(r"不要|不能|不可(?![爱愛能思])|不得|禁止|不准|不许|不許|请勿|請勿|切勿|不应|不應")


def zh_number(s: str) -> float:
    if not any(c in _U or c in "万萬" for c in s):
        return float("".join(str(_D[c]) for c in s))
    total = sec = cur = 0
    for c in s:
        if c in _D: cur = _D[c]
        elif c in _U: sec += (cur or 1) * _U[c]; cur = 0
        else: total += (sec + cur) * 10000; sec = cur = 0
    return float(total + sec + cur)


_ENDIG = {w: str(i) for i, w in enumerate("zero one two three four five six seven eight nine".split())} | {"oh": "0"}
_SPOKEN_ZH = re.compile(r"(?<![A-Za-z])([A-Z]{1,3})[\s\-]*([零〇一二两三四五六七八九]{2,5})(?![十百千点])")
_SPOKEN_EN = re.compile(r"(?<![A-Za-z])([A-Z]{1,3})[\s\-]+((?:(?:%s)[\s\-]+){1,4}(?:%s))\b" % (("|".join(_ENDIG),) * 2))


def tidy_codes(t: str) -> str:
    """'P三零四' and 'P three zero four' become 'P-304', so codes look the same in text, search and checks."""
    t = unicodedata.normalize("NFKC", t) if re.search("[０-９Ａ-Ｚａ-ｚ]", t) else t  # full-width, common in Japanese
    t = _SPOKEN_ZH.sub(lambda m: m[1] + "-" + "".join(str(_D[c]) for c in m[2]), t)
    return _SPOKEN_EN.sub(lambda m: m[1] + "-" + "".join(_ENDIG[w] for w in re.split(r"[\s\-]+", m[2])), t)


def codes(t: str) -> set[str]:
    t = tidy_codes(t)
    return {(a + n).upper() for a, n in CODE.findall(t) if a.lower() not in _NOTCODE}


_MON = {w: i + 1 for i, w in enumerate("january february march april may june july august september october november december".split())}
_ORD = {w: i + 1 for i, w in enumerate("first second third fourth fifth sixth seventh eighth ninth tenth".split())}
_ENW = re.compile(r"\b(?:(%s)(?:[- ](%s))?|(%s))(?: (hundred|thousand))?\b" % ("|".join(_TENS), "|".join(list(_EN)[1:10]), "|".join(sorted(_EN, key=len, reverse=True))), re.I)
_NW = r"(?:(?:%s)(?:[- ](?:%s))?|%s)" % ("|".join(_TENS), "|".join(list(_EN)[1:10]), "|".join(sorted(_EN, key=len, reverse=True)))
_HUN = re.compile(r"\b(%s) hundred(?: (%s))?\b" % (_NW, _NW), re.I)
_PT = re.compile(r"\b(%s) point (%s)\b" % (_NW, _NW), re.I)
_w = lambda s: sum(_EN.get(x, _TENS.get(x, 0)) for x in re.split(r"[- ]", s.lower()))
_ZHN = re.compile(r"[零〇一二两兩三四五六七八九十百千万萬]+(?:点[零〇一二三四五六七八九]+)?")
# "一" in ordinary words ("一起", "一个", "星期一") is not a quantity worth checking
_SKIP = re.compile(r"(?:星期|礼拜|禮拜|周|週)[一二三四五六日天]|十分(?=に|な|で)|千葉|九州|四国|四國|四川|一(?:緒|番|度|部|般|応|覧|方|人(?!当)|つ|起|下|些|定|样|樣|直|般|切|个|個|点(?!\d)|點|边|邊)|万一|萬一|统一|統一|唯一|第一时间")


_BIG = {"万": 1e4, "萬": 1e4, "億": 1e8, "亿": 1e8, "thousand": 1e3, "million": 1e6, "billion": 1e9}
# 九分 (Jiufen, a town in Taiwan): the speech model writes it like "nine minutes"
_JIUFEN = re.compile(r"九份|九分(?![間间待以後后前鐘钟半でま内內])")


def numbers(t: str) -> set[float]:
    t = re.sub(r"\b(hundred|thousand) and ", r"\1 ", tidy_codes(t))
    t = re.sub(r"(?<!\d)(1[3-9]|2[0-3])時", lambda m: f"{int(m[1]) - 12}時", t)  # 14時 and 2 pm
    t = CODE.sub(lambda m: m.group(0) if m.group(1).lower() in _NOTCODE else " ", t)
    t = re.sub(r"(?<=\d),(?=\d{3})", "", t); out = set()
    t = re.sub(r"(?<=[十百千万萬])[余餘多](?=[万萬件人名个個年米公])", "", t)  # 七十余万 = more than 700,000
    t = re.sub(r"(\d+(?:\.\d+)?) ?([万萬億亿]|(?:thousand|million|billion)\b)", lambda m: f"{float(m[1]) * _BIG[m[2].lower()]:.10g}" if float(m[1]) * _BIG[m[2].lower()] < 1e10 else m[0], t, flags=re.I)
    t = re.sub(r"(?<![\d.])(?:1(?=つ|[かヶカケ]月|回|個|人|日|週|年|時間|本)|[12](?=番目|つ目))", " ", t)  # like "one" and "second"
    # clock times: 14:00 and 2 pm mean the same
    def clock(m):
        h, mi = int(m.group(1)), int(m.group(2)); out.add(float(h % 12 or 12)); (mi and out.add(float(mi))); return " "
    t = re.sub(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", clock, t)
    for x in re.findall(r"\d+(?:\.\d+)?", t): out.add(float(x))
    t = _HUN.sub(lambda m: str(_w(m[1]) * 100 + (_w(m[2]) if m[2] else 0)), t)
    t = _PT.sub(lambda m: f"{_w(m[1])}.{_w(m[2])}", t)
    for x in re.findall(r"\d+(?:\.\d+)?", t): out.add(float(x))
    for m in _ENW.finditer(t):
        v = _TENS[m[1].lower()] + (_EN[m[2].lower()] if m[2] else 0) if m[1] else _EN[m[3].lower()]
        v *= {"hundred": 100, "thousand": 1000}.get((m[4] or "").lower(), 1)
        if v != 1 or m[4]: out.add(float(v))
    for w in re.findall(r"[A-Za-z]+", t):
        if w[:1].isupper() and w.lower() in _MON: out.add(float(_MON[w.lower()]))
        if w.lower() in _ORD and w.lower() not in ("first", "second"): out.add(float(_ORD[w.lower()]))
    for x in _ZHN.findall(_SKIP.sub(" ", t)):
        a, _, b = x.partition("点")
        if a and a not in ("万", "萬", "千", "百"):
            v = zh_number(a); v = float(f"{int(v)}.{''.join(str(_D[c]) for c in b)}") if b else v
            if v != 1: out.add(v)
    return out


def number_error(a: str, b: str) -> bool:
    """A small number written as a word on one side only is style, not a mistake: "one of them", "twice", "两遍". Digits always count,
    and so does a number that changed (each side has one the other does not have)."""
    x, y = numbers(a), numbers(b); more, less = x - y, y - x; one = re.compile(r"\bone\b|[一壱壹]", re.I)
    if one.search(b): more = more - {1.0}  # "one" and 一 are not counted as numbers, a digit 1 is
    if one.search(a): less = less - {1.0}
    for p, q in ((more, a), (less, b)):
        if 9.0 in p and _JIUFEN.search(q) and not re.search(r"\bmin|分", b if q is a else a): p.discard(9.0)
        if 30.0 in p and "半" in (b if q is a else a): p.discard(30.0)  # 十七分半 = 17 minutes 30 seconds
    if not more and not less: return False
    if more and less: return True
    d = {float(v) for v in re.findall(r"\d+(?:\.\d+)?", re.sub(r"(?<=\d),(?=\d{3})", "", a if more else b))}
    return any(v > 3 or v in d for v in more | less)


def digits(t: str) -> str:
    """Write every number the same way: 'twenty five' and '二十五' become 25. For counting errors only."""
    f = lambda v: f"{v:g}"
    t = CODE.sub(lambda m: m[0] if m[1].lower() in _NOTCODE else f" {m[1]}-{m[2]} ", tidy_codes(t))
    t = re.sub(r"\b(hundred|thousand) and ", r"\1 ", t)
    t = _HUN.sub(lambda m: str(_w(m[1]) * 100 + (_w(m[2]) if m[2] else 0)), t); t = _PT.sub(lambda m: f"{_w(m[1])}.{_w(m[2])}", t)
    t = _ENW.sub(lambda m: f(max(numbers(m[0]), default=0)) if numbers(m[0]) else m[0], t)
    return _ZHN.sub(lambda m: f(max(numbers(m[0]))) if numbers(m[0]) else m[0], t)


NEG, ORDER = {"en": NEG_EN, "zh": NEG_ZH, "ja": NEG_JA}, {"en": ORDER_EN, "zh": ORDER_ZH, "ja": ORDER_JA}


def compare(a: str, b: str, la: str = "en", lb: str = "ja") -> str:
    """Compare a sentence in two languages. Return a short warning for the screen, or an empty string."""
    if not a.strip() or not b.strip(): return ""
    w = []
    if codes(a) != codes(b): w.append("Codes differ")
    if number_error(a, b): w.append("Numbers differ")
    if (ORDER[la].search(a) and not NEG[lb].search(b)) or (ORDER[lb].search(b) and not NEG[la].search(a)): w.append('"Not" may be missing')
    return ". ".join(w) + ". Please check." if w else ""


def doubtful_code(text: str, known: set[str]) -> str:
    """'B-117' when the dictionary only has 'V-117': same digits, other letter. Letters are easily misheard."""
    for c in sorted(codes(text) - known):
        d = re.sub(r"\D", "", c); same = sorted(k for k in known if re.sub(r"\D", "", k) == d)
        if same: return f"Code may be {re.sub(r'(?<=[A-Z])(?=[0-9])', '-', same[0])}. Please check."
    return ""


def unclear(text: str, seconds: float) -> bool:
    """Empty text, one piece repeated many times, or far more text than a person can say."""
    t = re.sub(r"[\W_]+", "", text)
    if not t: return True
    if re.search(r"(.{1,12}?)\1{5,}", t): return True
    return len(t) > 40 and len(t) / max(seconds, .5) > 35
