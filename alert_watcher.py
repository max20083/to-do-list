"""Фоновый демон: алерты + голос по F8.

Способы поймать F8 на Arch/Wayland (по приоритету):
1) evdev — если пользователь в группе `input`
2) Unix-сокет — bind в Hyprland/Sway/KDE на press/release скрипты
3) pynput — в основном только X11

Arch-оптимизация (env, см. restart_daemon.sh):
  WHISPER_MODEL=tiny  WHISPER_UNLOAD=1  VOICE_STT=auto  TORCH_NUM_THREADS=2
"""

from __future__ import annotations

import atexit
import os
import select
import socket
import sys
import threading
import time
from pathlib import Path

from alerts import (
    POLL_SECONDS,
    clear_pid,
    is_watcher_running,
    process_due_alerts,
    read_pid,
    show_toast,
    write_pid,
)

SOCK_PATH = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "to-do-f8.sock"


def _apply_arch_defaults() -> None:
    """Лёгкий idle-демон на Arch: whisper.cpp вне процесса, без torch."""
    if not sys.platform.startswith("linux"):
        return
    os.environ.setdefault("WHISPER_MODEL", "tiny")
    os.environ.setdefault("WHISPER_UNLOAD", "1")
    os.environ.setdefault("WHISPER_TORCH", "0")
    os.environ.setdefault("VOICE_STT", "auto")
    os.environ.setdefault("TORCH_NUM_THREADS", "2")
    os.environ.setdefault("OMP_NUM_THREADS", "2")
    os.environ.setdefault("MKL_NUM_THREADS", "2")
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "2")
    os.environ.setdefault("PYTHONUNBUFFERED", "1")


