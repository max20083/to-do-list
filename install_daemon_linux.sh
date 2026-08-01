#!/usr/bin/env bash
# Автозапуск фонового демона to-do на Arch Linux (алерты + F8).
# Запуск: bash install_daemon_linux.sh
#
# Ставит:
#   - xdg autostart .desktop (GNOME/KDE; на Hyprland сам по себе НЕ работает)
#   - systemd --user unit
#   - Hyprland exec-once в startup.conf (если есть)
#   - скрипты F8 в ~/.config/hypr/Scripts/

set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
PYTHON="$(command -v python3)"
AUTOSTART="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
DESKTOP="$AUTOSTART/to-do-daemon.desktop"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
UNIT="$UNIT_DIR/to-do-daemon.service"
HYPR_START="${XDG_CONFIG_HOME:-$HOME/.config}/hypr/startup.conf"
HYPR_SCRIPTS="${XDG_CONFIG_HOME:-$HOME/.config}/hypr/Scripts"
HYPR_BINDS="${XDG_CONFIG_HOME:-$HOME/.config}/hypr/keybinds.conf"

mkdir -p "$AUTOSTART" "$UNIT_DIR"

# autostart через restart (с env), а не сырой python
cat > "$DESKTOP" <<EOF
[Desktop Entry]
Type=Application
Name=to-do daemon
Comment=Task alerts + F8 voice (Arch-optimized)
Exec=$ROOT/restart_daemon.sh
Path=$ROOT
Terminal=false
X-GNOME-Autostart-enabled=true
EOF

# systemd user unit с абсолютным путём к проекту
cat > "$UNIT" <<EOF
[Unit]
Description=to-do list daemon (alerts + F8 voice)
After=graphical-session.target
PartOf=graphical-session.target

[Service]
Type=simple
WorkingDirectory=$ROOT
ExecStart=$PYTHON "$ROOT/alert_watcher.py"
Restart=on-failure
RestartSec=3
Environment=PYTHONUNBUFFERED=1
Environment=WHISPER_MODEL=tiny
Environment=WHISPER_UNLOAD=1
Environment=VOICE_STT=auto
Environment=TORCH_NUM_THREADS=2
Environment=OMP_NUM_THREADS=2
Environment=MKL_NUM_THREADS=2
Environment=XDG_RUNTIME_DIR=%t
Environment=DBUS_SESSION_BUS_ADDRESS=unix:path=%t/bus

[Install]
WantedBy=default.target
EOF

echo "OK: $DESKTOP"
echo "OK: $UNIT"

# --- Hyprland: единственный надёжный автозапуск на Wayland tiling ---
if [[ -f "$HYPR_START" ]]; then
  if ! grep -q 'restart_daemon.sh' "$HYPR_START"; then
    # экранирование пробелов для hyprland
    ESC_ROOT="${ROOT// /\\ }"
    {
      echo ""
      echo "# to-do list: алерты + голос по F8"
      echo "exec-once = ${ESC_ROOT}/restart_daemon.sh"
    } >> "$HYPR_START"
    echo "OK: добавлен exec-once в $HYPR_START"
  else
    echo "OK: exec-once уже есть в $HYPR_START"
  fi
fi

if [[ -d "$(dirname "$HYPR_SCRIPTS")" ]]; then
  mkdir -p "$HYPR_SCRIPTS"
  cp -f "$ROOT/f8_press.sh" "$HYPR_SCRIPTS/todo-f8-press.sh"
  cp -f "$ROOT/f8_release.sh" "$HYPR_SCRIPTS/todo-f8-release.sh"
  # подставить ROOT в press-скрипт на всякий случай
  sed -i "s|^ROOT=.*|ROOT=\"$ROOT\"|" "$HYPR_SCRIPTS/todo-f8-press.sh"
  chmod +x "$HYPR_SCRIPTS/todo-f8-press.sh" "$HYPR_SCRIPTS/todo-f8-release.sh"
  echo "OK: $HYPR_SCRIPTS/todo-f8-*.sh"
fi

if [[ -f "$HYPR_BINDS" ]] && ! grep -q 'todo-f8-press' "$HYPR_BINDS"; then
  {
    echo ""
    echo "# to-do voice (hold F8)"
    echo 'bind = , F8, exec, $scrPath/todo-f8-press.sh #"to-do voice press"'
    echo 'bindr = , F8, exec, $scrPath/todo-f8-release.sh #"to-do voice release"'
  } >> "$HYPR_BINDS"
  echo "OK: F8 binds в $HYPR_BINDS"
else
  echo "OK: F8 binds (уже настроены или нет keybinds.conf)"
fi

if command -v systemctl >/dev/null; then
  systemctl --user daemon-reload || true
  if [[ -f "$HYPR_START" ]]; then
    # Hyprland: только exec-once, иначе два демона дерутся за сокет
    systemctl --user disable --now to-do-daemon.service 2>/dev/null || true
    echo "systemd --user: disabled on Hyprland (используем exec-once)"
  else
    systemctl --user enable --now to-do-daemon.service 2>/dev/null || true
    echo "systemd --user: $(systemctl --user is-active to-do-daemon.service 2>/dev/null || echo n/a)"
  fi
fi

echo "Restarting daemon with session env..."
bash "$ROOT/restart_daemon.sh"

# CLI из любого каталога
if [[ -x "$ROOT/install_cli.sh" ]]; then
  bash "$ROOT/install_cli.sh" || true
fi

if command -v hyprctl >/dev/null; then
  hyprctl reload 2>/dev/null || true
fi

echo
echo "=== Arch / Hyprland ==="
echo "После перезагрузки демон стартует через hypr startup.conf (exec-once)."
echo "F8: бинд Hyprland → socket; плюс evdev если группа input."
echo "Проверка: pgrep -af alert_watcher"
echo
echo "Deps: sudo pacman -S --needed python-rich python-evdev python-pynput \\"
echo "  python-sounddevice libnotify ffmpeg whisper-cpp"
echo "STT (рекомендуется): bash setup_whisper_cpp_arch.sh"
echo "Опционально vosk: bash setup_vosk_arch.sh"
echo "input group: sudo usermod -aG input \$USER && re-login"
