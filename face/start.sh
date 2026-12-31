#!/bin/sh
# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
# with an additional permission under section 7 for NVIDIA's libraries: see NOTICE
# The DLA needs NVIDIA's own libcuda. Some boxes carry a changed one of the maker beside it: then the original is taken, here in the container only.
set -e
o=/hostnv/libcuda.so.1.1.nvidia-original
if [ -f $o ]; then mkdir -p /nv; ln -sf $o /nv/libcuda.so; ln -sf $o /nv/libcuda.so.1; export LD_LIBRARY_PATH=/nv; fi
[ -s /tmp/yunet.dla ] || { python3 /srv/build.py /srv/yunet.onnx /tmp/yunet.part; mv /tmp/yunet.part /tmp/yunet.dla; }
exec /srv/face /tmp/yunet.dla "$@"
