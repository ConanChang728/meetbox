# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
"""Cameras: IP cameras on the network and USB cameras on the box. Search and login come from our NVS project (discovery.py, app.py), made smaller.

One small program (go2rtc) opens each camera once and hands the picture to the screen and to the recording; without a viewer the camera is left
alone. It listens only inside this container (a file socket) and on 127.0.0.1. Addresses and logins are in data/cameras.json, readable only by the
app; the login never goes to the page. Only rtsp:// addresses are taken from people: go2rtc could also start programs."""
import base64, concurrent.futures as cf, datetime, fcntl, glob, hashlib, ipaddress, json, os, pathlib, re, shutil, socket, struct, subprocess, tempfile, threading, time, urllib.error, urllib.parse as up, urllib.request, uuid
from .recorder import found, hide
VIDEO_PORTS = (554, 37777, 8000, 2020, 8899, 34567); ONVIF_PORTS = (80, 2020, 8000, 8080, 8899)
SKIP_IF = ("lo", "docker", "br-", "veth", "l4tbr", "usb", "can", "tailscale", "tun", "wg")
DEV = pathlib.Path(os.environ.get("MB_DEV", "/hostdev"))  # /dev of the box, see compose.yaml
ENC = "-c:v libx264 -preset ultrafast -tune zerolatency -pix_fmt yuv420p -g 30 -f rtsp {output}"


# ---- search
def networks():
    """[(box address, network)] of the real network ports; a very large network is cut to the part around the box."""
    out = []
    for _, name in socket.if_nameindex():
        if name.startswith(SKIP_IF): continue
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            try: ip, mask = (socket.inet_ntoa(fcntl.ioctl(s.fileno(), k, struct.pack("256s", name[:15].encode()))[20:24]) for k in (0x8915, 0x891B))
            except OSError: continue
        n = ipaddress.ip_network(f"{ip}/{mask}", strict=False)
        if n.prefixlen < 22: n = ipaddress.ip_network(f"{ip}/24", strict=False)
        if n.prefixlen <= 30: out.append((ip, n))
    return out


def is_open(ip, port, timeout=.4):
    try: socket.create_connection((ip, port), timeout=timeout).close(); return True
    except OSError: return False


def sweep(nets):
    mine = {ip for ip, _ in nets}; hosts = [str(h) for _, n in nets for h in n.hosts() if str(h) not in mine]; out = {}
    with cf.ThreadPoolExecutor(max_workers=200) as ex:
        jobs = {ex.submit(is_open, h, p): h for h in hosts for p in VIDEO_PORTS}
        for j in cf.as_completed(jobs):
            if j.result(): out.setdefault(jobs[j], {"address": jobs[j], "name": ""})
    return out


PROBE = ('<?xml version="1.0" encoding="UTF-8"?><e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope" xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing" xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" xmlns:dn="http://www.onvif.org/ver10/network/wsdl">'
         "<e:Header><w:MessageID>uuid:{}</w:MessageID><w:To>urn:schemas-xmlsoap-org:ws:2005:04:discovery</w:To><w:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</w:Action></e:Header><e:Body><d:Probe><d:Types>dn:NetworkVideoTransmitter</d:Types></d:Probe></e:Body></e:Envelope>")


def call_out(nets, sec=3):
    """Cameras that answer an ONVIF call tell their name."""
    out, socks = {}, []
    for ip, _ in nets:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(ip)); s.bind((ip, 0)); s.settimeout(.1)
            s.sendto(PROBE.format(uuid.uuid4()).encode(), ("239.255.255.250", 3702)); socks.append(s)
        except OSError: pass
    end = time.time() + sec
    while time.time() < end and socks:
        for s in socks:
            try: data, a = s.recvfrom(65535)
            except OSError: continue
            n = {k: up.unquote(v) for k, v in re.findall(r"onvif://www\.onvif\.org/(name|hardware)/([^\s<]+)", data.decode(errors="ignore"))}; b, h = n.get("name", ""), n.get("hardware", "")
            out[a[0]] = {"address": a[0], "name": (b if h.lower() in b.lower() else f"{b} {h}").strip()[:60]}
    for s in socks: s.close()
    return out


def usb():
    out = []
    for d in sorted(glob.glob(str(DEV / "video*"))):
        n = os.path.basename(d); sys_ = pathlib.Path("/sys/class/video4linux") / n
        try:
            if (sys_ / "index").read_text().strip() != "0": continue  # the second entry of the same camera
            name = (sys_ / "name").read_text().strip()
        except OSError: name = n
        out.append({"address": "/dev/" + n, "name": name[:60]})
    return out


