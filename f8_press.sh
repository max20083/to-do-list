#!/usr/bin/env bash
# Signal «F8 pressed» to the daemon. If daemon is down — start and retry.
set -u
RUNTIME="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
SOCK="$RUNTIME/to-do-f8.sock"
ROOT="$(cd "$(dirname "$0")" && pwd)"

send() {
  python3 -c "import socket,sys; s=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM); s.sendto(sys.argv[1].encode(), sys.argv[2])" "$1" "$SOCK"
}

if [[ ! -S "$SOCK" ]]; then
  if [[ -x "$ROOT/restart_daemon.sh" ]]; then
    bash "$ROOT/restart_daemon.sh" >/dev/null 2>&1 || true
    for _ in 1 2 3 4 5 6 7 8 9 10; do
      [[ -S "$SOCK" ]] && break
      sleep 0.2
    done
  fi
fi

if [[ ! -S "$SOCK" ]]; then
  command -v notify-send >/dev/null && notify-send "to-do" "Daemon not running. Run: bash restart_daemon.sh"
  exit 1
fi

send press
