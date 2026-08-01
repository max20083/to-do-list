# to-do list

TUI to-do app with timed alerts and **hold-F8 voice commands**.

License: [MIT](LICENSE)

## Features

- Full-screen Rich TUI (menu 1–7)
- Timed alerts (`alert_at` in local `db.json`)
- Background daemon (alerts work with TUI closed)
- Voice: hold **F8** → add / close / close all
- Platforms: **Arch Linux** (Hyprland/Wayland) and **Windows 11**

Local task data (`db.json`) is **not** committed.

## Quick start

### Arch Linux

```bash
sudo pacman -S --needed python python-rich python-evdev python-pynput \
  python-sounddevice libnotify ffmpeg whisper-cpp

git clone https://github.com/max20083/to-do-list.git
cd to-do-list

# F8 via evdev on Wayland
sudo usermod -aG input "$USER"   # then log out/in

bash setup_whisper_cpp_arch.sh   # ggml-tiny + optional Rust helper
bash install_daemon_linux.sh     # Hyprland exec-once + F8 binds
bash install_cli.sh              # `todo` command from any directory

todo                             # open TUI
```

### Windows 11

```powershell
# Python 3.11+ (Add to PATH), then:
winget install Gyan.FFmpeg

cd path\to\to-do-list
Set-ExecutionPolicy -Scope Process Bypass
.\install_watcher_windows.ps1
python main.py
```

## Voice commands

| Phrase | Action |
|--------|--------|
| `поставь задачу … на …` | add task + alert |
| `закрой задачу …` | close one task |
| `закрой все задачи` | close all open tasks |

Fake mic (tests):

```bash
VOICE_FAKE_TEXT='поставь задачу тест на через 2 минуты' python3 main.py
```

## Memory (Arch)

Idle daemon is typically **~60–70 MiB**. Speech uses **whisper.cpp** in a short-lived process (not PyTorch in the daemon). Set `WHISPER_TORCH=1` only if you want the old Python Whisper backend.

## CLI

```bash
todo              # TUI
todo daemon       # restart daemon
todo stop
todo status
```

## Layout

| Path | Role |
|------|------|
| `main.py` | TUI |
| `alerts.py` | time parsing, db, toasts |
| `voice.py` | record + STT + commands |
| `alert_watcher.py` | daemon |
| `native/todo-stt/` | Rust wrapper around `whisper-cli` |
| `setup_whisper_cpp_arch.sh` | Arch STT setup |
| `install_daemon_linux.sh` | Linux autostart |
| `install_watcher_windows.ps1` | Windows startup |
| `install_cli.sh` | install `todo` into `~/.local/bin` |

## Branches

| Branch | Notes |
|--------|--------|
| `main` | public default |
| `arch` | same codebase; Arch-focused docs historically |
| `windows-11` | Windows-oriented README historically |

Prefer **`main`** for new clones.

## Privacy

Do not commit `db.json`. After cloning, your tasks stay local only.
