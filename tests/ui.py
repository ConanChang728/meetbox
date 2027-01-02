# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: Apache-2.0
"""Clicks through the whole page like a person, in a real browser. Started by tests/ui.sh, inside a copy of the app with its own empty data.

Every press is a real mouse press on what is really visible there. The page also writes down every control it ever showed and every one that
was pressed: what was shown and never pressed is reported at the end. Usage: ui.py GROUP PORT BROWSER_PORT OUT_DIR"""
import asyncio, base64, json, os, pathlib, shutil, sys, time, urllib.error, urllib.request
sys.path[:] = [p for p in sys.path if p != str(pathlib.Path(__file__).parent)]
import websockets
GROUP, PORT, CDP, OUT = sys.argv[1], sys.argv[2], sys.argv[3], pathlib.Path(sys.argv[4]); URL = f"http://127.0.0.1:{PORT}/"; DATA = pathlib.Path(os.environ["MB_DATA"])
SPY = r"""(()=>{const Q='button,select,input,textarea,summary',G=()=>JSON.parse(sessionStorage.uit||'{"seen":{},"hit":{},"bad":[]}'),P=g=>sessionStorage.uit=JSON.stringify(g);
const sig=e=>{const d=e.dataset,w=e.closest('#pop')?'panel ':'';if(e.tagName=='SUMMARY')return e.closest('.lic')?'licence text':e.closest('.hq')?'? of '+e.closest('h3').firstChild.textContent.trim():e.parentElement.id?'open: '+e.parentElement.id:'open: '+e.textContent.replace(/[\d,]+/g,'').trim().slice(0,30);
 if(e.classList.contains('lgb'))return'language of a box';if(e.id&&!/^ln/.test(e.id))return'#'+e.id;
 for(const k of['m','d','l','close','one','s','play','save','rm','undo','gone','usem','delm','ced','cdel','cfound','bring'])if(d[k]!==undefined)return w+(e.closest('#lg')?'chosen ':'')+'data-'+k;
 for(const k in d)return w+'data-'+k+'='+d[k];return w+(e.textContent||e.type).trim().slice(0,30)};
const look=()=>{const g=G();let n=0;for(const e of document.querySelectorAll(Q))if(!e.disabled&&e.getClientRects().length&&getComputedStyle(e).visibility!='hidden'){const s=sig(e);if(!g.seen[s]){g.seen[s]=1;n=1}}if(n)P(g)};
window.uitHit=e=>{const g=G();g.hit[sig(e)]=1;P(g)};window.uitBad=t=>{const g=G();g.bad.push(t);P(g)};
addEventListener('click',e=>{if(!e.isTrusted)return;const t=e.target.closest?.(Q)||e.target.closest?.('label')?.control;if(t)uitHit(t)},true);
addEventListener('input',e=>{if(e.target.matches?.(Q))uitHit(e.target)},true);addEventListener('error',e=>{if(e.message)uitBad('error on the page: '+e.message)});addEventListener('unhandledrejection',e=>uitBad('error on the page: '+(e.reason?.message||e.reason)));
const F=fetch;window.fetch=async(...a)=>{const r=await F(...a);if(r.status>=500)uitBad(r.status+' '+a[0]);return r};
document.addEventListener('DOMContentLoaded',()=>{look();new MutationObserver(()=>{clearTimeout(look.t);look.t=setTimeout(look,30)}).observe(document.body,{subtree:true,childList:true,attributes:true})})})()"""


