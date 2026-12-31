# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
"""scripts/install on a pretend box: python3 tests/install_check.py (on the box itself, a few seconds). curl and docker are small stand-ins; nothing real is loaded, built or started."""
import hashlib, json, os, pathlib, re, shutil, subprocess, sys, tempfile
SRC = pathlib.Path(__file__).resolve().parent.parent; T = pathlib.Path(tempfile.mkdtemp()); D = T / "meetbox"; B = T / "bin"; R = T / "root"
for d in (D, B, R / "etc", R / "proc", T / "home", T / "web", T / "img"): d.mkdir(parents=True)
for n in ("scripts", "install.json", ".env.example", "llm", "face"): (shutil.copytree if (SRC / n).is_dir() else shutil.copy)(SRC / n, D / n)
def exe(p, t): p.write_text(t); p.chmod(0o755)
exe(B / "curl", f"""#!/usr/bin/python3
import os, pathlib, sys, time
a = sys.argv; o = pathlib.Path(a[a.index("-o") + 1]); b = (pathlib.Path("{T}/web") / a[-1].split("/")[-1]).read_bytes(); have = o.stat().st_size if o.exists() else 0; open("{T}/calls", "a").write(f"curl {{have}}\\n")
once = pathlib.Path("{T}/broken"); half = not once.exists(); once.touch()
with open(o, "ab") as f: f.write(b[have:len(b) // 2] if half else b[have:])
if half: sys.exit("curl: (56) broken off")
""")
exe(B / "docker", f"""#!/bin/sh
echo "docker $*" >> {T}/calls; I={T}/img; f() {{ echo "$1" | tr '/:@' ___; }}
case "$1 $2" in
  "info --format") case "$3" in *Runtimes*) echo '{{"nvidia":1}}';; *Root*) echo /;; *) echo 29;; esac ;;
  "compose version"|"buildx version") echo v ;;
  "ps --format") cat {T}/running 2>/dev/null ;;
  "image inspect") for l; do :; done; [ -e "$I/$(f "$l")" ] && echo x ;;
  "pull -q") touch "$I/$(f "$3")" ;;
  "tag "*) touch "$I/$(f "$3")" ;;
  "system df") echo "Build Cache 0B" ;;
  "build "*) [ -e {T}/nobuild ] && {{ echo "#9 ERROR: no"; exit 1; }}; echo "#9 1.0 [1/2] Building"; echo "#9 2.0 [2/2] Linking"; touch "$I/$(f "$4")" ;;
esac
""")
j = json.loads((D / "install.json").read_text())
for i, f in enumerate(j["files"]): b = bytes([65 + i]) * (1000 + i); (T / "web" / f["url"].split("/")[-1]).write_bytes(b); f["size"], f["sha256"] = len(b), hashlib.sha256(b).hexdigest()
j["disk"] = 20; (D / "install.json").write_text(json.dumps(j))
def box(tegra="# R36 (release), REVISION: 4.4", total=16000000, free=12000000): (R / "etc/nv_tegra_release").write_text(tegra); (R / "proc/meminfo").write_text(f"MemTotal: {total} kB\nMemAvailable: {free} kB\n")
def run(*a, say=None):
    r = subprocess.run([sys.executable, str(D / "scripts/install"), *a], input=say, capture_output=True, text=True, timeout=60, env={"PATH": f"{B}:/usr/bin:/bin", "HOME": str(T / "home"), "MB_TEST_ROOT": str(R)}); return r.returncode, r.stdout + r.stderr
calls = lambda: (T / "calls").read_text() if (T / "calls").exists() else ""
try:
    # a box that cannot do it: said at the start, nothing loaded
    for kw, word in (({"tegra": "# R35 (release), REVISION: 6.0"}, "JetPack 6.2"), ({"total": 8000000}, "16 GB of memory"), ({"free": 2000000}, "Close other programs")): box(**kw); c, t = run("--yes"); assert c == 1 and word in t, t
    box(); (T / "running").write_text("frigate\n"); c, t = run("--yes"); assert c == 1 and "NVS is running" in t, t; (T / "running").unlink()
    c, t = run("--check"); assert c == 0 and "can do it" in t, t
    # without a yes to NVIDIA's licence nothing is loaded
    c, t = run(); assert c == 1 and j["licence"][0]["url"] in t and "--yes" in t, t
    assert "curl" not in calls() and "pull" not in calls() and "build -" not in calls()
    # a build that fails, then again: the models are not loaded twice
    (T / "nobuild").touch(); c, t = run("--yes"); assert c == 1 and "could not be built" in t and "install.log" in t, t
    n = calls().count("curl"); assert n == 5 and "curl 500" in calls(), calls()   # four files, one broken off in the middle and continued there
    (T / "nobuild").unlink(); c, t = run("--yes"); assert c == 0 and "is installed" in t and calls().count("curl") == n, t
    p = [int(x) for x in re.findall(r"(?m)^@ (\d+) ", t)]; assert p == sorted(p) and p[-1] == 100, p
    b = [l for l in calls().splitlines() if l.startswith("docker build -")][-3:]; assert [x.split(" -t ")[1].split()[0] for x in b] == ["meetbox-llama:v1.2.0", "meetbox-face:v2", "meetbox-app:latest"] and b[2].endswith("--target app .")
    e = (D / ".env").read_text(); assert "MB_HOST=127.0.0.1\n" in e, e   # only this box, unless asked
    (D / ".env").unlink(); assert run("--yes", "--all")[0] == 0 and "MB_HOST=\n" in (D / ".env").read_text()
    # a damaged model is found
    f = D / j["files"][0]["path"]; f.write_bytes(b"x" * j["files"][0]["size"]); assert run("--models")[0] == 0 and hashlib.sha256(f.read_bytes()).hexdigest() == j["files"][0]["sha256"]
    # every image in the build files is fixed by its checksum, and NVIDIA's is the one in the list
    for f in ("llm/Dockerfile", "face/Dockerfile", "Dockerfile"):
        for l in re.findall(r"(?m)^FROM (\S+)", (SRC / f).read_text()): assert "@sha256:" in l or l == "app", (f, l); assert "nvidia" not in l or l.split("@")[1] == j["pull"][0]["image"].split("@")[1]
    print("OK")
finally: shutil.rmtree(T)
