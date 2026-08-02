# to-do list

Minimal **Rust GUI** to-do app with timed alerts and **hold-F8 voice**.

License: [MIT](LICENSE)

## Features

- Compact desktop GUI (egui) — open / close / add tasks
- Timed alerts (`alert_at` in local `db.json`)
- Background Python daemon (alerts + F8 voice, TUI removed)
- Voice: hold **F8** → add / close / close all
- Platforms: **Arch Linux** (Hyprland/Wayland) and **Windows 11** (daemon + voice; GUI is Linux-first)

Local task data (`db.json`) is **not** committed.

## Quick start (Arch)

```bash
sudo pacman -S --needed rust python python-evdev python-pynput \
  python-sounddevice libnotify ffmpeg whisper-cpp

git clone https://github.com/max20083/to-do-list.git
cd to-do-list

sudo usermod -aG input "$USER"   # Wayland F8 via evdev — then re-login

bash setup_whisper_cpp_arch.sh   # ggml-tiny STT (optional but recommended)
bash install_daemon_linux.sh     # Hyprland autostart + F8 binds
bash install_cli.sh              # builds GUI + installs `todo`

todo                             # open GUI
```

## Windows 11

GUI is built for Linux first. On Windows you can still run the Python daemon/voice:

```powershell
winget install Gyan.FFmpeg
cd path\to\to-do-list
Set-ExecutionPolicy -Scope Process Bypass
.\install_watcher_windows.ps1
```

## Voice

| Phrase | Action |
|--------|--------|
| `поставь задачу … на …` | add + alert |
| `закрой задачу …` | close one |
| `закрой все задачи` | close all open |

## CLI

```bash
todo              # GUI
todo daemon       # restart daemon
todo stop
todo status
todo build        # rebuild GUI
```

## Layout

| Path | Role |
|------|------|
| `native/todo-gui/` | Rust GUI |
| `alert_watcher.py` | daemon: alerts + F8 |
| `alerts.py` / `voice.py` | time parse + STT |
| `main.py` | launches GUI (compat) |
| `native/todo-stt/` | whisper.cpp wrapper |
| `install_cli.sh` | build + `~/.local/bin/todo` |

## Memory (Arch)

Idle daemon ~60–70 MiB. Speech uses **whisper.cpp** in a short-lived process. GUI is a separate ~lightweight process.

## Privacy

Do not commit `db.json`. Tasks stay local.
