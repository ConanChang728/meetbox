# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
"""Start the web server: on the address MB_HOST and always on the box itself (http://localhost:8090)."""
import os, socket, sys
import uvicorn


def addresses(host): return [host] if host in ("0.0.0.0", "127.0.0.1") else [host, "127.0.0.1"]


def listen(host, port):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.setsockopt(socket.IPPROTO_IP, 15, 1)  # IP_FREEBIND: also when the remote address is not there yet, so the box's own screen always works
    s.bind((host, port)); return s


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8090
    uvicorn.Server(uvicorn.Config("app.main:app", port=port)).run(sockets=[listen(h, port) for h in addresses(os.environ.get("MB_HOST") or "0.0.0.0")])
