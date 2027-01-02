#!/bin/sh
# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: Apache-2.0
# Click-test of the whole page: every button, create, edit, delete. sh tests/ui.sh [room] [meetings] [settings] [models]
# It runs on copies of the app with their own empty data (gone afterwards), with a pretend microphone, camera and monitor. The real meetings are never touched.
# Needs: the two AI servers running, no meeting running, about 2 minutes. Each run has its own folder in /tmp with the results and pictures of faults.
cd "$(dirname "$0")/.." || exit 1
G="${*:-room meetings settings models}"; O=$(mktemp -d /tmp/meetbox-ui.XXXXXX) || exit 1
H=$(docker compose exec -T app sh -c 'echo $MB_HOST' 2>/dev/null)
if curl -s -m 5 "http://${H:-127.0.0.1}:8090/api/state" | grep -q '"live":{'; then echo "A meeting is running. Try later."; exit 1; fi
end() { for g in room meetings settings models; do docker rm -f "mb-ui-$g" "mb-uic-$g" >/dev/null 2>&1; done; }
trap end EXIT; trap 'exit 1' INT TERM; end
docker compose build -q dev || exit 1
one() {
  docker run -d --name "mb-ui-$1" --network host --user "$(id -u):$(id -g)" --tmpfs /data:mode=1777 --tmpfs /tmp:mode=1777 -v "$PWD/models:/srv/models:ro" -v "$O:/out" \
    -e HOME=/tmp -e MB_DATA=/data -e MB_AUDIO=auto -e MB_CAMERA=lavfi:testsrc=size=320x240:rate=15 -e MB_MODEL_LIST=/srv/tests/ui_models.json -e MB_ADDED=/out/added-$1 -e MB_SAVED=/tmp/saved -e MB_DECK= -e MB_LIGHT=/tmp/led -e MB_LIGHT_WIFI=/tmp/led-wifi -e "MB_PLACES=STICK=/tmp/stick;AWAY=/tmp/away" -e "MB_FACE=127.0.0.1:$(($2 + 100))" -e PATH=/srv/tests/fake:/usr/local/bin:/usr/bin:/bin \
    meetbox-dev uvicorn app.main:app --host 127.0.0.1 --port "$2" >/dev/null
  docker run -d --name "mb-uic-$1" --network host --shm-size=512m -v "$PWD/tests/audio:/wav:ro" zenika/alpine-chrome:124 --no-sandbox --headless=new --use-fake-ui-for-media-stream --use-fake-device-for-media-stream --remote-debugging-address=127.0.0.1 "--remote-debugging-port=$3" about:blank >/dev/null
  docker exec "mb-ui-$1" python tests/ui.py "$1" "$2" "$3" /out > "$O/$1.txt" 2>&1
  docker logs "mb-ui-$1" 2>&1 | grep -A 25 Traceback | head -60 >> "$O/$1.txt"
}
# other tests may use the same ports now: take free ones (an app also uses its own port + 100)
free() { while ss -Hltn | grep -qE ":($1|$(($1 + 100))) "; do set -- $(($1 + 1)); done; echo "$1"; }
P=$(free 8095); C=$(free 9333); for g in $G; do [ "$g" = models ] || one "$g" $P $C & P=$(free $((P + 1))); C=$(free $((C + 1))); done; wait
case " $G " in *" models "*) one models "$(free 8099)" "$(free 9339)";; esac   # last and alone: it changes the translation model that the others use for their minutes
for g in $G; do cat "$O/$g.txt"; done
python3 -I - "$O" $G <<'E'
import json, pathlib, sys
seen, hit = set(), set()
for g in sys.argv[2:]:
    f = pathlib.Path(sys.argv[1]) / f"{g}.json"
    if f.exists(): d = json.loads(f.read_text()); seen |= set(d["seen"]); hit |= set(d["hit"])
    else: print(f"FAIL  {g}: the test did not reach its end")
print(f"\nControls shown: {len(seen)}, pressed: {len(seen & hit)}. Never pressed: {', '.join(sorted(seen - hit)) or 'none'}")
t = "".join(f.read_text() for f in pathlib.Path(sys.argv[1]).glob("*.txt")); n = lambda w: sum(l.startswith(w) for l in t.split("\n")); bad = n("FAIL") + n("Traceback")
print(f"{n('PASS')} passed, {n('FAIL')} failed, {n('Traceback')} faults in the log of the app. Folder: {sys.argv[1]}"); sys.exit(bad > 0)
E