def find():
    nets = networks()
    with cf.ThreadPoolExecutor(2) as ex: a, b = ex.submit(sweep, nets), ex.submit(call_out, nets); ip = a.result() | b.result()
    return {"ip": sorted(ip.values(), key=lambda c: socket.inet_aton(c["address"])), "usb": usb()}


# ---- login: the camera tells its streams (ONVIF)
class NoAnswer(Exception): pass


def x(s): return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def tag(t, n): m = re.search(rf"<(?:\w+:)?{n}>([^<]*)</", t); return m.group(1).strip() if m else ""


def soap(url, body, user, pw):
    nonce, at = os.urandom(16), datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"); W = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-"
    dig = base64.b64encode(hashlib.sha1(nonce + at.encode() + pw.encode()).digest()).decode()
    head = (f'<s:Header><Security s:mustUnderstand="1" xmlns="{W}wssecurity-secext-1.0.xsd"><UsernameToken><Username>{x(user)}</Username><Password Type="{W}username-token-profile-1.0#PasswordDigest">{dig}</Password>'
            f'<Nonce EncodingType="{W}soap-message-security-1.0#Base64Binary">{base64.b64encode(nonce).decode()}</Nonce><Created xmlns="{W}wssecurity-utility-1.0.xsd">{at}</Created></UsernameToken></Security></s:Header>') if user else ""
    r = urllib.request.Request(url, f'<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope">{head}<s:Body>{body}</s:Body></s:Envelope>'.encode(), {"Content-Type": "application/soap+xml; charset=utf-8"})
    try: return urllib.request.urlopen(r, timeout=6).read(2_000_000).decode(errors="ignore")
    except urllib.error.HTTPError as e:
        if re.search(r"NotAuthorized|not authorized|FailedAuthentication", e.read(100_000).decode(errors="ignore"), re.I) or e.code == 401: raise ValueError("The camera does not accept this user name and password")
        raise NoAnswer()
    except (OSError, ValueError): raise NoAnswer()


def streams(ip, user, pw):
    """Name of the camera and its video streams, the largest first."""
    port = next((p for p in ONVIF_PORTS if is_open(ip, p, 1.5)), None)
    if not port: raise NoAnswer()
    dev = f"http://{ip}:{port}/onvif/device_service"; D, M = 'xmlns="http://www.onvif.org/ver10/device/wsdl"', 'xmlns="http://www.onvif.org/ver10/media/wsdl"'; S = 'xmlns="http://www.onvif.org/ver10/schema"'
    i = soap(dev, f"<GetDeviceInformation {D}/>", user, pw); b, m = tag(i, "Manufacturer"), tag(i, "Model")
    med = tag(soap(dev, f"<GetCapabilities {D}><Category>Media</Category></GetCapabilities>", user, pw), "XAddr"); p = up.urlsplit(med)
    med = f"http://{ip}:{p.port or 80}{p.path}" if p.path else f"http://{ip}:{port}/onvif/media_service"  # the login only goes to the address the person typed
    out = []
    for t, seg in re.findall(r'<(?:\w+:)?Profiles[^>]*token="([^"]+)"[^>]*>(.*?)</(?:\w+:)?Profiles>', soap(med, f"<GetProfiles {M}/>", user, pw), re.S):
        v = re.search(r"VideoEncoderConfiguration.*?</(?:\w+:)?VideoEncoderConfiguration>", seg, re.S)
        if not v: continue
        u = up.urlsplit(tag(soap(med, f"<GetStreamUri {M}><StreamSetup><Stream {S}>RTP-Unicast</Stream><Transport {S}><Protocol>RTSP</Protocol></Transport></StreamSetup><ProfileToken>{x(t)}</ProfileToken></GetStreamUri>", user, pw), "Uri").replace("&amp;", "&"))
        if u.scheme == "rtsp": out.append({"path": f":{u.port or 554}{u.path or '/'}{'?' + u.query if u.query else ''}", "w": int(tag(v[0], "Width") or 0), "h": int(tag(v[0], "Height") or 0), "codec": tag(v[0], "Encoding")})
    out = [s for s in out if s["codec"] != "JPEG"]  # single pictures, no video for the page
    if not out: raise NoAnswer()
    return (b if m.lower() in b.lower() else f"{b} {m}").strip()[:60], sorted({s["path"]: s for s in out}.values(), key=lambda s: -s["w"] * s["h"])