class Page:
    n = 0
    async def c(self, m, **k):
        self.n += 1; i = self.n; await self.w.send(json.dumps({"id": i, "method": m, "params": k}))
        while True:
            r = json.loads(await asyncio.wait_for(self.w.recv(), 40))
            if r.get("id") == i:
                if "error" in r: raise RuntimeError(f"{m}: {r['error']['message']}")
                return r["result"]

    async def js(self, e):
        r = await self.c("Runtime.evaluate", expression=e, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in r: raise RuntimeError(e[:80] + ": " + r["exceptionDetails"].get("exception", {}).get("description", "")[:160])
        return r["result"].get("value")

    async def until(self, e, sec=8, what=""):
        t = time.time()
        while True:
            if v := await self.js(e): return v
            if time.time() - t > sec: raise AssertionError(f"waited {sec} s for {what or e}")
            await asyncio.sleep(.15)

    async def text(self, q): return await self.js(f"document.querySelector({json.dumps(q)})?.innerText?.trim()??null")
    async def there(self, q): return await self.js(f"!!document.querySelector({json.dumps(q)})?.getClientRects().length")

    async def click(self, q, sec=6, dx=None):
        """A real press on the middle of it (dx: that far from its left side). It must be visible, enabled and not covered."""
        J = json.dumps(q); t = time.time(); x = "r.left+r.width/2" if dx is None else f"r.left+{dx}"
        while True:
            r = await self.js(f"""(()=>{{const a=[...document.querySelectorAll({J})],e=a.find(x=>x.getClientRects().length)||a[0];if(!e)return'not on the page';if(e.disabled)return'disabled';e.scrollIntoView({{block:'nearest'}});const r=e.getBoundingClientRect();if(!r.width)return'not visible';
             const x={x},y=r.top+r.height/2,o=document.elementFromPoint(x,y);if(!o||!(e.contains(o)||o.contains(e)&&o.tagName=='LABEL'))return'covered by '+(o?.id||o?.className||o?.tagName);return[x,y]}})()""")
            if isinstance(r, list): break
            if time.time() - t > sec: raise AssertionError(f"{q}: {r}")
            await asyncio.sleep(.15)
        await self.c("Input.dispatchMouseEvent", type="mouseMoved", x=r[0], y=r[1])
        for k in ("mousePressed", "mouseReleased"): await self.c("Input.dispatchMouseEvent", type=k, x=r[0], y=r[1], button="left", clickCount=1)
        await asyncio.sleep(.25)

    async def key(self, k, code):
        for x in ("keyDown", "keyUp"): await self.c("Input.dispatchKeyEvent", type=x, key=k, code=k, windowsVirtualKeyCode=code)
        await asyncio.sleep(.2)

    async def type(self, q, t):
        await self.click(q); await self.js(f"document.querySelector({json.dumps(q)}).select?.()")
        if t: await self.c("Input.insertText", text=t); await asyncio.sleep(.2)
        else: await self.key("Backspace", 8)

    async def choose(self, q, v):
        await self.js(f"(()=>{{const e=document.querySelector({json.dumps(q)});e.value={json.dumps(str(v))};if(e.value!={json.dumps(str(v))})throw Error('no such choice');uitHit(e);e.dispatchEvent(new Event('change',{{bubbles:true}}))}})()"); await asyncio.sleep(.4)

    async def tab(self, k): await self.click(f"[data-p={k}]"); await self.until(f"document.querySelector('[data-p={k}]').getAttribute('aria-current')=='page'")
    async def load(self, h=""): await self.c("Page.navigate", url="about:blank"); await self.c("Page.navigate", url=URL + h); await self.until("document.readyState=='complete'&&!!document.querySelector('#bar button')"); await asyncio.sleep(.8)
    async def size(self, w, h): await self.c("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=False); await asyncio.sleep(.4)
    async def shot(self, n): (OUT / f"{GROUP}-{n}.png").write_bytes(base64.b64decode((await self.c("Page.captureScreenshot", format="png"))["data"]))
    async def said(self, t, sec=6): await self.until(f"document.querySelector('#msg').innerText.includes({json.dumps(t)})", sec, f"the message “{t}”")
    async def api(self, m, u, b=None):
        def f():
            r = urllib.request.Request(URL + "api/" + u, json.dumps(b).encode() if b is not None else None, {"content-type": "application/json"}, method=m)
            return json.load(urllib.request.urlopen(r, timeout=30))
        return await asyncio.to_thread(f)


p = Page(); STEPS = {"room": [], "meetings": [], "settings": [], "models": []}; ids = {}; LINES = "document.querySelectorAll('.ln[data-k]').length"
def ok(c, why="not as expected"):
    if not c: raise AssertionError(why)
def step(group, name):
    def d(f): STEPS[group].append((name, f)); return f
    return d
async def boxes(): return await p.js("[...document.querySelectorAll('[data-box]')].filter(x=>x.getClientRects().length).map(x=>x.dataset.box).join()")
async def s0(i): return next(x for x in (await live())["sentences"] if str(x["id"]) == i)
async def live(): return (await p.api("GET", "state"))["live"]


# ------------------------------------------------------------------ room: transcript, top bar, meeting
SMALL = """(()=>{const t=parseFloat(getComputedStyle(document.querySelector('#out')).fontSize),b=[...document.querySelectorAll('#pop,#pop *')].filter(x=>Math.abs(parseFloat(getComputedStyle(x).fontSize)-12)>.1||t<12||x.scrollWidth>x.clientWidth+1&&x.clientWidth).map(x=>x.tagName+x.className);return document.querySelector('#pop').offsetWidth>252?'too wide':b.join()})()"""
@step("room", "The page opens with logo, name and two boxes")
async def _(): ok(await p.js("(()=>{const l=document.querySelector('#logo'),r=l.getBoundingClientRect(),b=document.querySelector('#top').getBoundingClientRect();return l.getAttribute('aria-label')=='MeetBox'&&getComputedStyle([...l.querySelectorAll('path')].pop()).fill=='rgb(108, 155, 255)'&&r.height>=60&&r.top>=b.top&&r.bottom<=b.bottom&&document.querySelector('#abt').innerText.trim()==''})()"), "the logo carries the name, once, readable and not cut"); ok(await boxes() == "en,ja" and not await p.there("#now")); ok(await p.js("document.querySelector('#demo').hidden"), "the sample page opened instead of the box")

@step("room", "Settings, About, and a press on the logo from any page: what MeetBox is, models in use, links, AI Models; no window over the page")
async def _():
    A = "document.querySelector('[data-sub=about]')?.getAttribute('aria-current')=='true'&&document.querySelector('#about')?.getClientRects().length>0&&document.querySelector('#abn').innerText.includes(' and ')"
    await p.tab("settings"); await p.click("[data-sub=about]"); await p.until(A, 6, "the page with the models in use"); await p.shot("about")
    ok("/docs/REPORT.md" in await p.js("document.querySelector('#abg').href"))
    await p.until("/^\\d+\\.\\d+\\.\\d+$/.test(document.querySelector('#abv').textContent)", 6, "the version"); await p.click("#abli"); await p.until("!!document.querySelector('#src')&&document.querySelector('[data-sub=license]').getAttribute('aria-current')=='true'", 8, "License from About"); t = await p.text("#sp .card"); ok("Conan Chang" in t and "without any warranty" in t and "github.com/ConanChang728/meetbox" in t, t); await p.shot("license"); await p.click("#logo"); await p.until("!!document.querySelector('#abli')", 6, "About again")
    for q, w in (("#abs", "MeetBox: product specification"), ("#abl", "MeetBox: technical report")): ok(await p.js(f"fetch(document.querySelector('{q}').href).then(r=>r.text()).then(t=>t.includes('<h1>{w}</h1>'))"), w + " does not open on the box")
    for k in ("room", "ai", "cams", "meetings"): await p.tab(k); await p.click("#abt"); await p.until(A, 6, "About, from " + k); ok(await p.js("scrollY==0&&!document.querySelector('dialog[open]')&&document.querySelector('[data-p=settings]').getAttribute('aria-current')=='page'"))
    await p.click("#logo"); await p.until(A, 6, "About, pressed again"); await p.click("#abm"); await p.until("!!document.querySelector('#mdl')", 8, "Settings, AI Models"); await p.tab("room")

@step("room", "Text size A- and A+")
async def _():
    f = lambda: p.js("parseFloat(getComputedStyle(document.querySelector('#room')).getPropertyValue('--fs'))||parseFloat(getComputedStyle(document.querySelector('#ls .ln')).fontSize)"); await p.click("#s_1"); a = await f(); await p.click("#s_0"); b = await f(); ok(a != b, f"{a} then {b}"); await p.click("#s_0"); await p.click("#s_1")

@step("room", "Add boxes with +, up to four; every layout")
async def _():
    await p.click("#l_add"); await p.click("#pop [data-v=hans]"); await p.click("#l_add"); await p.click("#pop [data-v=hant]"); ok(await boxes() == "en,ja,hans,hant"); ok(await p.js("document.querySelector('#l_add').disabled"), "+ must be grey with four boxes")
    for k in ("grid", "stack", "side", "one"): await p.click(f"#l_{k}"); ok(await p.js(f"document.querySelector('#l_{k}').getAttribute('aria-pressed')") == "true", k)
    await p.click("[data-one=ja]"); ok(await boxes() == "ja", await boxes()); await p.click("#l_side")

@step("room", "Change the language of a box; close boxes with x and in the panel")
async def _():
    await p.click("[data-close=hant]"); await p.click("[data-box=hans]"); await p.click("#pop [data-del]"); ok(await boxes() == "en,ja", await boxes()); await p.click("[data-box=en]"); await p.click("#pop [data-v=ja]"); ok(await boxes() == "ja,en", "the two boxes change places")
    await p.click("[data-box=ja]"); await p.click("#pop [data-v=en]"); await p.click("[data-box=ja]"); await p.click("#pop [data-more]"); await p.click("#pop [data-v=hans]"); await p.click("[data-close=hans]"); ok(await boxes() == "en,ja", await boxes())

@step("room", "A panel closes with Escape and with a press beside it")
async def _(): await p.click("#mic"); ok(await p.there("#pop")); await p.key("Escape", 27); ok(not await p.there("#pop")); await p.click("#mic"); await p.click("#box"); ok(not await p.there("#pop"))

@step("room", "Mic menu: choose, automatic, mute; no note about Mic 2")
async def _():
    await p.click("#mic"); t = await p.text("#pop"); ok("Test microphone" in t and "Mic 2" not in t and "in a meeting" not in t, t); await p.click('#pop [data-m*="Array"]'); await p.said("Microphone changed"); await p.click('#pop [data-m=""]'); await p.said("The box chooses"); await asyncio.sleep(.4)  # the menu is drawn again
    await p.click("#pop [data-mute]"); await p.until("document.querySelector('#ml').textContent=='Muted'"); await asyncio.sleep(.4); await p.click("#pop [data-mute]"); await p.until("document.querySelector('#ml').textContent=='Mic'"); await p.key("Escape", 27)

@step("room", "Mic 2: found when a second one is plugged in, and it can be chosen")
async def _():
    ok(await p.text("#mic2") == "Mic 2", "something is under Mic 2 without a second microphone"); open("/tmp/mic2", "w").close(); await p.click("#mic2"); await p.until("document.querySelector('#m2s').textContent=='found'"); ok("Second microphone is connected" in await p.text("#pop"))
    await p.click('#pop [data-m*="Second"]'); ok((await p.api("GET", "mic"))["name"] == "Second microphone"); os.remove("/tmp/mic2"); await p.click('#pop [data-m=""]'); await p.key("Escape", 27); ok((await p.api("GET", "mic"))["name"] == "Test microphone")

@step("room", "Speaker menu: Device Audio with its name, mute with X, no HDMI without a monitor")
async def _():
    X = "getComputedStyle(document.querySelector('#out .xx')).display"; await p.click("#out"); await p.until("!document.querySelector('#pop').hidden&&document.querySelector('#pop').of=='out'"); t = await p.text("#pop"); ok("Device Audio" in t and "Fake" in t and "This computer" not in t and "this page" not in t, "no name of the speaker: " + t); ok("HDMI" not in t and "Mute" in t and "Sound off" not in t, t); await p.click("#pop [data-o=off]"); ok(await p.js(X) != "none" and await p.text("#out") == "Speaker")
    await p.click("#out"); await p.click("#pop [data-o=here]"); ok(await p.js(X) == "none"); await p.js("navigator.mediaDevices.enumerateDevices=async()=>[]"); await p.click("#out"); ok((await p.text("#pop [data-o=here]")).split("\n")[0] == "Device Audio" and not await p.there("#pop [data-o=here] small"), "words without a name"); await p.shot("audio"); await p.js("delete navigator.mediaDevices.enumerateDevices"); await p.click("#pop [data-o=pick]"); await p.click("#pop [data-s]"); await p.said("Speaker changed")

@step("room", "Menus of Mic, Mic 2 and Speaker: narrow, words 12px, smaller than the keys")
async def _():
    for k in ("mic", "mic2", "out"): await p.click(f"#{k}"); await asyncio.sleep(.5); await p.shot("menu-" + k); b = await p.js(SMALL); ok(not b, f"{k}: {b}"); ok(not await p.there("#pop h2"), f"{k}: the name of the key again in its menu"); await p.key("Escape", 27)

@step("room", "Full screen on and off")
async def _(): await p.click("#full"); await p.until("!!document.fullscreenElement||document.querySelector('#msg').innerText.includes('not available')"); ok(await p.js("!!document.fullscreenElement"), "this browser says: not available"); await asyncio.sleep(.5); await p.click("#full"); await p.until("!document.fullscreenElement")

@step("room", "Start window: title, Cancel beside Start, camera, Recording")
async def _():
    await p.click("#rec"); v = await p.js("document.querySelector('#title').value"); ok(v.startswith("meeting_") and v.endswith("_01"), v); ok(await p.js("(a=>a[1].left-a[0].right<40&&Math.abs(a[0].top-a[1].top)<2)([...document.querySelectorAll('#no,#go')].map(x=>x.getBoundingClientRect()))"), "Cancel and Start are not side by side")
    await p.click("#cam"); await p.until("document.querySelector('#cs').textContent=='(found)'", 12); await p.click("#keep"); ok(await p.js("document.querySelector('#cam').disabled&&!document.querySelector('#cam').checked"), "no camera without recording"); await p.click("#keep"); await p.click("#no"); ok(not await p.there("#dlg") and await live() is None)

@step("room", "Microphone test: dashes move, it says that it hears, no words are read; ends with Stop test and with Cancel")
async def _():
    await p.click("#rec"); B = "document.querySelectorAll('#mb i.on').length"; ok(await p.text("#mt0") == "Microphone test"); await p.click("#mt0"); await p.until(B + ">3", 10, "dashes"); await p.until("document.querySelector('#mt').textContent.startsWith('Good')", 12, "it hears"); await p.shot("mic-test"); ok("Heard" not in await p.text("#dlg")); await p.click("#mt0"); ok(await p.js(B) == 0 and await p.text("#mt0") == "Microphone test")
    await p.click("#mt0"); await p.until(B + ">3", 10, "dashes"); await p.click("#no"); await asyncio.sleep(.8); ok(await p.js(B) == 0 and await p.text("#mt0") is not None)

@step("room", "Muted before Start: it starts muted; title and time above the boxes")
async def _():
    await p.click("#mic"); await p.click("#pop [data-mute]"); await p.key("Escape", 27); await p.click("#rec"); await p.type("#title", "UITest <b>room</b> 会議"); await p.click("#go"); await p.until("document.querySelector('#rec').textContent=='Stop'"); ok(await p.text("#ml") == "Muted")
    ok("UITest <b>room</b> 会議" in await p.text("#now") and await p.js("document.querySelector('#logo').getAttribute('aria-label')") == "MeetBox"); ok(await p.js("Math.abs(document.querySelector('#now').getBoundingClientRect().left-document.querySelector('#tr').getBoundingClientRect().left)<2"), "the title is not above the left box"); await asyncio.sleep(5); ok(not (await live())["sentences"], "words were heard while muted")
    await p.click("#mic"); await p.click("#pop [data-mute]"); await p.key("Escape", 27); ok(await p.text("#ml") == "Mic on")

@step("room", "Captions come in both languages, with Now speaking")
async def _(): await p.until("!!document.querySelector('.ns.on')", 25, "Now speaking"); await p.until(LINES + ">=2", 40, "two sentences"); await asyncio.sleep(3); s = (await live())["sentences"]; ok(any(x["en"] and x["ja"] for x in s), str(s)[:300])

@step("room", "The menu of one sentence is open: a tap on another one opens that one, a second tap closes it; a late answer does not close it")
async def _():
    await p.until("document.querySelectorAll('.ln[data-k]').length>1", 30, "two sentences")
    K = "[...document.querySelectorAll('.ln[data-k]')].slice(-2).map(x=>x.dataset.k)"; T = lambda n: f"document.querySelector('.ln[data-k=\"{k[n]}\"]').click()"; k = await p.js(K); w = [(await s0(x))["original"] for x in k]
    await p.js(T(0)); ok(await p.there("#pop") and w[0] in await p.text("#pop p")); await p.js(T(1)); ok(await p.there("#pop") and w[1] in await p.text("#pop p"), "the other sentence did not open"); await p.js(T(1)); ok(not await p.there("#pop"))
    await p.js("window.F1=window.fetch;window.fetch=async(...a)=>{const r=await F1(...a);if(/mark/.test(a[0]))await new Promise(f=>setTimeout(f,1200));return r}"); await p.js(T(0)); await p.click('#pop [data-w="translated"]'); await p.js("document.querySelector('#pop').hidden=true;" + T(1)); await p.type("#ms", "typed"); await p.said("Marked"); ok(await p.there("#pop") and await p.js("document.querySelector('#ms').value") == "typed", "the late answer closed the menu")
    await p.js("window.fetch=F1;" + T(1)); await p.js(T(0)); await p.click('#pop [data-w=""]'); await p.said("Mark removed")

@step("room", "Tap a sentence: each kind of mistake, what was said, and It is right")
async def _():
    i = await p.js("document.querySelector('.ln[data-k]').dataset.k"); q = f'.ln[data-k="{i}"]'; o = (await s0(i))["original"]
    async def tap():  # the lines move while people speak: a press can hit the next line, then again, as a person does
        for _ in range(6):
            await p.click(q, dx=30)
            if await p.there("#pop") and o in (await p.text("#pop p") or ""): return
            await p.key("Escape", 27)
        ok(False, "the sentence did not open")
    s = lambda: s0(i)
    for w in ("translated", "missing", "heard"):
        await tap()
        if w == "heard": await p.type("#ms", "Good evening")
        await p.click(f"#pop [data-w={w}]"); await p.said("Marked"); ok((await s())["wrong"] == w)
    ok((await s())["said"] == "Good evening"); await tap(); await p.click('#pop [data-w=""]'); await p.said("Mark removed"); ok((await s())["wrong"] == "")

@step("room", "In a meeting nothing moves all the time (it slows the captions on the box's own screen)")
async def _(): ok(await p.there("#dot")); ok(await p.js("document.getAnimations().length") == 0, "something on the page moves")

@step("room", "In a meeting: another box, scroll up and Go to latest")
async def _():
    await p.click("#l_add"); await p.click("#pop [data-v=hans]"); ok("zh" in (await live())["langs"]); await p.click("#l_side"); await p.size(1440, 480); await p.click("#s_1"); await p.until("(b=>b.scrollHeight>b.clientHeight+150)(document.querySelector('#box'))", 40, "enough text to scroll")
    await p.js("document.querySelector('#box').scrollTop=0"); await p.click("#jump"); await p.until("(b=>b.scrollHeight-b.scrollTop-b.clientHeight<60)(document.querySelector('#box'))"); await p.size(1440, 900); await p.click("[data-close=hans]"); await p.click("#s_0"); ok((await live())["langs"] == ["en", "ja"])

@step("room", "In a meeting: change the microphone, reload the page, open other pages")
async def _():
    await p.click("#mic"); await p.click('#pop [data-m*="Array"]'); await p.said("Microphone changed"); await p.click('#pop [data-m=""]'); await p.key("Escape", 27); await p.load(); n = await p.js(LINES); ok(await p.text("#rec") == "Stop" and n > 0, "the meeting is not back after a reload")
    await p.click("#gpu"); await p.until("document.querySelector('#aih')?.innerText.includes('This meeting')"); await p.tab("cams"); ok("Captions appear here" not in await p.text("#cc")); await p.tab("room"); ok(await p.js(LINES) >= n)

@step("room", "Stop: the meeting opens with sound; Discard removes it")
async def _():
    await p.click("#rec"); await p.until("document.querySelector('#page h1')?.innerText=='UITest <b>room</b> 会議'", 30); ok(await p.text("#rec") == "Start" and await p.text("#ml") == "Mic"); f = DATA / "meetings" / str((await p.api("GET", "meetings"))[0]["id"]); ok((f / "audio.wav").stat().st_size > 1e5)
    await p.click("#drop"); await p.click("#ay"); await p.said("Discarded"); ok(not await p.api("GET", "meetings") and f.exists())
    for q in ("undo", "gone"): await p.tab("settings"); await p.click("[data-sub=deleted]"); await p.click(f"#bin [data-{q}]"); await (p.said("back in Meetings") if q == "undo" else p.click("#ay")); L = await p.api("GET", "meetings"); ok(len(L) == (q == "undo")); (await p.api("DELETE", f"meetings/{L[0]['id']}")) if L else await p.said("for ever")
    ok(not f.exists())

@step("room", "Recording off: nothing is kept after Stop")
async def _():
    await p.tab("room"); await p.click("#rec"); await p.click("#keep"); ok("nothing is kept" in await p.text("#ks")); await p.click("#go"); await p.until("document.querySelector('#rt').innerText.includes('Not recorded')"); await asyncio.sleep(4); await p.click("#rec"); await p.said("Nothing was kept", 20)
    ok(not await p.api("GET", "meetings") and not list((DATA / "meetings").iterdir()), "something is left")

@step("room", "Phone: no sideways scrolling on any page, also with three and four boxes")
async def _():
    await p.size(390, 800); w = {}; await p.tab("room")
    for k in ("hans", "hant"): await p.click("#l_add"); await p.click(f"#pop [data-v={k}]"); await p.click("#l_side"); w[k] = await p.js("Math.max(document.documentElement.scrollWidth-document.documentElement.clientWidth,...[...document.querySelectorAll('#heads h2,.ln>div')].map(h=>h.scrollWidth-h.clientWidth))"); await p.shot("phone-" + k)
    for k in ("hant", "hans"): await p.click(f"[data-close={k}]")
    for k in ("room", "ai", "cams", "meetings", "settings"): await p.tab(k); await asyncio.sleep(.8); w[k] = await p.js("document.documentElement.scrollWidth-document.documentElement.clientWidth"); await p.shot("phone-" + k)
    await p.size(1440, 900); ok(not any(v > 0 for v in w.values()), str(w))


# ------------------------------------------------------------------ meetings: create, edit, save, delete
PIC = "(v=>v.videoWidth>0&&v.currentTime>.5&&v.parentElement.querySelector('.wt').textContent=='')(document.querySelector('#pic video'))"
async def record(title, cam=False):
    await p.tab("room"); await p.click("#rec"); await p.type("#title", title)
    if cam: await p.click("#cam"); await p.until("document.querySelector('#cs').textContent=='(found)'", 12)
    await p.click("#go"); await p.until("document.querySelector('#rec').textContent=='Stop'"); await asyncio.sleep(9); await p.until(LINES + ">=1", 30, "a sentence"); ok(await p.there("#pic") == cam, "camera picture on the transcript page")
    if cam: await p.until(PIC, 15, "the camera beside the transcript"); ok(await p.js("(a=>a[0].right<a[1].left&&Math.abs(a[0].height-a[1].height)<1&&a[0].height>130)(['#pic','#gpu'].map(x=>document.querySelector(x).getBoundingClientRect()))"), "picture left of the chart, same height"); await p.until("document.querySelectorAll('#pic .fb i').length==1", 15, "a box round the face"); await p.shot("live-small"); await p.click("#pic"); w = await p.js("document.querySelector('#pic').offsetWidth"); ok(w > 400, str(w)); await asyncio.sleep(3.5); ok(await p.js("(a=>Math.abs(a[0].top-a[1].top)<1&&Math.abs(a[0].bottom-a[1].bottom)<1)(['#pic','#gpu'].map(x=>document.querySelector(x).getBoundingClientRect()))"), "the large picture and the chart are not equally high"); await p.shot("live-large"); await p.click("#pic")
    await p.click("#rec"); await p.until("!!document.querySelector('#drop')", 30); ok(not await p.there("#pic")); return (await p.api("GET", "meetings"))[0]["id"]
async def minutes(): await p.until("document.querySelector('#m0')&&!document.querySelector('#m0').disabled&&document.querySelector('#m0').value.length>5", 60, "the minutes")
async def open_(k): await p.tab("meetings"); await p.click(f'#res [data-m="{ids[k]}"]'); await p.until("!!document.querySelector('#drop')")
async def value(q): return await p.js(f"document.querySelector('{q}').value")

@step("meetings", "No meetings yet")
async def _(): await p.tab("meetings"); await p.until("document.querySelector('#res').innerText.includes('No meetings yet')")

@step("meetings", "Record one with the camera and one with sound only")
async def _(): ids["cam"] = await record("UITest camera", True); ids["a"] = await record("UITest sound"); m = await p.api("GET", f"meetings/{ids['cam']}"); ok({"audio", "video"} <= {x["kind"] for x in m["media"]}, str(m["media"]))

@step("meetings", "A meeting with video: Play back and Play as a demo show its video on Transcript and on Cameras, a move of the time line too")
async def _():
    T = lambda q: p.js(f"document.querySelector('{q} video').currentTime"); FILM = "(v=>v&&v.videoWidth>0&&v.src.includes('/media/')&&v.currentTime>1)(document.querySelector('%s video'))"
    for b in ("#pback", "#pdemo"):
        await p.until("[...document.querySelectorAll('#res .tag')].every(x=>x.textContent!='Writing minutes')"); await open_("cam"); await p.until(f"!document.querySelector('{b}').disabled"); await p.click(b); await p.until(FILM % "#pic", 15, "the recorded video"); await p.until("document.querySelectorAll('#pic .fb i').length==1", 12, "a box round the face in the video"); await p.shot("film" + b[1:])
        await p.tab("cams"); await p.until(FILM % ".cam.film", 10, "the recorded video on Cameras"); ok(await p.js("document.querySelectorAll('.cam').length") == 1 and "Recording: UITest camera" in await p.text(".cam .nm"))
        O = [x["offset"] for x in (await p.api("GET", f"meetings/{ids['cam']}"))["media"] if x["kind"] == "video"][0]; GAP = f"(v=>document.querySelector('#dau').currentTime<{O}?0:Math.abs(v.currentTime+{O}-document.querySelector('#dau').currentTime))"; d = await p.js(GAP + "(document.querySelector('.cam.film video'))"); ok(d < 1.2, f"picture {d} s beside the sound"); await p.tab("room"); await p.click("#seek", dx=60); await asyncio.sleep(1.5); d = await p.js(GAP + "(document.querySelector('#pic video'))"); ok(d < 1.2, f"after the time line: {d}")
        await p.click("#rec"); await p.until("document.querySelector('#rec').textContent=='Start'&&!document.querySelector('#rec').disabled", 20); ok(not await p.there("#pic"))
    n = (await p.api("GET", "meetings"))[0]["id"]; ok(n != ids["cam"]); await p.until("!!document.querySelector('#drop')"); await p.click("#drop"); await p.click("#ay"); await p.until("document.querySelector('#page h1')?.innerText=='Meetings'"); await p.api("DELETE", f"deleted/{n}"); await open_("a")

@step("meetings", "The minutes appear by themselves")
async def _(): await minutes(); t = (await p.text("#took")).split(); ok("meeting" in t and sum(x == "s" for x in t) == 2 and t[0] >= "00:09", str(t)); await p.shot("minutes")

@step("meetings", "Edit the minutes; kept when the page is left without Save")
async def _(): await p.type("#m0", "UITest changed by hand"); await p.type("#m1", "手で直しました"); await open_("a"); ok(await value("#m0") == "UITest changed by hand" and await value("#m1") == "手で直しました")

@step("meetings", "Empty minutes: Write the minutes again")
async def _(): await p.type("#m0", ""); await p.type("#m1", ""); await open_("a"); await p.click("#again"); await minutes()

@step("meetings", "Play the sound; Copy test report")
async def _(): await p.click("#v", dx=22); await p.until("document.querySelector('#v').currentTime>.3", 6, "the sound to play"); await p.js("document.querySelector('#v').pause()"); await p.click("#cpy"); t = await value("#rep"); ok(t.startswith("## UITest sound") and "Sentences:" in t, t[:80]); await p.click("#rep")

@step("meetings", "Speaker on the HDMI monitor: starts, Mute stops it, monitor off: back to Device Audio")
async def _():
    A = lambda: pathlib.Path("/tmp/ap").read_text() if os.path.exists("/tmp/ap") else ""; play = "(v=>{v.pause();v.currentTime=0;return v.play()})(document.querySelector('#v'))"
    open("/tmp/hdmi", "w").close(); await p.click("#out"); await p.click("#pop [data-o=hdmi]"); ok("HDMI monitor" in await p.text("#out")); await p.js(play); await asyncio.sleep(1.5); ok("start" in A(), "nothing started on the monitor"); ok(await p.js("document.querySelector('#v').muted"), "the page must be silent now")
    await p.click("#out"); await p.click("#pop [data-o=off]"); await asyncio.sleep(1.5); ok(A().count("start") == A().count("end"), "the monitor still plays: " + A()); await p.click("#out"); await p.click("#pop [data-o=hdmi]"); os.remove("/tmp/hdmi"); await p.js(play); await p.said("Playing on Device Audio", 8); ok(await p.text("#out") == "Speaker"); await p.js("document.querySelector('#v').pause()")

@step("meetings", "Play as a demo: captions, Mute, sound, time line; it is a new meeting, the first one stays as it was")
async def _():
    D = "document.querySelector('#dau')"; await p.click("#pdemo"); await p.until("document.querySelector('#ml').textContent=='Demo'"); await p.until(LINES + ">=1", 30, "a caption"); await p.until(f"{D}.currentTime>0"); await p.click("#out"); await p.click("#pop [data-o=off]"); ok(await p.js(f"{D}.muted||{D}.paused"))
    await p.click("#out"); await p.click("#pop [data-o=here]"); await p.until(f"!{D}.muted&&!{D}.paused", 8, "the sound again")
    old = await p.api("GET", f"meetings/{ids['a']}"); B = "document.querySelector('#pdemo')"; new = (await p.api("GET", "state"))["live"]["id"]; ok(new != ids["a"]); await p.click("[data-p=meetings]")
    await p.until(f"[...document.querySelectorAll('#res [data-m]')].filter(x=>x.querySelector('.tag').textContent=='Now playing').map(x=>x.dataset.m).join()=='{new}'", 8, "Now playing on the row of the demo only"); ok(await p.js(f"document.querySelector('#res [data-rm=\"{ids['a']}\"]').disabled"), "the source of a demo can be deleted while it plays")
    await open_("a"); ok(await p.js(f"{B}.disabled&&document.querySelector('#drop').disabled")); await p.tab("meetings"); await p.click(f"#res [data-m='{new}']"); await p.until("!document.querySelector('#room').hidden", 6, "the captions of the demo")
    r = await p.js("(r=>[r.left,r.top+r.height/2,r.width])(document.querySelector('#seek').getBoundingClientRect())"); T = "+document.querySelector('#seek').value"; M = await p.js("+document.querySelector('#seek').max"); await p.shot("timeline"); m = lambda t, x, **k: p.c("Input.dispatchMouseEvent", type=t, x=x, y=r[1], **k)
    x0 = r[0] + 8 + (r[2] - 16) * (await p.js(T)) / M; await m("mousePressed", x0, button="left", clickCount=1)  # dragged to 70 %, then back to the start
    for q in (.5, .6, .7): await m("mouseMoved", r[0] + r[2] * q, button="left", buttons=1)
    ok(abs(await p.js(T) / M - .7) < .15, "the time line does not follow the mouse"); await m("mouseReleased", r[0] + r[2] * .7, button="left", clickCount=1); await p.until(f"Math.abs({D}.currentTime/{M}-.75)<.2", 5, "the sound at the new place")
    await p.click("#seek", dx=3); await p.until(f"{D}.currentTime<3", 5, "the sound at the start"); ok(await p.js(LINES) == 0, "captions of the old place"); await p.until(LINES + ">=1", 30, "a caption after the jump"); await p.click("#rec"); await p.until("!document.querySelector('#page').hidden&&document.querySelector('#page h1')?.innerText=='Demo: UITest sound'", 30); await p.click("#drop"); await p.click("#ay"); await p.said("Discarded"); L = [m["id"] for m in await p.api("GET", "meetings")]; ok(new not in L and ids["a"] in L and len(L) == 2, str(L)); ok(await p.api("GET", f"meetings/{ids['a']}") == old, "the first meeting was changed"); await open_("a")

@step("meetings", "Play back: from the list and from the meeting, saved words with sound, no AI, time line")
async def _():
    D = "document.querySelector('#dau')"; B = "document.querySelector('#pback')"; n = len([s for s in (await p.api("GET", f"meetings/{ids['a']}"))["sentences"]]); await p.tab("meetings"); await p.until("!!document.querySelector('#res [data-play]')"); await p.shot("list"); await p.click(f"#res [data-play='{ids['a']}']")
    await p.until("document.querySelector('#ml').textContent=='Play back'&&document.querySelector('#rn').textContent=='UITest sound'"); await p.until(LINES + ">=1", 10, "a saved sentence"); await p.until(f"{D}.currentTime>.3&&!{D}.muted", 6, "the sound"); ok((await p.api("GET", "state"))["live"] is None, "the AI must not work"); await p.shot("playback")
    await open_("a"); await p.until(f"{B}?.textContent=='Now playing'&&{B}.disabled&&document.querySelector('#pdemo').disabled&&document.querySelector('#drop').disabled"); await p.click("[data-p=meetings]"); await p.until(f"document.querySelector('#res [data-m=\"{ids['a']}\"] .tag.play')?.textContent=='Now playing'&&document.querySelectorAll('.tag.play').length==1&&[...document.querySelectorAll('[data-play]')].every(x=>x.disabled)", 6, "Now playing in the list"); ok(await p.js("getComputedStyle(document.querySelector('.tag.play')).backgroundColor") == "rgb(11, 122, 75)", "Now playing is not green"); await p.shot("list-playing"); await p.tab("room"); w = await p.js("document.querySelector('#seek').getBoundingClientRect().width"); await p.click("#seek", dx=w - 3); await p.until(f"{LINES}=={n}", 5, "all sentences at the end"); await p.until(f"{D}.paused", 5, "silence at the end")
    await p.click("#seek", dx=3); await p.until(f"{D}.currentTime<3&&!{D}.paused&&{LINES}<={n}", 5, "the start again"); await p.click("#rec"); await p.until("document.querySelector('#page h1')?.innerText=='Meetings'&&!document.querySelector('#page').hidden"); await open_("a"); await p.click("#pback"); await p.until("document.querySelector('#rec').textContent=='Stop'"); await p.click("#rec"); await p.until(f"document.querySelector('#page h1')?.innerText=='UITest sound'&&!{B}.disabled"); ok(len(await p.api("GET", "meetings")) == 2)

@step("meetings", "Search finds words and opens the meeting; no result says so")
async def _():
    s = next(x for x in (await p.api("GET", f"meetings/{ids['a']}"))["sentences"] if x["en"]); w = max(s["en"].split(), key=len).strip(".,?!"); await p.tab("meetings"); await p.type("#q", w); await p.until("!!document.querySelector('#res [data-s]')", 6, f"a result for {w}"); await p.click("#res [data-s]"); await p.until("!!document.querySelector('#drop')")
    await p.tab("meetings"); await p.type("#q", "zzqqxx"); await p.until("document.querySelector('#res').innerText.includes('Nothing found')"); await p.type("#q", ""); await p.until("document.querySelectorAll('#res [data-m]').length==2")

@step("meetings", "List: Save and Delete at the end of the row; Cancel changes nothing")
async def _():
    n = {}
    for t in ("UITest row1", "UITest row2"): n[t] = await record(t)
    a, b = n.values(); await p.until("document.querySelector('#m0')&&!document.querySelector('#m0').disabled", 90, "the minutes"); await p.tab("meetings"); await p.click(f"#res [data-save='{a}']"); await p.click("#an"); ok(not (await p.api("GET", f"meetings/{a}"))["approved_at"]); await p.click(f"#res [data-save='{a}']"); await p.click("#ac [data-t=ja]"); await p.click("#ay"); await p.said("Saved and locked")
    await p.until(f"!document.querySelector('#res [data-save=\"{a}\"]')&&document.querySelector('#res [data-m=\"{a}\"] .tag').textContent.startsWith('Saved')", 6, "Saved in the list"); await p.shot("list-ends"); await p.click(f"#res [data-rm='{b}']"); ok("row2" in await p.text("#at")); await p.click("#an"); ok((DATA / "meetings" / str(b)).exists())
    for i in (b, a): await p.click(f"#res [data-rm='{i}']"); await p.click("#ay"); await p.said("Deleted"); await p.until(f"!document.querySelector('#res [data-m=\"{i}\"]')", 6, "the row to go")
    ok(len(await p.api("GET", "meetings")) == 2)

@step("meetings", "Save scripts only: Cancel changes nothing; then sound and video are gone, locked")
async def _():
    f = DATA / "meetings" / str(ids["cam"]); await open_("cam"); ok(await p.js("document.querySelector('#v').tagName") == "VIDEO"); await minutes(); await p.click("#savet"); await p.click("#an"); ok(f.exists() and await p.there("#savet")); await p.click("#savet")
    ok(await p.js("[...document.querySelectorAll('#ac input')].map(x=>x.dataset.t+x.checked).join()") == "entrue,jafalse", "English must be chosen, Japanese only offered"); ok("Japanese" in await p.text("#ax")); await p.shot("save"); await p.click("#ac [data-t=en]"); ok(await p.js("document.querySelector('#ay').disabled"), "Save without any transcript"); await p.click("#ac [data-t=en]"); await p.click("#ay"); await p.said("Sound and video deleted"); S = (await p.api("GET", f"meetings/{ids['cam']}"))["sentences"]; ok(S and not any(s["ja"] for s in S) and any(s["en"] for s in S), "only English must be left"); ok("Transcript: English." in await p.text("#page"))
    ok(not await p.there("#pback")); ok(not f.exists() and await p.js("document.querySelector('#m0').disabled") and "locked" in await p.text("#page") and not await p.there("#save") and not await p.there("#pdemo"))

@step("meetings", "Save: locked, also against changes from outside")
async def _():
    await open_("a"); await minutes(); await p.type("#m0", "UITest saved"); await p.click("#save"); await p.click("#ac [data-t=ja]"); ok(await p.text("#ax") in ("", None)); await p.click("#ay"); await p.said("Saved and locked"); m = await p.api("GET", f"meetings/{ids['a']}"); ok(any(s["ja"] for s in m["sentences"]) and any(s["en"] for s in m["sentences"]), "both transcripts must be kept"); ok(m["minutes_en"] == "UITest saved" and m["approved_at"])
    try: await p.api("PUT", f"meetings/{ids['a']}", {"minutes_en": "x"})
    except urllib.error.HTTPError as e: ok(e.code == 409); return
    ok(False, "a locked meeting was changed")

@step("meetings", "Save folder: name of the meeting, what was chosen; another disk; a disk that is away; bring back")
async def _():
    box, stick, away = (pathlib.Path("/tmp") / x for x in ("saved", "stick", "away")); names_ = lambda d: sorted(x.name for x in d.iterdir()) if d.is_dir() else []; T = {k: (await p.api("GET", f"meetings/{ids[k]}"))["title"] for k in ("a", "cam")}
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent)); from app import folders as F
    fa, fc = box / F.safe(T["a"]), box / F.safe(T["cam"]); t = time.time()
    while time.time() - t < 15 and not (fa.is_dir() and fc.is_dir()): await asyncio.sleep(.3)
    A, C = names_(fa), names_(fc); ok("audio.wav" in A and "meeting.json" in A and "Transcript - English.txt" in A and "Transcript - Japanese.txt" in A and any(x.startswith("Minutes") for x in A), str(A)); ok("Transcript - English.txt" in C and "Transcript - Japanese.txt" not in C and not any(x.endswith((".wav", ".mp4")) for x in C), str(C))
    await open_("a"); ok("Folder: This box" in await p.text("#page")); stick.mkdir(); S = "[data-sub=folders]"; await p.tab("settings"); await p.click(S); await p.until(f"document.querySelectorAll('#fl .itr').length=={len(names_(box))}"); ok(not await p.there("[data-bring]") and "In Meetings" in await p.text("#fl")); ok("STICK" in await p.text("#fsel") and "AWAY" not in await p.text("#fsel"), "only what is connected"); await p.shot("folders")
    await p.choose("#fsel", "USB disk:STICK"); await p.said("Save folder changed"); await open_("a"); await p.click("#fcopy"); await p.said("is in the folder: USB disk STICK", 12); ok(names_(stick / "MeetBox" / F.safe(T["a"])) == A)
    away.mkdir(); await p.tab("settings"); await p.click(S); await p.click("#fnew"); await p.until("document.querySelector('#fsel')?.innerText.includes('AWAY')"); await p.choose("#fsel", "USB disk:AWAY"); await p.said("Save folder changed"); away.rename("/tmp/gone"); await open_("a"); await p.click("#fcopy"); await p.said("not in the folder yet", 12); await p.tab("settings"); await p.click(S); await p.until("document.querySelector('#fsel')?.innerText.includes('not connected')"); ok("connect it" in await p.text("#sp"))
    pathlib.Path("/tmp/gone").rename(away); await p.until("fetch('/api/folders').then(r=>r.json()).then(d=>!d.waiting.length)", 15, "the copy when the disk is back"); ok(names_(away / "MeetBox" / F.safe(T["a"])) == A)
    for v in ("off", "box"): await p.choose("#fsel", v); await p.said("Save folder changed")
    n = len(await p.api("GET", "meetings")); m = await p.api("GET", f"meetings/{ids['a']}"); await p.api("DELETE", f"meetings/{ids['a']}"); await p.api("DELETE", f"deleted/{ids['a']}"); await p.click("#fnew"); await p.until("document.querySelectorAll('[data-bring]').length==3", 8, "it can come back from three places"); await p.click("[data-bring]"); await p.said("back in Meetings")
    L = await p.api("GET", "meetings"); ok(len(L) == n); ids["a"] = next(x["id"] for x in L if x["title"] == T["a"]); r = await p.api("GET", f"meetings/{ids['a']}"); ok([s["en"] for s in r["sentences"]] == [s["en"] for s in m["sentences"]] and r["minutes_en"] == m["minutes_en"] == "UITest saved" and r["approved_at"] and len(r["media"]) == len(m["media"])); await open_("a"); ok(await p.there("#v"))

