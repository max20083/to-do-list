#!/usr/bin/env bash
# Перезапуск демона to-do с переменными пользовательской сессии (Wayland/DBus).
# Arch: tiny Whisper + unload, мало BLAS/torch потоков.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
PYTHON="$(command -v python3)"
PIDFILE="$ROOT/alert_watcher.pid"
LOG="${XDG_RUNTIME_DIR:-/tmp}/to-do-daemon.log"

# сессионные переменные для notify-send и (иногда) input
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=${XDG_RUNTIME_DIR}/bus}"
export DISPLAY="${DISPLAY:-:0}"
# WAYLAND_DISPLAY оставляем как есть, если задан

# --- Arch / Linux defaults (можно переопределить в окружении) ---
export PYTHONUNBUFFERED=1
export WHISPER_MODEL="${WHISPER_MODEL:-tiny}"
export WHISPER_UNLOAD="${WHISPER_UNLOAD:-1}"
export WHISPER_TORCH="${WHISPER_TORCH:-0}"
export VOICE_STT="${VOICE_STT:-auto}"
export TORCH_NUM_THREADS="${TORCH_NUM_THREADS:-2}"
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-2}"
export MKL_NUM_THREADS="${MKL_NUM_THREADS:-2}"
export OPENBLAS_NUM_THREADS="${OPENBLAS_NUM_THREADS:-2}"
# Rust-обёртка, если собрана
if [[ -x "$ROOT/native/bin/todo-stt" ]]; then
  export TODO_STT_BIN="${TODO_STT_BIN:-$ROOT/native/bin/todo-stt}"
fi
export WHISPER_CPP_MODEL="${WHISPER_CPP_MODEL:-${XDG_CACHE_HOME:-$HOME/.cache}/whisper.cpp/ggml-${WHISPER_MODEL}.bin}"

mkdir -p "$(dirname "$LOG")"
touch "$LOG" 2>/dev/null || LOG="/tmp/to-do-daemon.log"

if [[ -f "$PIDFILE" ]]; then
  old="$(cat "$PIDFILE" || true)"
  if [[ -n "${old}" ]] && kill -0 "$old" 2>/dev/null; then
    echo "Stopping old daemon pid $old"
    kill "$old" 2>/dev/null || true
    sleep 0.5
    kill -9 "$old" 2>/dev/null || true
  fi
  rm -f "$PIDFILE"
fi
# на всякий случай снять чужие копии
pkill -f "$ROOT/alert_watcher.py" 2>/dev/null || true
sleep 0.2

# проверка доступа к input
if ! id -nG | grep -qw input; then
  if id -nG "$(id -un)" 2>/dev/null | grep -qw input; then
    echo "NOTE: группа input есть у пользователя, но не в этой сессии — запуск через sg input."
  else
    echo "WARNING: пользователь $(id -un) НЕ в группе input."
    echo "  На Wayland F8 через evdev нужен доступ к /dev/input:"
    echo "    sudo usermod -aG input $(id -un)"
    echo "    затем выйти из сессии и войти снова"
  fi
fi

run_daemon() {
  nohup env PYTHONUNBUFFERED=1 \
    WHISPER_MODEL="$WHISPER_MODEL" \
    WHISPER_UNLOAD="$WHISPER_UNLOAD" \
    WHISPER_TORCH="$WHISPER_TORCH" \
    VOICE_STT="$VOICE_STT" \
    TORCH_NUM_THREADS="$TORCH_NUM_THREADS" \
    OMP_NUM_THREADS="$OMP_NUM_THREADS" \
    MKL_NUM_THREADS="$MKL_NUM_THREADS" \
    OPENBLAS_NUM_THREADS="$OPENBLAS_NUM_THREADS" \
    TODO_STT_BIN="${TODO_STT_BIN:-}" \
    WHISPER_CPP_MODEL="${WHISPER_CPP_MODEL:-}" \
    "$PYTHON" "$ROOT/alert_watcher.py" >>"$LOG" 2>&1 &
  echo $! >"$PIDFILE"
  echo "Started pid $(cat "$PIDFILE")  log: $LOG"
}

# если группа input уже назначена пользователю, подхватить её без re-login
if id -nG "$(id -un)" 2>/dev/null | grep -qw input && ! id -nG | grep -qw input && command -v sg >/dev/null; then
  nohup sg input -c "env PYTHONUNBUFFERED=1 \
    WHISPER_MODEL='$WHISPER_MODEL' WHISPER_UNLOAD='$WHISPER_UNLOAD' \
    WHISPER_TORCH='$WHISPER_TORCH' \
    VOICE_STT='$VOICE_STT' TORCH_NUM_THREADS='$TORCH_NUM_THREADS' \
    OMP_NUM_THREADS='$OMP_NUM_THREADS' MKL_NUM_THREADS='$MKL_NUM_THREADS' \
    OPENBLAS_NUM_THREADS='$OPENBLAS_NUM_THREADS' \
    TODO_STT_BIN='${TODO_STT_BIN:-}' WHISPER_CPP_MODEL='${WHISPER_CPP_MODEL:-}' \
    XDG_RUNTIME_DIR='$XDG_RUNTIME_DIR' \
    DBUS_SESSION_BUS_ADDRESS='$DBUS_SESSION_BUS_ADDRESS' \
    DISPLAY='$DISPLAY' WAYLAND_DISPLAY='${WAYLAND_DISPLAY:-}' \
    '$PYTHON' '$ROOT/alert_watcher.py'" >>"$LOG" 2>&1 &
  echo $! >"$PIDFILE"
  echo "Started pid $(cat "$PIDFILE") via sg input  log: $LOG"
else
  run_daemon
fi

echo "Arch: WHISPER_MODEL=$WHISPER_MODEL TORCH=$WHISPER_TORCH STT=$VOICE_STT cpp=${WHISPER_CPP_MODEL:-}"
echo "Hold F8: поставь задачу … / закрой задачу … / закрой все задачи"