def look(url):
    """Size and kind of the picture, None without one."""
    try: r = subprocess.run(["ffprobe", "-loglevel", "error", "-rtsp_transport", "tcp", "-select_streams", "v:0", "-show_entries", "stream=codec_name,width,height", "-of", "json", url], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=12)
    except (subprocess.TimeoutExpired, OSError): return None
    s = (json.loads(r.stdout or "{}").get("streams") or [None])[0]
    return s and {"w": s.get("width", 0), "h": s.get("height", 0), "codec": {"h264": "H.264", "hevc": "H.265"}.get(s.get("codec_name"), s.get("codec_name", ""))}


def clean_path(p):
    p = p.strip()
    if m := re.fullmatch(r"rtsp://(?:[^@/\s]*@)?[^:/\s]+(:\d+)?(/\S*)?", p): p = (m[1] or ":554") + (m[2] or "/")
    if p.startswith("/"): p = ":554" + p
    if not re.fullmatch(r":\d{1,5}/[^\s#{}$\"'\\]{0,300}", p): raise ValueError("This stream address does not look right. Example: /stream1")
    return p


def clean_ip(a):
    a = a.strip()
    if not re.fullmatch(r"[A-Za-z0-9]([A-Za-z0-9.-]{0,100}[A-Za-z0-9])?", a): raise ValueError("Write the address of the camera, for example 192.168.1.20")
    return a