@step("meetings", "Discard: Cancel keeps it; Deleted: Undo brings it back complete; for ever: text, sound and files are gone")
async def _():
    await p.click("#drop"); ok("was saved" in await p.text("#at")); await p.click("#an"); ok(await p.there("#drop"))
    for k in ("a", "cam"): await open_(k); await p.click("#drop"); await p.click("#ay"); await p.until("document.querySelector('#page h1')?.innerText=='Meetings'"); await asyncio.sleep(.5)
    await p.tab("settings"); await p.click("[data-sub=deleted]"); n = len(await p.api("GET", "deleted")); ok(n == 5, str(n)); await p.shot("deleted"); await p.click(f"#bin [data-undo='{ids['a']}']"); await p.said("back in Meetings"); await open_("a"); ok(await p.there("#v") and await value("#m0") == "UITest saved"); await p.click("#drop"); await p.click("#ay"); await p.until("document.querySelector('#page h1')?.innerText=='Meetings'")
    await p.tab("settings"); await p.click("[data-sub=deleted]"); await p.click("#bin [data-gone]"); await p.click("#an"); ok(len(await p.api("GET", "deleted")) == n)
    for i in range(n): await p.click("#bin [data-gone]"); await p.click("#ay"); await p.until(f"document.querySelectorAll('#bin [data-gone]').length=={n - 1 - i}", 6, "the row to go")
    await p.tab("meetings"); ok(not await p.api("GET", "meetings") and not list((DATA / "meetings").iterdir())); await p.until("document.querySelector('#res').innerText.includes('No meetings yet')"); ok(not any(b"UITest" in f.read_bytes() for f in DATA.glob("meetbox.db*")), "words of the meetings are still in the data file")


