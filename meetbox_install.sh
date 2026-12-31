#!/bin/bash
# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
# Puts MeetBox on an NVIDIA Jetson Orin with JetPack 6.2 and starts it. One line, as your normal user, from any folder:
#   wget -qO- https://raw.githubusercontent.com/ConanChang728/meetbox/main/meetbox_install.sh | bash
# Again = safe: what is done is not done twice, and your meetings, settings and models stay.
#   1 Docker, git and NVIDIA's link between Docker and the graphics chip, if missing; your right to use Docker
#   2 the code of MeetBox, into ~/meetbox
#   3 the AI models, NVIDIA's parts, the build, the settings, the command meetbox and the icon (scripts/install)
#   4 meetbox start
# Options: --yes  you accept NVIDIA's licence, no question.  --all  every device on the network may open MeetBox (no password!)
main() {
  set -e; R="${MEETBOX_REPO:-https://github.com/ConanChang728/meetbox.git}"; D="${MEETBOX_DIR:-$HOME/meetbox}"; T="$MB_TEST_ROOT"
  die() { echo; echo "STOPPED: $*"; exit 1; }
  step() { echo; echo "== $*"; }
  for a in "$@"; do case "$a" in --yes|--all) ;; *) die "I do not know $a. There are --yes and --all" ;; esac; done
  [ "$(id -u)" != 0 ] || die "run it as your normal user, without sudo. It asks for the password itself"
  grep -qE '^# R36 .*REVISION: [4-9]' "$T/etc/nv_tegra_release" 2>/dev/null || die "MeetBox needs an NVIDIA Jetson Orin with JetPack 6.2"
  ME="$(id -un)"

  NEW=
  step "1 of 4: Docker and the tools"
  N=
  command -v git >/dev/null || N="$N git"
  command -v curl >/dev/null || N="$N curl"
  if ! command -v docker >/dev/null; then N="$N docker.io docker-buildx docker-compose-v2"
  else
    if dpkg -s docker-ce >/dev/null 2>&1; then b=docker-buildx-plugin c=docker-compose-plugin; else b=docker-buildx c=docker-compose-v2; fi
    docker buildx version >/dev/null 2>&1 || N="$N $b"
    docker compose version >/dev/null 2>&1 || N="$N $c"
  fi
  command -v nvidia-ctk >/dev/null || N="$N nvidia-container-toolkit"   # not nvidia-container: that one starts a job of its own that installs and changes Docker
  ls /usr/lib/aarch64-linux-gnu/nvidia/libcuda.so* >/dev/null 2>&1 || dpkg -s nvidia-l4t-cuda >/dev/null 2>&1 || N="$N nvidia-l4t-cuda"
  if [ -n "$N" ]; then
    echo "Installing:$N. It asks for the password of this device."
    # Some makers switch NVIDIA's source off, so that an update cannot change their system. It stays off: ours is there only for this moment
    A=/etc/apt; L=$A/sources.list.d/meetbox-nvidia.list
    if ! grep -rqsE '^deb .*repo.download.nvidia.com/jetson/common' $A/sources.list $A/sources.list.d; then
      trap 'sudo rm -f /etc/apt/sources.list.d/meetbox-nvidia.list' EXIT
      V="r36.$(sed -nE 's/^# R36 .*REVISION: ([0-9]+).*/\1/p' "$T/etc/nv_tegra_release")"
      for s in common t234; do echo "deb https://repo.download.nvidia.com/jetson/$s $V main"; done | sudo tee $L >/dev/null
      [ -e $A/trusted.gpg.d/jetson-ota-public.asc ] || sudo wget -q -O $A/trusted.gpg.d/jetson-ota-public.asc https://repo.download.nvidia.com/jetson/jetson-ota-public.asc || die "NVIDIA's key could not be loaded. Is the device on the internet?"
    fi
    sudo apt-get -o DPkg::Lock::Timeout=300 update -q </dev/null >/dev/null || die "the parts could not be looked up. Is the device on the internet?"
    sudo DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=300 install -y -q $N </dev/null >/dev/null || die "these could not be installed:$N"
    if [ -e $L ]; then sudo rm -f $L; trap - EXIT; fi
  fi
  # The right to use Docker. "newgrp docker" would open a new shell and end this script, so the steps below go through sg
  if ! id -nG "$ME" | tr ' ' '\n' | grep -qx docker; then echo "Giving $ME the right to use Docker."; sudo usermod -aG docker "$ME" || die "$ME could not get the right to use Docker"; fi
  dock() { if docker info >/dev/null 2>&1; then "$@"; else sg docker -c "$(printf '%q ' "$@")"; fi; }
  dock docker info >/dev/null 2>&1 || { sudo systemctl enable -q --now docker || true; dock docker info >/dev/null 2>&1; } || die "Docker does not start. Restart the device, then run this again"
  if ! dock docker info --format '{{json .Runtimes}}' | grep -q nvidia; then
    W="$(dock docker ps --format '{{.Names}}' | grep -v '^meetbox-' | tr '\n' ' ')" || true
    [ -z "$W" ] || die "Docker must restart once, but this is running in it: $W. Turn it off, then run this again"
    sudo nvidia-ctk runtime configure --runtime=docker >/dev/null 2>&1 && sudo systemctl restart docker || die "Docker could not be connected with the graphics chip"
  fi
  echo "Ready."

  step "2 of 4: The code, into $D"
  g() { git -C "$D" "$@"; }
  if [ ! -e "$D" ]; then git clone -q "$R" "$D" || die "GitHub does not answer"; echo "Loaded."
  else
    [ -f "$D/compose.yaml" ] && grep -q '^name: meetbox' "$D/compose.yaml" || die "$D is something else, not MeetBox. Rename it, then run this again"
    [ -w "$D" ] || die "$D belongs to another user"
    B="before-$(date +%Y%m%d-%H%M%S)"
    [ -e "$D/.git" ] || { g init -q -b main; NEW=1; }
    g fetch -q "$R" main || die "GitHub does not answer"
    if [ -n "$NEW" ]; then   # it came as a folder, without Git: its files are kept in a branch
      g add -A; g -c user.name=MeetBox -c user.email=meetbox@localhost commit -q -m "The files that were here"; OWN=
    else OWN="$(g log --oneline -1 HEAD --not --remotes FETCH_HEAD)"; [ -z "$(g status --porcelain)" ] || OWN=changes; fi
    if [ -n "$OWN" ]; then
      [ -x "$D/scripts/install" ] || die "$D holds work of your own and is an older MeetBox. Rename the folder, then run this again"
      echo "It holds work of your own: the code stays as it is."
    else
      if [ "$(g rev-parse HEAD)" = "$(g rev-parse FETCH_HEAD)" ]; then echo "It is there and up to date."
      else
        g merge-base --is-ancestor HEAD FETCH_HEAD 2>/dev/null || { g branch "$B"; echo "The files from before are kept in the Git branch $B."; }
        g checkout -q -B main FETCH_HEAD || die "the new code could not be put in place"
        echo "Brought up to date. Meetings, settings and models were not touched."
      fi
      g remote set-url origin "$R" 2>/dev/null || g remote add origin "$R"
    fi
  fi
  if [ -e "$D/models" ] && [ -n "$(find "$D/models" -maxdepth 2 -type d ! -user "$ME" -print -quit)" ]; then   # Docker made the folder, as root
    sudo chown "$ME:" "$D/models" "$D/models"/*/ || die "$D/models belongs to another user"; fi

  step "3 of 4: AI models, NVIDIA's parts, build and icon"
  if (: </dev/tty) 2>/dev/null; then dock "$D/scripts/install" "$@" </dev/tty; else dock "$D/scripts/install" "$@" </dev/null; fi

  step "4 of 4: Start"
  dock "$D/scripts/meetbox" start
  echo; echo "Every day: the MeetBox icon, or in a terminal: ~/.local/bin/meetbox start (and: off, status)"
}
main "$@"
