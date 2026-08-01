#!/usr/bin/env bash
# Сигнал «F8 отпущена» демону.
set -u
RUNTIME="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
SOCK="$RUNTIME/to-do-f8.sock"

if [[ ! -S "$SOCK" ]]; then
  exit 0
fi

python3 -c "import socket,sys; s=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM); s.sendto(b'release', sys.argv[1])" "$SOCK"