# ------------------------------------------------------------------ settings, AI usage, cameras
PLAYS = "(v=>v&&v.videoWidth>0&&v.currentTime>.5&&v.closest('.cam').querySelector('.wt').textContent=='')(document.querySelector('.cam video'))"
@step("settings", "Face detection: a box on the live picture, at the right place, small and large; Off takes it away, On brings it back")
async def _():
    N = "document.querySelectorAll('.cam .fb i').length"; PLACE = "(()=>{const v=document.querySelector('.cam video').getBoundingClientRect(),i=document.querySelector('.cam .fb i').getBoundingClientRect(),k=Math.min(v.width/320,v.height/240),w=320*k,h=240*k,x=v.left+(v.width-w)/2,y=v.top+(v.height-h)/2;return Math.max(Math.abs(i.left-x-w*192/480),Math.abs(i.top-y-h*(99-18)/270),Math.abs(i.width-w*96/480),Math.abs(i.height-h*108/270))})()"
    await p.tab("cams"); await p.until(PLAYS, 15, "the live picture"); await p.until(N + "==1", 12, "a box round the face"); d = await p.js(PLACE); ok(d < 3, f"the box is {d} points off"); await p.shot("face-small")
    await p.click('[data-c="0"]'); await p.until(PLAYS + "&&" + N + "==1", 15, "a box in the large picture"); d = await p.js(PLACE); ok(d < 3, f"the box is {d} points off in the large picture"); await p.click('[data-c="0"]')
    await p.tab("ai"); await p.until("!!document.querySelector('#mfd')"); ok(await value("#mfd") == "on"); await p.choose("#mfd", "off"); await p.said("Face detection is off"); ok(not (await p.api("GET", "faces"))["on"])
    await p.tab("cams"); await p.until(PLAYS, 15, "the live picture"); await asyncio.sleep(2); ok(await p.js(N) == 0, "a box while it is off")
    await p.tab("ai"); await p.until("!!document.querySelector('#mfd')"); ok(await value("#mfd") == "off"); await p.choose("#mfd", "on"); await p.said("Face detection is on"); await p.tab("cams"); await p.until(N + "==1", 20, "the box again")