def _alert_loop(stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            process_due_alerts()
        except Exception as exc:  # noqa: BLE001
            print(f"[daemon] alerts: {exc}", file=sys.stderr)
        stop.wait(POLL_SECONDS)


def _run_voice_from_hold(stop_event: threading.Event) -> None:
    # lazy import: не тянуть STT/torch при старте демона
    from voice import VoiceError, apply_voice_command, capture_and_parse

    show_toast("to-do · голос", "F8: слушаю… (отпустите клавишу)")
    try:
        cmd = capture_and_parse(stop_event=stop_event, seconds=20)
        result = apply_voice_command(cmd)
        print(f"[daemon] {result}", file=sys.stderr, flush=True)
    except VoiceError as exc:
        show_toast("to-do · голос", f"Ошибка: {exc}")
    except Exception as exc:  # noqa: BLE001
        show_toast("to-do · голос", f"Сбой: {exc}")


class HoldController:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._recording = False
        self._stop_ev: threading.Event | None = None
        self._thread: threading.Thread | None = None

    def press(self) -> None:
        with self._lock:
            if self._recording:
                return
            self._recording = True
            self._stop_ev = threading.Event()
            self._thread = threading.Thread(
                target=_run_voice_from_hold,
                args=(self._stop_ev,),
                daemon=True,
            )
            self._thread.start()
            print("[daemon] F8 press → record", file=sys.stderr, flush=True)

    def release(self) -> None:
        with self._lock:
            if not self._recording:
                print("[daemon] F8 release (ignored, not recording)", file=sys.stderr, flush=True)
                return
            if self._stop_ev is not None:
                self._stop_ev.set()
            self._recording = False
            self._stop_ev = None
            self._thread = None
            print("[daemon] F8 release → stop", file=sys.stderr, flush=True)


def _socket_loop(stop: threading.Event, ctrl: HoldController) -> None:
    try:
        if SOCK_PATH.exists():
            SOCK_PATH.unlink()
    except OSError:
        pass

    srv = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    srv.bind(str(SOCK_PATH))
    try:
        os.chmod(SOCK_PATH, 0o600)
    except OSError:
        pass
    srv.settimeout(0.5)
    print(f"[daemon] socket control: {SOCK_PATH}", file=sys.stderr)

    while not stop.is_set():
        try:
            data, _ = srv.recvfrom(64)
        except socket.timeout:
            continue
        except OSError:
            break
        msg = data.decode("utf-8", "ignore").strip().lower()
        if msg in {"press", "down", "1"}:
            ctrl.press()
        elif msg in {"release", "up", "0"}:
            ctrl.release()
    try:
        srv.close()
        SOCK_PATH.unlink(missing_ok=True)
    except OSError:
        pass


def _keyboards_evdev():
    from evdev import InputDevice, ecodes, list_devices

    devices = []
    for path in list_devices():
        try:
            dev = InputDevice(path)
        except (OSError, PermissionError):
            continue
        caps = dev.capabilities().get(ecodes.EV_KEY, [])
        if ecodes.KEY_F8 in caps:
            devices.append(dev)
    return devices


def _evdev_loop(stop: threading.Event, ctrl: HoldController) -> bool:
    try:
        from evdev import categorize, ecodes
    except ImportError:
        return False

    devices = _keyboards_evdev()
    if not devices:
        return False

    fds = {dev.fd: dev for dev in devices}
    print("[daemon] evdev F8: " + ", ".join(d.path for d in devices), file=sys.stderr)
    show_toast("to-do", "F8 готов · удерживайте для голоса")

    while not stop.is_set():
        try:
            r, _, _ = select.select(list(fds.keys()), [], [], 0.5)
        except (OSError, ValueError):
            time.sleep(0.5)
            continue
        for fd in r:
            dev = fds.get(fd)
            if dev is None:
                continue
            try:
                for event in dev.read():
                    if event.type != ecodes.EV_KEY:
                        continue
                    key = categorize(event)
                    if getattr(key, "scancode", None) != ecodes.KEY_F8:
                        continue
                    if key.keystate == key.key_down:
                        ctrl.press()
                    elif key.keystate == key.key_up:
                        ctrl.release()
            except OSError:
                continue
    return True


def _pynput_loop(stop: threading.Event, ctrl: HoldController) -> bool:
    try:
        from pynput import keyboard
    except ImportError:
        return False

    def on_press(key) -> None:
        if key == keyboard.Key.f8:
            ctrl.press()

    def on_release(key) -> None:
        if key == keyboard.Key.f8:
            ctrl.release()

    try:
        listener = keyboard.Listener(on_press=on_press, on_release=on_release)
        listener.start()
    except Exception as exc:  # noqa: BLE001
        print(f"[daemon] pynput failed: {exc}", file=sys.stderr)
        return False

    session = os.environ.get("XDG_SESSION_TYPE", "").lower()
    if session == "wayland":
        print("[daemon] Wayland+pynput unreliable; prefer evdev or compositor bind", file=sys.stderr)
    show_toast("to-do", "F8 через pynput (если не сработает — см. hyprland-f8.conf)")

    try:
        while not stop.is_set():
            time.sleep(0.5)
    finally:
        listener.stop()
    return True


def main() -> int:
    _apply_arch_defaults()

    existing = read_pid()
    if existing is not None and existing != os.getpid() and is_watcher_running():
        print(f"daemon already running (pid {existing})", file=sys.stderr)
        return 0

    write_pid()
    atexit.register(clear_pid)

    print(
        "[daemon] arch defaults: "
        f"WHISPER_MODEL={os.environ.get('WHISPER_MODEL')} "
        f"UNLOAD={os.environ.get('WHISPER_UNLOAD')} "
        f"VOICE_STT={os.environ.get('VOICE_STT')}",
        file=sys.stderr,
        flush=True,
    )

    stop = threading.Event()
    ctrl = HoldController()

    threading.Thread(target=_alert_loop, args=(stop,), daemon=True).start()
    # сокет всегда — для биндов WM
    threading.Thread(target=_socket_loop, args=(stop, ctrl), daemon=True).start()

    # F8: Linux → evdev, иначе pynput (Windows / X11)
    used = False
    if sys.platform.startswith("linux"):
        used = _evdev_loop(stop, ctrl)
        if not used:
            show_toast(
                "to-do",
                "Прямой F8 недоступен (нужна группа input).\n"
                "Используй бинд WM → f8_press/f8_release\n"
                "или: sudo usermod -aG input $USER && re-login",
            )
            used = _pynput_loop(stop, ctrl)
    else:
        # Windows: pynput ловит глобальный F8
        used = _pynput_loop(stop, ctrl)

    if not used:
        tip = (
            "Демон активен. Привяжи F8 к f8_press.sh / f8_release.sh"
            if sys.platform.startswith("linux")
            else "Демон активен, но F8 не слушается. Установи: pip install pynput"
        )
        show_toast("to-do", tip)
        try:
            while not stop.is_set():
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass

    stop.set()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
