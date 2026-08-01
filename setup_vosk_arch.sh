#!/usr/bin/env bash
# Скачать лёгкую русскую модель Vosk (~45MB) для Arch.
# После этого демон предпочтёт vosk вместо Whisper → меньше RAM.
set -euo pipefail

DEST="${VOSK_MODEL:-$HOME/.cache/vosk/vosk-model-small-ru}"
URL="https://alphacephei.com/vosk/models/vosk-model-small-ru-0.22.zip"
TMP="$(mktemp -d)"

cleanup() { rm -rf "$TMP"; }
trap cleanup EXIT

if [[ -d "$DEST" && -f "$DEST/am/final.mdl" ]]; then
  echo "OK: модель уже есть: $DEST"
  exit 0
fi

echo "Installing python-vosk (pacman) if available..."
if command -v pacman >/dev/null && ! python3 -c "import vosk" 2>/dev/null; then
  if pacman -Si python-vosk >/dev/null 2>&1; then
    sudo pacman -S --needed --noconfirm python-vosk
  else
    echo "NOTE: python-vosk нет в репо — поставь через paru/yay или pip:"
    echo "  python -m pip install --user vosk"
  fi
fi

mkdir -p "$(dirname "$DEST")"
echo "Downloading $URL ..."
curl -L --fail -o "$TMP/model.zip" "$URL"
unzip -q "$TMP/model.zip" -d "$TMP"
extracted="$(find "$TMP" -maxdepth 1 -type d -name 'vosk-model-small-ru*' | head -1)"
if [[ -z "$extracted" ]]; then
  echo "ERROR: не нашёл распакованную модель" >&2
  exit 1
fi
rm -rf "$DEST"
mv "$extracted" "$DEST"
echo "OK: $DEST"
echo "Перезапусти демон: bash restart_daemon.sh"
echo "Проверка: VOICE_STT=vosk (по умолчанию auto на Linux)"
