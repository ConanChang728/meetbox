#!/bin/bash
# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
# Runs inside the pretend box. /src = this repository (only read)
set -eE; trap 'echo "FAILED at line $LINENO"; tail -20 /tmp/o; tail -5 /var/tmp/box/calls' ERR
git config --system --add safe.directory '*'
mkdir -p /pub /web; tar -C /src --exclude=./.git --exclude=./data --exclude=./models --exclude=./demo -c . | tar -C /pub -x; cd /pub
python3 - <<'P'
import hashlib, json, pathlib
j = json.loads(pathlib.Path("install.json").read_text())
for i, f in enumerate(j["files"]): b = bytes([65 + i]) * 5000; n = f["url"].split("/")[-1]; pathlib.Path("/web", n).write_bytes(b); f.update(size=5000, sha256=hashlib.sha256(b).hexdigest(), url="file:///web/" + n)
j["disk"] = 1; pathlib.Path("install.json").write_text(json.dumps(j))
P
sed -i 's/mem\["MemAvailable"\] < 8/False/' scripts/install   # the box of this test is smaller
c() { git -C "$1" -c user.name=t -c user.email=t@t commit -q -m "$2"; }
git init -q -b main; git add -A; c . one; chmod -R a+rX /pub /web
S=/var/tmp/box; H=/home/me/meetbox; u() { sudo -u me -H env "$@"; }   # every call = a sign-in from before the group was given
run() { sudo -u me -H env MEETBOX_REPO=file:///pub bash /pub/meetbox_install.sh "$@" > /tmp/o 2>&1; }
no() { if run "$@"; then echo "it should have stopped"; false; fi; }
say() { echo "ok: $*"; }
not() { if "$@"; then echo "this should not be there: $*"; false; fi; }
down() { pkill -f http.server || true; }

no; grep -q -- --yes /tmp/o; not [ -e $H/models/silero_vad.onnx ]; grep -q docker-buildx $S/calls; grep -q docker-compose-v2 $S/calls; id -nG me | grep -qw docker; say "an empty box: tools and rights; without a yes to the licence no model is loaded"
script -qec "sudo -u me -H env MEETBOX_REPO=file:///pub bash -c 'cat /pub/meetbox_install.sh | bash'" /tmp/o < <(sleep 6; echo yes; sleep 14) >/dev/null; grep -q "MeetBox is ready" /tmp/o; [ -e /home/me/Desktop/meetbox.desktop ]; grep -q '^MB_HOST=127.0.0.1$' $H/.env; say "through a pipe, the yes typed on the screen: installed and started"
N=$(grep -c '^docker build --progress' $S/calls); run --yes; grep -q "up to date" /tmp/o; grep -q "already running" /tmp/o; [ $(grep -c '^docker build --progress' $S/calls) = $((N + 1)) ]; not grep -q '^apt-get.*install' <(tail -40 $S/calls); say "again on a finished box: only the app is looked at again, it stays on"
u $H/scripts/meetbox status >/tmp/o; not grep -q "permission" /tmp/o; say "the command meetbox works without signing in again"
down; echo two >> README.md; git add -A; c . two; mkdir $H/data/meetings; echo mine > $H/data/meetings/x; chown -R root $H/data; run --yes; grep -q "Brought up to date" /tmp/o; grep -q two $H/README.md; [ "$(cat $H/data/meetings/x)" = mine ]; say "an update keeps the meetings"

# the steps of before, by hand: an old copy with another history, .env copied, models made by Docker as root, a light that is not there
down; mv $H /home/me/first; cp -r /pub /tmp/old; rm -rf /tmp/old/.git /tmp/old/scripts/install /tmp/old/meetbox_install.sh /tmp/old/install.json; mkdir -p /tmp/old/demo/demo2; echo d > /tmp/old/demo/demo2/meeting.json; git -C /tmp/old init -q -b main; git -C /tmp/old add -A; c /tmp/old old; chmod -R a+rX /tmp/old
sudo -u me git clone -q file:///tmp/old $H; u cp $H/.env.example $H/.env; sed -i 's/^MB_WHOLE=.*/MB_WHOLE=1/; s|^MB_LED=.*|MB_LED=/sys/no-such-light|' $H/.env; mkdir -p $H/models/gemma $H/models/gpu $H/data; rm $S/meetbox-app* 
run --yes; grep -q "kept in the Git branch before-" /tmp/o; grep -q '^MB_WHOLE=1$' $H/.env; not grep -q no-such-light $H/.env; B=$(u git -C $H branch --list 'before-*' | tr -d ' '); u git -C $H show $B:demo/demo2/meeting.json | grep -q d; [ -s $H/models/silero_vad.onnx ]; grep -q "MeetBox is ready" /tmp/o; say "half done by hand from the old copy: finished, own settings and old files kept"
# as the Deck puts it: a commit without an address
down; rm -rf $H; u git init -q -b main $H; u git -C $H fetch -q --depth 1 file:///pub main; u git -C $H checkout -q FETCH_HEAD; run --yes; grep -q "up to date" /tmp/o; say "installed by the Deck"
# work of one's own is never touched
u bash -c "cd $H && echo mine >> README.md"; run --yes; grep -q "work of your own" /tmp/o; tail -1 $H/README.md | grep -q mine; u bash -c "cd $H && git add -A && git -c user.name=t -c user.email=t@t commit -q -m mine"; run --yes; tail -1 $H/README.md | grep -q mine; say "work of one's own stays"
rm -rf $H; mkdir $H; echo x > $H/x; chown -R me $H; no --yes; grep -q "something else" /tmp/o; [ -e $H/x ]; say "a folder that is not MeetBox stays"
rm -rf $H; touch $S/nobuild; rm $S/meetbox-*; no --yes; grep -q "could not be built" /tmp/o; rm $S/nobuild; run --yes; say "after a build that failed: goes on"
# a box with this setup: Docker from docker.com, NVIDIA's source switched off, its part for Docker and the right missing
down; echo '#deb https://repo.download.nvidia.com/jetson/common r36.4 main' > /etc/apt/sources.list.d/nvidia-l4t-apt-source.list; rm /usr/local/bin/nvidia-ctk $S/runtime; touch $S/docker-ce; gpasswd -d me docker >/dev/null; : > $S/calls
run --yes; grep -q "Installing: nvidia-container-toolkit\\." /tmp/o; [ -e $S/runtime ]; grep -q "MeetBox is ready" /tmp/o; not grep -q "docker.io" $S/calls; grep -q '^#deb' /etc/apt/sources.list.d/nvidia-l4t-apt-source.list; not [ -e /etc/apt/sources.list.d/meetbox-nvidia.list ]; say "NVIDIA's source switched off: its part is installed, the source stays off"
echo '# R35 (release), REVISION: 4.1' > /etc/nv_tegra_release; no --yes; grep -q "JetPack 6.2" /tmp/o; say "an older JetPack: stops at once"
echo OK
