#!/usr/bin/env bash
# Arch: whisper.cpp (C++) вместо Python/PyTorch Whisper — сильно меньше RAM в демоне.
# Ставит пакет, качает ggml-tiny, собирает Rust-обёртку todo-stt.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
MODEL_DIR="${XDG_CACHE_HOME:-$HOME/.cache}/whisper.cpp"
MODEL_NAME="${WHISPER_MODEL:-tiny}"
MODEL="$MODEL_DIR/ggml-${MODEL_NAME}.bin"
URL="https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-${MODEL_NAME}.bin"
BIN_DIR="$ROOT/native/bin"
STT_SRC="$ROOT/native/todo-stt"

echo "==> whisper-cpp (pacman)"
if ! command -v whisper-cli >/dev/null; then
  sudo pacman -S --needed --noconfirm whisper-cpp
else
  echo "OK: $(command -v whisper-cli)"
fi

echo "==> model $MODEL"
mkdir -p "$MODEL_DIR"
if [[ ! -f "$MODEL" ]]; then
  curl -L --fail -o "$MODEL" "$URL"
fi
ls -lh "$MODEL"

echo "==> build todo-stt (Rust wrapper)"
if command -v cargo >/dev/null; then
  mkdir -p "$BIN_DIR"
  (
    cd "$STT_SRC"
    export CARGO_TARGET_DIR="$STT_SRC/target"
    cargo build --release
  )
  install -m 755 "$STT_SRC/target/release/todo-stt" "$BIN_DIR/todo-stt"
  echo "OK: $BIN_DIR/todo-stt"
else
  echo "NOTE: cargo не найден — Python будет звать whisper-cli напрямую"
fi

echo
echo "Готово. Демон больше не обязан грузить PyTorch."
echo "  bash restart_daemon.sh"
echo "Порядок STT: whisper_cpp → vosk → (torch whisper только если WHISPER_TORCH=1)"