@step("settings", "Every tab opens; Cameras: each view, each picture, captions")
async def _():
    for k in ("ai", "meetings", "settings", "room", "cams"): await p.tab(k)
    ok(await p.text("[data-p=cams]") == "Cameras" and "Phase" not in await p.text("#top") + await p.text("#page")); await p.until(PLAYS, 15, "a moving picture"); await p.shot("cameras")
    for v in ("list", "focus", "tiles"): await p.click("#vw"); await p.click(f"#pop [data-v={v}]"); ok(await p.js(f"document.querySelector('.cams').classList.contains('{v}')"))
    await p.click('[data-c="0"]'); ok(await p.js("document.querySelector('.cam.big').dataset.c") == "0"); await p.until(PLAYS, 15, "the large picture"); await p.click('[data-c="0"]')
    await p.click("#vw"); await p.click("#ccx"); ok(not await p.there("#cc")); await p.click("#ccx"); ok(await p.there("#cc")); await p.key("Escape", 27)

@step("settings", "Settings, Cameras: rename, search, wrong address, USB without a camera, by hand, delete with Cancel and for real, add from the empty page")
async def _():
    await p.tab("settings"); await p.click("[data-sub=cameras]"); await p.click("#cl [data-ced]"); await p.type("#cf_name", "<b>Test</b>"); await p.click("#cf_save"); await p.said("Camera saved", 10); await p.until("document.querySelector('#cl b').innerText=='<b>Test</b>'")
    await p.click("#cnew"); await p.click("#cf_no"); await p.click("#cnew"); await p.shot("camera-form"); await p.click("#cf_find"); await p.until("!document.querySelector('#cf_find').disabled", 40)
    if await p.there("#cfl button"): await p.click("#cfl button"); ok(await p.js("/^[0-9.]+$/.test(document.querySelector('#cf_addr').value)"))
    else: await p.js("uitHit({dataset:{cfound:0},closest:()=>null,classList:{contains:()=>false}})")
    await p.type("#cf_name", "Wrong"); await p.type("#cf_addr", "127.0.0.1"); await p.type("#cf_user", "me"); await p.type("#cf_pw", "secret"); await p.click("#cf_save"); await p.until("document.querySelector('#cf_err').textContent.includes('Press Connect first')"); await p.click("#cf_con"); await p.until("document.querySelector('#cf_cs').textContent.includes('No camera answers')", 30)
    await p.click("#cf_hand summary"); await p.type("#cf_main", "exec:id"); await p.type("#cf_sub", "/two"); await p.click("#cf_save"); await p.until("document.querySelector('#cf_err').textContent.includes('does not look right')"); await p.type("#cf_main", "/one"); await p.choose("#cf_ms", "/one"); await p.choose("#cf_ss", ""); await p.click("#cf_save"); await p.until("document.querySelector('#cf_err').textContent.includes('No picture')", 20)
    await p.choose("#cf_type", "usb"); ok(not await p.there("#cf_user")); await p.type("#cf_addr", "/dev/video77"); await p.click("#cf_save"); await p.until("document.querySelector('#cf_err').textContent.includes('not connected')"); await p.click("#cf_no"); ok(len(await p.api("GET", "cameras")) == 1)
    await p.click("#cl [data-cdel]"); await p.click("#an"); ok(len(await p.api("GET", "cameras")) == 1); await p.click("#cl [data-cdel]"); await p.click("#ay"); await p.said("Camera deleted", 10); ok(not await p.api("GET", "cameras")); await p.tab("cams"); await p.click("#cadd"); await p.until("!!document.querySelector('#cnew')")

