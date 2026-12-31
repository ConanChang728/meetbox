#!/bin/sh
# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
# meetbox_install.sh on a pretend new Jetson, about a minute. Nothing real is installed, loaded or started.
cd "$(dirname "$(readlink -f "$0")")" && docker build -q -t meetbox-try-box . >/dev/null && docker run --rm -v "$(cd ../.. && pwd):/src:ro" meetbox-try-box