# ---- the list, and the program that hands out the pictures
class Cameras:
    def __init__(self, folder, first=""):
        self.file = pathlib.Path(folder) / "cameras.json"; self.lock = threading.RLock(); self.p = None; self.want = True; self.port = 0
        self.dir = pathlib.Path(tempfile.mkdtemp(prefix="cam")); self.sock = str(self.dir / "s")
        try: self.items = json.loads(self.file.read_text())
        except FileNotFoundError: self.items = [{"id": 1, "name": "Camera", "type": "test", "address": first, "main": "", "sub": "", "user": "", "password": "", "info": {}}] if first.startswith("lavfi:") else []
        self.run(); threading.Thread(target=self.watch, daemon=True).start()

    def show(self):
        def one(c): return {k: c[k] for k in ("id", "name", "type", "address", "main", "sub", "user", "info")} | {"has_password": bool(c["password"])}
        return [one(c) for c in self.items]

    def get(self, i=0):
        """0 = the first one."""
        return next((c for c in self.items if not i or c["id"] == i), None)

    def direct(self, c, q="main"):
        """The camera's own address, with the login."""
        return f"rtsp://{up.quote(c['user'], safe='') + ':' + up.quote(c['password'], safe='') + '@' if c['user'] else ''}{c['address']}{c[q] or c['main']}"

    def url(self, i=0, q="main"): c = self.get(i); return f"rtsp://127.0.0.1:{self.port}/{c['id']}_{q}" if c else ""

    def source(self, c, q):
        if c["type"] == "ip": return self.direct(c, q)
        if c["type"] == "usb": return f"exec:ffmpeg -nostdin -loglevel error -f v4l2 {'-input_format mjpeg ' if c['info'].get('mjpeg') else ''}-video_size 1280x720 -i {DEV / c['address'][5:]} {ENC}"
        return f"exec:ffmpeg -nostdin -loglevel error -re -f lavfi -i {c['address'][6:]} {ENC}"

    def names(self): return {f"{c['id']}_{q}": (f"rtsp://127.0.0.1:{self.port}/{c['id']}_main" if q == "sub" and c["type"] != "ip" else self.source(c, q)) for c in self.items for q in ("main", "sub")}

    def run(self):
        """Start the program again with the list as it is now."""
        with self.lock:
            self.end()
            if not self.items or not shutil.which("go2rtc") or not self.want: return
            with socket.socket() as s: s.bind(("127.0.0.1", 0)); self.port = s.getsockname()[1]  # any free one: with a fixed one, two copies of the app would show each other's pictures
            pathlib.Path(self.sock).unlink(missing_ok=True); f = self.dir / "c.yaml"; f.unlink(missing_ok=True)
            with open(os.open(f, os.O_WRONLY | os.O_CREAT, 0o600), "w") as o: json.dump({"api": {"listen": "", "unix_listen": self.sock}, "rtsp": {"listen": f"127.0.0.1:{self.port}"}, "webrtc": {"listen": ""}, "srtp": {"listen": ""}, "log": {"level": "error"}, "streams": self.names()}, o)
            self.p = subprocess.Popen(["go2rtc", "-config", str(f)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # its messages can hold a login
            for _ in range(50):
                if os.path.exists(self.sock) and is_open("127.0.0.1", self.port) or self.p.poll() is not None: break
                time.sleep(.1)

    def end(self):
        if self.p and self.p.poll() is None:
            self.p.terminate()
            try: self.p.wait(4)
            except subprocess.TimeoutExpired: self.p.kill(); self.p.wait()
        self.p = None

    def watch(self):
        while self.want:
            time.sleep(2)
            with self.lock:
                if self.want and self.p and self.p.poll() is not None: self.run()

    def close(self): self.want = False; self.lock.acquire(); self.end(); self.lock.release(); shutil.rmtree(self.dir, ignore_errors=True)

    def save(self):
        t = self.file.with_suffix(".new"); t.unlink(missing_ok=True)
        with open(os.open(t, os.O_WRONLY | os.O_CREAT, 0o600), "w") as o: json.dump(self.items, o, ensure_ascii=False)
        os.replace(t, self.file); self.run()

    # ---- what people do on the page
    def login(self, b, i):
        """An empty password while editing means: the one that is kept. It never goes to another address."""
        old = self.get(i) if i else None
        if old and b["user"] and not b["password"] and old["password"]:
            if clean_ip(b["address"]) != old["address"] or b["user"] != old["user"]: raise ValueError("Type the password again: the address or the user name is new")
            return old["password"]
        return b["password"]

    def connect(self, b, i=0):
        ip = clean_ip(b["address"])
        pw = self.login(b, i)
        try: name, s = streams(ip, b["user"], pw)
        except NoAnswer:
            if is_open(ip, 554, 2): raise ValueError("The camera does not tell its streams. Write the stream address by hand, it is in the manual of the camera")
            raise ValueError("No camera answers at this address")
        for k in s:  # many cameras do not tell the size of an H.265 stream this way: look at the picture itself
            if not k["w"] and (v := look(self.direct({"user": b["user"], "password": pw, "address": ip, "main": k["path"]}))): k |= v
        return {"name": name, "streams": sorted(s, key=lambda k: -k["w"] * k["h"])}

    def put(self, b, i=0):
        old = self.get(i) if i else None
        if i and not old: raise ValueError("This camera does not exist")
        name = b["name"].strip()
        if not name: raise ValueError("Give the camera a name")
        if any(c["name"].lower() == name.lower() and c is not old for c in self.items): raise ValueError("Another camera has this name")
        c = {"id": i or max([c["id"] for c in self.items], default=0) + 1, "name": name, "type": b["type"], "address": b["address"].strip(), "main": "", "sub": "", "user": "", "password": "", "info": {}}
        if old and old["type"] == "test": c = old | {"name": name}
        elif b["type"] == "ip":
            c |= {"address": clean_ip(c["address"]), "main": clean_path(b["main"]), "sub": clean_path(b["sub"]) if b["sub"].strip() else "", "user": b["user"], "password": self.login(b, i) if b["user"] else ""}
            if any(c[k] != (old or {}).get(k) for k in ("address", "main", "sub", "user", "password")):
                for q in ("main", "sub"):
                    if q == "sub" and not c["sub"]: continue
                    if not (v := look(self.direct(c, q))): raise ValueError(f"No picture from the {q} stream. Look at the address, the user name and the password")
                    c["info"][q] = v
            else: c["info"] = old["info"]
        else:
            if c["address"] not in [u["address"] for u in usb()]: raise ValueError("This USB camera is not connected")
            f = subprocess.run(["ffmpeg", "-hide_banner", "-f", "v4l2", "-list_formats", "all", "-i", str(DEV / c["address"][5:])], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15).stderr
            c["info"] = {"mjpeg": "mjpeg" in f, "main": {"w": 1280, "h": 720, "codec": "H.264"}}
        with self.lock: self.items = [c if k is old else k for k in self.items] if old else self.items + [c]; self.save()
        return c["id"]

    def delete(self, i):
        if not self.get(i): raise ValueError("This camera does not exist")
        with self.lock: self.items = [c for c in self.items if c["id"] != i]; self.save()