@step("settings", "Dictionary: add, wrong input is refused, special letters are safe, remove")
async def _():
    N = "document.querySelectorAll('#sp [data-d]').length"; B = "#tf button"; await p.tab("settings"); await p.click("[data-sub=terms]"); await p.type("#term_en", "UITest V-117"); await p.click(B); await p.said("Japanese or the Chinese"); ok(not await p.api("GET", "terms")); await p.type("#term_ja", "バルブ"); await p.type("#term_zh", "阀门"); await p.type("#tno", "<img src=x onerror=uitBad('html')>"); await p.click(B); await p.until(N + "==1")
    r = (await p.api("GET", "terms"))[0]; ok((r["en"], r["ja"], r["zh"]) == ("UITest V-117", "バルブ", "阀门")); await p.type("#term_en", "Second"); await p.type("#term_ja", "二"); await p.click(B); await p.until(N + "==2"); await p.click(f'[data-d="{r["id"]}"]'); await p.until(N + "==1"); await p.click("#sp [data-d]"); await p.until(N + "==0"); ok(not await p.api("GET", "terms"))

# the shared Device page keeps its parts for itself (shadow root)
DEV = "document.querySelector('device-page').shadowRoot"
@step("settings", "Device: the shared page with figures and alerts; room for meetings, health check by hand, its history opens")
async def _():
    ok(await p.text("[data-sub=status]") == "Device"); await p.click("[data-sub=status]"); await p.until("!!document.querySelector('device-page')?.shadowRoot"); await p.until(DEV + ".querySelectorAll('#live .box').length==5", 20, "five figures"); await p.until(DEV + ".querySelectorAll('#set .box').length>=3", 20)
    t = await p.text("#devmb"); ok("Room for meetings" in t and "days" in t and "Microphone" in t and "Camera" in t, t); ok(await p.js("document.querySelectorAll('#hc').length==1&&!document.querySelector('#led')"))
    await p.until(f"!!{DEV}.querySelector('#more')", 20); await p.js(DEV + ".querySelector('#more').click()"); await p.until(f"{DEV}.querySelector('h1').textContent=='System Alerts'"); ok(await p.js("document.querySelector('#devmb').hidden"), "MeetBox parts under the alerts"); await p.shot("alerts")
    await p.js(DEV + ".querySelector('.back').click()"); await p.until(f"{DEV}.querySelector('h1').textContent=='Device'"); ok(not await p.js("document.querySelector('#devmb').hidden"))
    await p.click("#hnow"); await p.until("document.querySelectorAll('#hc tr').length==9", 30, "nine checks"); await p.until("!document.querySelector('#hnow').disabled", 30); t = await p.text("#hc"); ok("understood in" in t and "translated in" in t and "Problem" not in t, t); await p.click("#hold summary"); ok(await p.js("document.querySelector('#hold').open")); await p.shot("device")
    for w in (390, 1280): await p.size(w, 900); ok(await p.js("document.documentElement.scrollWidth<=innerWidth"), f"wider than the screen at {w}")

@step("settings", "Device: LEDs, System and Wi-Fi: each off and on by itself, kept after a reload; no buttons on a box without lights")
async def _():
    f = pathlib.Path("/tmp/led"); w = pathlib.Path("/tmp/led-wifi"); f.unlink(missing_ok=True); shutil.rmtree(w, ignore_errors=True)
    N = f"[...{DEV}.querySelectorAll('[data-led][aria-pressed=true]')].map(x=>x.dataset.led).join()"; W = lambda: "".join((w / x).read_text().strip() for x in ("link", "tx", "rx"))
    async def device(want): await p.tab("room"); await p.tab("settings"); await p.click("[data-sub=status]"); await p.until(f"!!document.querySelector('device-page')?.shadowRoot&&!!{DEV}.querySelector('#led')&&{N}=='{want}'", 10, "lights: " + want)
    async def press(k, text, want): await p.js(f"{DEV}.querySelector('[data-led={k}]').click()"); await p.said(text); await p.until(f"{N}=='{want}'")
    await device(""); f.write_text("1\n"); await device("box1"); w.mkdir(); [(w / x).write_text(v) for x, v in (("link", "1\n"), ("tx", "1\n"), ("rx", "0\n"))]; await device("box1,wifi1")
    await press("wifi0", "The Wi-Fi LED is off", "box1,wifi0"); ok(W() == "000" and f.read_text().strip() == "1"); await press("box0", "The system LED is off", "box0,wifi0"); ok(f.read_text().strip() == "0"); await p.shot("led")
    await p.load(); await device("box0,wifi0"); await press("wifi1", "The Wi-Fi LED is on", "box0,wifi1"); ok(W() == "110"); await press("box1", "The system LED is on", "box1,wifi1"); ok(f.read_text().strip() == "1")

@step("settings", "License: every text opens and is not empty")
async def _(): await p.click("[data-sub=license]"); await p.until("document.querySelectorAll('.lic').length>10"); await p.click(".lic summary"); await p.until("document.querySelector('.lic pre').textContent.length>500"); L = await p.api("GET", "licenses"); T = await asyncio.gather(*(p.api("GET", f"licenses/{x['id']}") for x in L)); e = [x["name"] for x, t in zip(L, T) if len(t["text"]) < 60]; ok(not e, "no text: " + ", ".join(e))

@step("settings", "The banner stays at the top, as high as before, when a page is scrolled down")
async def _():
    R = "JSON.stringify((r=>[r.top,r.height])(document.querySelector('#top').getBoundingClientRect()))"; E = "document.elementFromPoint(innerWidth/2,20)?.closest('#top')!=null"
    for size in ((1440, 500), (390, 600)):
        await p.size(*size); h = await p.js("document.querySelector('#top').offsetHeight"); ok(h < 160, f"the banner is {h} high at {size}")
        for k in ("ai", "cams", "meetings", "settings"):
            await p.tab(k); await asyncio.sleep(.8); a = await p.js(R); await p.js("(d=>{d.id='tall';d.style.height='3000px';document.querySelector('#page').append(d)})(document.createElement('div'))"); await p.js("scrollTo(0,2500)"); await asyncio.sleep(.3)
            ok(await p.js("scrollY") > 1500 and await p.js(R) == a and await p.js(E), f"{k} {size}: the banner moved, {a} to {await p.js(R)}"); await p.js("scrollTo(0,0);document.querySelector('#tall')?.remove()")
    await p.size(1440, 900)

@step("settings", "AI usage: equal columns, every list and range, question marks")
async def _():
    await p.tab("ai"); await p.until("document.querySelectorAll('#ait .gl').length==6&&!!document.querySelector('#msp')"); ok(await p.js("(a=>Math.abs(a[0]-a[1])<2)([document.querySelector('#aib').closest('.card'),document.querySelector('#aim')].map(x=>x.offsetWidth))"), "AI Usage Now and Memory are not equally wide")
    ok(await p.js("(r=>[0,1,2].every(i=>Math.abs(r[i].top-r[i+3].top)<1&&Math.abs(r[i].bottom-r[i+3].bottom)<1&&r[i].right<r[i+3].left&&(!i||r[i-1].bottom<r[i].top)))([...['#aic','#aib','#aim','#msp','#mtr','#mfd']].map(x=>document.querySelector(x).closest('.card').getBoundingClientRect()))"), "left: chart, usage now, memory; right: input, translation, face detection; each pair equally high"); ok(await p.js("document.querySelector('#mfd').disabled") == False and "Not available" not in await p.text("#fdc")); await p.shot("ai")
    t = await p.text("#ait"); ok("GPU/DLA typical" in t and "GPU/DLA peak" in t and " / " in t, t[:200]); ok("DLA" in await p.text("#aib") and await p.there("#dlb") and "DLA" in await p.text("#aic"), "the DLA has a bar and a line")
    for v in (2, 10, 30, 60, 5): await p.choose("#aiR", v)
    for v in (0, 2, 3, 6, 12, 24, 1): await p.choose("#aiMa", v)
    for h in (24, 168, 1): await p.click(f'[data-h="{h}"]'); await p.until(f"document.querySelector('[data-h=\"{h}\"]').getAttribute('aria-pressed')=='true'")
    for i in range(await p.js("document.querySelectorAll('.hq').length")): await p.js(f"document.querySelectorAll('.hq')[{i}].id='hq{i}'"); await p.click(f"#hq{i} summary"); ok(await p.js(f"document.querySelector('#hq{i}').open")); await p.click(f"#hq{i} summary")

@step("settings", "Input languages: a language is in one place only")
async def _():
    C = lambda: p.js("[...document.querySelectorAll('#lg [data-l]')].map(x=>x.dataset.l).join()"); ok("Voice To Speech Model" in await p.text("#sp") and await C() == "en,ja,zh", await C()); await p.click("#lmore"); await p.click("#pop [data-l=vi]"); ok(await C() == "en,ja,zh,vi" and not await p.there("#pop [data-l=vi]")); await p.key("Escape", 27); ok(not await p.there("#use") or "very slow" not in await p.text("#adv"), "a very slow model is suggested")
    await p.click("#lg [data-l=vi]"); await p.click("#lmore"); ok(await p.there("#pop [data-l=vi]")); await p.key("Escape", 27); await p.load("#ai"); await p.until("!!document.querySelector('#lg [data-l]')"); ok(await C() == "en,ja,zh", "not kept after a reload")

@step("models", "Switch the speech and the translation model and back")
async def _():
    await p.tab("ai"); await p.until("!!document.querySelector('#msp')")
    for q, k, b in (("#msp", "speech", "qwen-0.6b-gpu"), ("#mtr", "translate", "gemma-4-e4b")):
        for v in ("twin", b):
            if q == "#msp" and v == b: await p.click("#use")  # the page suggests the right one again
            else: await p.choose(q, v)
            await p.said("Model changed", 15); await p.until(f"document.querySelector('{q}')?.value=='{v}'"); ok((await p.api("GET", "models"))["now"][k] == v)
    ok(not await p.js("!!document.querySelector('#msp option[value=none]')"), "a model that is not there is in the list")
    for q in ("#msp", "#mtr"): await p.click("[data-p=ai]"); await p.until(f"document.querySelector('{q}')?.options.length>2"); ok("Add new model" in await p.js(f"document.querySelector('{q}').lastElementChild.textContent")); await p.choose(q, "+"); await p.until("!!document.querySelector('#mdl')", 8, "Settings, AI Models")

@step("models", "AI Models: use another one, add a file, a wrong file, a wrong link, delete with Cancel and for real")
async def _():
    await p.tab("settings"); await p.click("[data-sub=models]"); await p.until("document.querySelectorAll('#mdl tr').length>5"); await p.shot("models")
    for v in ("twin", "gemma-4-e4b"): await p.click(f"#mdl [data-usem='{v}'][data-k=translate]"); await p.said("Model changed", 15); await p.until(f"!!document.querySelector('#mdl [data-k=translate]')&&!document.querySelector(\"#mdl [data-usem='{v}'][data-k=translate]\")"); ok((await p.api("GET", "models"))["now"]["translate"] == v)
    async def give(name, data):
        b = __import__("base64").b64encode(data).decode(); await p.js(f"(()=>{{const t=new DataTransfer();t.items.add(new File([Uint8Array.from(atob('{b}'),c=>c.charCodeAt(0))],'{name}'));const i=document.querySelector('#mfile');i.files=t.files;uitHit(i);i.dispatchEvent(new Event('change',{{bubbles:true}}))}})()")
    await give("uitest-bad.gguf", b"no model"); await p.until("document.querySelector('#mprog').innerText.includes('no GGUF model')", 8, "wrong file refused")
    await give("uitest.gguf", b"GGUF" + bytes(2000)); await p.said("Model added", 10); await p.until("!!document.querySelector('[data-delm=uitest]')")
    await p.click("[data-usem=uitest]"); await p.said("could not be started", 20); ok((await p.api("GET", "models"))["now"]["translate"] == "gemma-4-e4b")
    await p.until("!!document.querySelector('[data-delm=uitest]')"); await p.click("[data-delm=uitest]"); await p.click("#an"); ok(await p.there("[data-delm=uitest]")); await p.click("[data-delm=uitest]"); await p.click("#ay"); await p.said("Model deleted"); await p.until("!document.querySelector('[data-delm=uitest]')")
    await p.type("#mlink", "https://example.com/x.gguf"); await p.click("#mget"); await p.until("document.querySelector('#mprog').innerText.includes('huggingface.co')", 8, "wrong link refused")

@step("settings", "Compare models: a sound file, 8 seconds of microphone, the table")
async def _():
    await p.tab("ai"); await p.until("!!document.querySelector('.c-cmp')"); await p.click(".c-cmp summary"); d = (await p.c("DOM.getDocument"))["root"]["nodeId"]; n = (await p.c("DOM.querySelector", nodeId=d, selector="#sf"))["nodeId"]; await p.c("DOM.setFileInputFiles", files=["/wav/01_clean.wav"], nodeId=n); await p.js("uitHit(document.querySelector('#sf'))"); await p.until("document.querySelector('#ss').textContent.includes('s of sound ready')")
    await p.type("#said", "Good morning. Let's start the daily site meeting."); await p.click("#cmp"); await p.until("document.querySelector('#cr').innerText.includes('Fewest errors')", 30, "the table"); ok("daily site meeting" in (await p.text("#cr")).lower()); await p.click("#smic"); await p.until("/^8/.test(document.querySelector('#ss').textContent)", 15, "8 seconds of sound")

@step("settings", "Answers that come late: another page is never disturbed")
async def _():
    await p.load(); await p.js("window.F0=window.fetch;window.fetch=async(...a)=>{const r=await F0(...a);if(/api.(terms|status|health|licenses|meetings|models|ai\\?)/.test(a[0]))await new Promise(f=>setTimeout(f,900));return r}")
    async def quiet(a, b, want):
        await p.js("document.querySelector('#msg').hidden=true;document.querySelector('#msg').textContent=''"); await p.click(a); await p.click(b); await asyncio.sleep(2.2); t = await p.text("#page"); m = await p.js("document.querySelector('#msg').textContent"); ok(want in t and not m, f"{a} then {b}: {m} {t[:80]}"); return t
    for a in ("meetings", "ai", "settings"): await quiet(f"[data-p={a}]", "[data-p=cams]", "Cameras")
    for x in ("status", "license", "terms"): await p.tab("settings"); await p.click(f"[data-sub={x}]"); t = await quiet(f"[data-sub={x}]", "[data-p=ai]", "Voice To Speech Model"); ok("English or code" not in t and "Storage" not in t)
    await p.tab("settings"); await p.click("[data-sub=terms]"); ok("Storage" not in await quiet("[data-sub=status]", "[data-sub=terms]", "English or code")); await p.js("window.fetch=F0")

@step("settings", "A wrong address still opens the page")
async def _(): await p.load("#nonsense"); ok(await p.there("#room")); await p.load("#m99999"); ok(await p.there("#rec"))


async def face(r, w):
    """A pretend face service: one face in every picture."""
    try:
        while await r.readexactly(480 * 288 * 3): w.write(b'{"faces":[[0.9,192.0,99.0,96.0,108.0]],"ms":6.0}\n'); await w.drain()
    except (asyncio.IncompleteReadError, OSError): pass
    w.close()
async def main():
    fake = await asyncio.start_server(face, "127.0.0.1", int(sys.argv[2]) + 100, limit=2 ** 20)
    for _ in range(60):
        try: urllib.request.urlopen(URL + "api/state", timeout=2); T = [x for x in json.load(urllib.request.urlopen(f"http://127.0.0.1:{CDP}/json", timeout=2)) if x["type"] == "page"]; break
        except OSError: await asyncio.sleep(.5)
    async with websockets.connect(T[0]["webSocketDebuggerUrl"], max_size=None) as p.w:
        await p.c("Page.enable"); await p.c("Page.addScriptToEvaluateOnNewDocument", source=SPY); await p.size(1440, 900); await p.load(); bad = 0
        for i, (name, f) in enumerate(STEPS[GROUP], 1):
            t = time.time(); e = ""
            try: await f()
            except Exception as x:
                e = f"{type(x).__name__}: {x}"[:400]; bad += 1; await p.shot(f"fail-{i}")
                try:
                    if await live(): await p.api("POST", "stop")
                    await p.size(1440, 900); await p.load()
                except Exception as y: e += f" / {y}"
            print(f"{'FAIL' if e else 'PASS'}  {GROUP} {i}. {name} ({time.time() - t:.0f} s){'  ' + e if e else ''}", flush=True)
        g = json.loads(await p.js("sessionStorage.uit"))
        for x in dict.fromkeys(g["bad"]): bad += 1; print(f"FAIL  {GROUP}: {x}")
        (OUT / f"{GROUP}.json").write_text(json.dumps(g)); return bad
sys.exit(1 if asyncio.run(main()) else 0)
