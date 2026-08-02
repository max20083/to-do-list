"""Голосовое добавление задач — только по кнопке (без wake-word)."""

from __future__ import annotations

import gc
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import wave
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from alerts import (
    add_task_with_alert,
    close_all_open_tasks,
    close_task_by_name,
    parse_alert_input,
    show_toast,
)

SAMPLE_RATE = 16000
CHANNELS = 1
MAX_SECONDS = 12

# кэш моделей (vosk лёгкий — держим; whisper на Arch обычно выгружаем)
_whisper_model = None
_whisper_model_name: str | None = None
_vosk_model = None
_vosk_model_path: str | None = None


def _is_linux() -> bool:
    return sys.platform.startswith("linux")


def _env_flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off"}


def default_whisper_model() -> str:
    """На Arch/Linux по умолчанию tiny (меньше RAM); иначе base."""
    explicit = os.environ.get("WHISPER_MODEL", "").strip()
    if explicit:
        return explicit
    return "tiny" if _is_linux() else "base"


def _stt_backends() -> list[str]:
    """Порядок STT. Arch: whisper.cpp → vosk → torch whisper (опц.)."""
    pref = os.environ.get("VOICE_STT", "auto").strip().lower()
    if pref in {"vosk", "whisper", "whisper_cpp", "cpp"}:
        mapping = {
            "vosk": ["vosk", "whisper_cpp", "whisper"],
            "whisper": ["whisper", "whisper_cpp", "vosk"],
            "whisper_cpp": ["whisper_cpp", "vosk", "whisper"],
            "cpp": ["whisper_cpp", "vosk", "whisper"],
        }
        return mapping[pref]
    # auto
    if _is_linux():
        # PyTorch whisper только если явно WHISPER_TORCH=1
        if _env_flag("WHISPER_TORCH", default=False):
            return ["whisper_cpp", "vosk", "whisper"]
        return ["whisper_cpp", "vosk"]
    return ["whisper", "vosk"]


def _limit_torch_threads() -> None:
    threads = os.environ.get("TORCH_NUM_THREADS", "2")
    os.environ.setdefault("OMP_NUM_THREADS", threads)
    os.environ.setdefault("MKL_NUM_THREADS", threads)
    os.environ.setdefault("OPENBLAS_NUM_THREADS", threads)
    try:
        import torch

        torch.set_num_threads(max(1, int(threads)))
    except Exception:  # noqa: BLE001
        pass


def _get_whisper_model():
    global _whisper_model, _whisper_model_name
    name = default_whisper_model()
    if _whisper_model is not None and _whisper_model_name == name:
        return _whisper_model
    import whisper

    _limit_torch_threads()
    print(f"[voice] load whisper:{name}", file=sys.stderr, flush=True)
    _whisper_model = whisper.load_model(name)
    _whisper_model_name = name
    return _whisper_model


def unload_whisper() -> None:
    """Сбросить Whisper из RAM (типично после фразы на Arch)."""
    global _whisper_model, _whisper_model_name
    if _whisper_model is None:
        return
    _whisper_model = None
    _whisper_model_name = None
    gc.collect()
    try:
        import torch

        if hasattr(torch, "cuda") and torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:  # noqa: BLE001
        pass
    print("[voice] whisper unloaded", file=sys.stderr, flush=True)


def _get_vosk_model():
    global _vosk_model, _vosk_model_path
    from vosk import Model, SetLogLevel

    model_path = os.environ.get(
        "VOSK_MODEL",
        str(Path.home() / ".cache" / "vosk" / "vosk-model-small-ru"),
    )
    if not Path(model_path).exists():
        return None
    if _vosk_model is not None and _vosk_model_path == model_path:
        return _vosk_model
    SetLogLevel(-1)
    print(f"[voice] load vosk:{model_path}", file=sys.stderr, flush=True)
    _vosk_model = Model(model_path)
    _vosk_model_path = model_path
    return _vosk_model


class VoiceError(Exception):
    """Ошибка записи / распознавания / разбора команды."""


@dataclass
class VoiceCommand:
    action: str  # "add" | "close" | "close_all"
    title: str
    alert_at: datetime | None
    transcript: str


# «поставь задачу {название} на {дата/время}»
_ADD_RE = re.compile(
    r"поставь\s+(?:мне\s+)?задач[уи]\s+(.+?)\s+на\s+(.+)$",
    re.IGNORECASE | re.DOTALL,
)
# «закрой все задачи» / «закрыть все открытые задачи»
_CLOSE_ALL_RE = re.compile(
    r"закр(?:ой|ыть)\s+(?:мне\s+)?все(?:\s+открыт\w*)?\s+задач\w*",
    re.IGNORECASE,
)
# «закрой задачу {название}» / «закрыть задачу …»
_CLOSE_RE = re.compile(
    r"закр(?:ой|ыть)\s+(?:мне\s+)?задач[уи]\s+(.+)$",
    re.IGNORECASE | re.DOTALL,
)


def notify_voice_error(message: str) -> None:
    show_toast("to-do · голос", f"Ошибка: {message}")


def notify_voice_success(title: str, alert_at: datetime | None) -> None:
    if alert_at is None:
        body = f"Задача поставлена: {title}"
    else:
        body = (
            f"Задача поставлена: {title}\n"
            f"алерт: {alert_at.strftime('%H:%M %d.%m.%Y')}"
        )
    show_toast("to-do · голос", body)


def notify_voice_closed(title: str) -> None:
    show_toast("to-do · голос", f"Задача закрыта: {title}")


def notify_voice_closed_all(count: int) -> None:
    if count <= 0:
        show_toast("to-do · голос", "Открытых задач нет")
    else:
        show_toast("to-do · голос", f"Закрыто задач: {count}")


def normalize_spoken_when(text: str) -> str:
    """Лёгкая подчистка куска после «на …» перед parse_alert_input."""
    t = (text or "").strip().lower().replace("ё", "е")
    t = t.replace(",", " ")
    # ASR: падежи дат / месяцев + мусор
    asr_fixes = [
        (r"\bпервую\b", "первое"),
        (r"\bвторую\b", "второе"),
        (r"\bтретью\b", "третье"),
        (r"\bчетвертую\b", "четвертое"),
        (r"\bпятую\b", "пятое"),
        (r"\bшестую\b", "шестое"),
        (r"\bседьмую\b", "седьмое"),
        (r"\bвосьмую\b", "восьмое"),
        (r"\bдевятую\b", "девятое"),
        (r"\bдесятую\b", "десятое"),
        (r"\bсентебр[яе]\b", "сентября"),
        (r"\bсентябр[е]?\b", "сентября"),
        (r"\bагуста\b", "августа"),
        (r"\bдвацать\b", "двадцать"),
        (r"\bтрицать\b", "тридцать"),
        (r"\b(вот|ну|там|типа|значит|как[- ]бы)\b", " "),
    ]
    for pat, repl in asr_fixes:
        t = re.sub(pat, repl, t)
    # «1350» → «13:50»
    def _compact(m: re.Match[str]) -> str:
        d = m.group(1)
        if len(d) == 3:
            h, mi = int(d[0]), int(d[1:])
        else:
            h, mi = int(d[:2]), int(d[2:])
        if 0 <= h <= 23 and 0 <= mi <= 59:
            return f"{h}:{mi:02d}"
        return d

    t = re.sub(r"\b(\d{3,4})\b", _compact, t)
    t = re.sub(r"\s+", " ", t)
    return t.strip()


def normalize_task_title(text: str) -> str:
    """
    Починка типичных ошибок Whisper/ASR в названии задачи.
    Пример: «в поэти в зал» → «пойти в зал»
    """
    t = (text or "").strip().lower().replace("ё", "е")
    t = t.replace(",", " ")
    t = re.sub(r"\s+", " ", t).strip(" .!-")

    # сначала целые фразы (длинные → короткие)
    phrase_fixes = [
        (r"\bв\s+поэти\b", "пойти"),
        (r"\bв\s+поэты\b", "пойти"),
        (r"\bв\s+путь\s+и\b", "пойти"),
        (r"\bв\s+пути\b", "пойти"),
        (r"\bпойди\s+в\s+зал\b", "пойти в зал"),
        (r"\bпойти\s+в\s+заль\b", "пойти в зал"),
        (r"\bпойти\s+в\s+зальчик\b", "пойти в зал"),
        (r"\bпойди\s+на\s+тренировку\b", "пойти на тренировку"),
        (r"\bкупить\s+малако\b", "купить молоко"),
        (r"\bкупить\s+малако\b", "купить молоко"),
        (r"\bвыпить\s+пратеин\b", "выпить протеин"),
        (r"\bвыпить\s+протеин\s+после\s+зала\b", "выпить протеин после зала"),
        (r"\bсделать\s+дэз\b", "сделать дз"),
        (r"\bсделать\s+д з\b", "сделать дз"),
        (r"\bпозвонит[ьб]\b", "позвонить"),
        (r"\bнаписат[ьб]\b", "написать"),
        (r"\bпрочитат[ьб]\b", "прочитать"),
        (r"\bвстретит[ьб]ся\b", "встретиться"),
        (r"\bоплатит[ьб]\b", "оплатить"),
        (r"\bотправь\b", "отправить"),
        (r"\bнапомин\w*\b", "напомнить"),
    ]
    for pattern, repl in phrase_fixes:
        t = re.sub(pattern, repl, t)

    # отдельные слова / опечатки ASR
    word_fixes = {
        "поэти": "пойти",
        "поэты": "пойти",
        "пойди": "пойти",
        "пойдти": "пойти",
        "пуйти": "пойти",
        "пайти": "пойти",
        "пойте": "пойти",
        "заль": "зал",
        "зальчик": "зал",
        "малако": "молоко",
        "малакоу": "молоко",
        "пратеин": "протеин",
        "пратэин": "протеин",
        "трэнировку": "тренировку",
        "тренирофку": "тренировку",
        "встречю": "встречу",
        "встречу": "встречу",
    }
    tokens = t.split()
    tokens = [word_fixes.get(tok, tok) for tok in tokens]
    t = " ".join(tokens)

    # «в пойти в зал» → «пойти в зал»
    t = re.sub(r"^\s*в\s+(пойти|сходить|сгонять|заехать|заехать)\b", r"\1", t)
    t = re.sub(r"\s+", " ", t).strip(" .!-")

    if not t:
        return t
    # аккуратная формулировка: с маленькой, как обычная задача
    return t


def parse_voice_command(transcript: str, now: datetime | None = None) -> VoiceCommand:
    raw = (transcript or "").strip()
    if not raw:
        raise VoiceError("голос не распознан")

    cleaned = re.sub(r"\s+", " ", raw).strip(" .")
    cleaned = _fix_transcript_asr(cleaned)

    if _CLOSE_ALL_RE.search(cleaned):
        return VoiceCommand(
            action="close_all", title="", alert_at=None, transcript=cleaned
        )

    m_close = _CLOSE_RE.search(cleaned)
    if m_close:
        title = normalize_task_title(m_close.group(1))
        if not title:
            raise VoiceError("не услышал название задачи для закрытия")
        return VoiceCommand(
            action="close", title=title, alert_at=None, transcript=cleaned
        )

    m_add = _ADD_RE.search(cleaned)
    if not m_add:
        raise VoiceError(
            "скажите: «поставь задачу … на …», «закрой задачу …» "
            "или «закрой все задачи»"
        )

    title = normalize_task_title(m_add.group(1))
    when_raw = normalize_spoken_when(m_add.group(2))
    if not title:
        raise VoiceError("не услышал название задачи")

    try:
        alert_at = parse_alert_input(when_raw, now=now)
    except ValueError as exc:
        raise VoiceError(f"не понял дату/время («{when_raw}»)") from exc

    if alert_at is None:
        raise VoiceError("не понял дату/время")

    return VoiceCommand(
        action="add", title=title, alert_at=alert_at, transcript=cleaned
    )


def apply_voice_command(cmd: VoiceCommand) -> str:
    """Применить команду к db.json и вернуть короткое описание результата."""
    if cmd.action == "close_all":
        closed = close_all_open_tasks()
        notify_voice_closed_all(len(closed))
        if not closed:
            return "открытых задач нет"
        return f"закрыто: {len(closed)}"

    if cmd.action == "close":
        try:
            real = close_task_by_name(cmd.title)
        except ValueError as exc:
            raise VoiceError(str(exc)) from exc
        notify_voice_closed(real)
        return f"закрыта «{real}»"

    add_task_with_alert(cmd.title, cmd.alert_at)
    notify_voice_success(cmd.title, cmd.alert_at)
    when = (
        cmd.alert_at.strftime("%H:%M %d.%m.%Y") if cmd.alert_at else "без алерта"
    )
    return f"поставлена «{cmd.title}» · {when}"


def _fix_transcript_asr(text: str) -> str:
    """Правки всей фразы до regex (в т.ч. «в поэти»)."""
    t = text.lower().replace("ё", "е")
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"\bпоставь\s+задачу\s+в\s+поэти\b", "поставь задачу пойти", t)
    t = re.sub(r"\bпоставь\s+задачу\s+в\s+поэты\b", "поставь задачу пойти", t)
    t = re.sub(r"\bпоставь\s+задачу\s+поэти\b", "поставь задачу пойти", t)
    t = re.sub(r"\bпоставь\s+задачу\s+пойди\b", "поставь задачу пойти", t)
    t = re.sub(r"\bзакр(?:ой|ыть)\s+задачу\s+в\s+поэти\b", "закрой задачу пойти", t)
    t = re.sub(r"\bзакр(?:ой|ыть)\s+задачу\s+поэти\b", "закрой задачу пойти", t)
    t = re.sub(r"\b(\d{1,2})[.:\-](\d{2})\b", r"\1:\2", t)
    return t


def record_wav(
    path: Path,
    seconds: int = MAX_SECONDS,
    stop_event: threading.Event | None = None,
) -> Path:
    """Запись WAV. stop_event — досрочная остановка (Enter)."""
    stop_event = stop_event or threading.Event()
    errors: list[str] = []

    try:
        return _record_sounddevice(path, seconds, stop_event)
    except Exception as exc:  # noqa: BLE001
        errors.append(f"sounddevice: {exc}")

    try:
        return _record_ffmpeg(path, seconds, stop_event)
    except Exception as exc:  # noqa: BLE001
        errors.append(f"ffmpeg/arecord: {exc}")

    detail = " | ".join(errors)[:300]
    raise VoiceError(
        "микрофон недоступен. На Arch: "
        "sudo pacman -S python-sounddevice pipewire-pulse ffmpeg. "
        f"Детали: {detail}"
    )


def _record_sounddevice(
    path: Path, seconds: int, stop_event: threading.Event
) -> Path:
    import numpy as np
    import sounddevice as sd

    block = max(int(SAMPLE_RATE * 0.1), 1)
    max_blocks = max(int(seconds / 0.1), 1)
    frames: list[bytes] = []

    # RawInputStream надёжнее callback+CallbackStop из другого потока
    with sd.RawInputStream(
        samplerate=SAMPLE_RATE,
        channels=CHANNELS,
        dtype="int16",
        blocksize=block,
    ) as stream:
        for _ in range(max_blocks):
            if stop_event.is_set():
                break
            data, _overflow = stream.read(block)
            frames.append(bytes(data))

    if not frames:
        raise VoiceError("микрофон не дал звук (sounddevice)")

    pcm = b"".join(frames)
    # отсечь почти полную тишину
    arr = np.frombuffer(pcm, dtype=np.int16)
    if arr.size == 0 or int(np.max(np.abs(arr))) < 30:
        raise VoiceError("тишина на микрофоне — проверь вход / mute")

    _write_wav(path, pcm)
    return path


def _record_ffmpeg(
    path: Path, seconds: int, stop_event: threading.Event
) -> Path:
    """Fallback: ffmpeg/arecord с возможностью оборвать по stop_event."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()

    candidates = [
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "pulse", "-i", "default",
            "-t", str(seconds), "-ac", str(CHANNELS), "-ar", str(SAMPLE_RATE),
            "-acodec", "pcm_s16le", str(path),
        ],
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "pipewire", "-i", "default",
            "-t", str(seconds), "-ac", str(CHANNELS), "-ar", str(SAMPLE_RATE),
            "-acodec", "pcm_s16le", str(path),
        ],
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "alsa", "-i", "default",
            "-t", str(seconds), "-ac", str(CHANNELS), "-ar", str(SAMPLE_RATE),
            "-acodec", "pcm_s16le", str(path),
        ],
        [
            "arecord", "-d", str(seconds), "-f", "S16_LE",
            "-r", str(SAMPLE_RATE), "-c", str(CHANNELS), str(path),
        ],
    ]

    last_err = ""
    for cmd in candidates:
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
        except FileNotFoundError:
            last_err = f"{cmd[0]} not found"
            continue

        deadline = time.time() + seconds + 5
        while proc.poll() is None:
            if stop_event.is_set():
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                break
            if time.time() > deadline:
                proc.kill()
                break
            time.sleep(0.05)

        stderr = ""
        if proc.stderr is not None:
            try:
                stderr = proc.stderr.read().decode("utf-8", "ignore")
            except OSError:
                stderr = ""

        if path.exists() and path.stat().st_size > 1000:
            return path

        last_err = stderr.strip() or f"{cmd[0]} exit {proc.returncode}"
        if path.exists():
            try:
                path.unlink()
            except OSError:
                pass

    raise VoiceError(last_err or "запись через ffmpeg/arecord не удалась")


def _write_wav(path: Path, pcm: bytes) -> None:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm)


def transcribe_wav(path: Path) -> str:
    """STT: на Linux whisper.cpp → vosk; torch whisper только с WHISPER_TORCH=1."""
    fake = os.environ.get("VOICE_FAKE_TEXT", "").strip()
    if fake:
        return fake

    errors: list[str] = []
    for backend in _stt_backends():
        try:
            if backend == "whisper_cpp":
                text = _transcribe_whisper_cpp(path)
            elif backend == "vosk":
                text = _transcribe_vosk(path)
            else:
                text = _transcribe_whisper(path)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{backend}: {exc}")
            continue
        if text is not None:
            return text

    hint = (
        "нет STT: bash setup_whisper_cpp_arch.sh "
        "(или sudo pacman -S whisper-cpp + ggml модель). "
        "Запасной: bash setup_vosk_arch.sh / WHISPER_TORCH=1"
    )
    if errors:
        hint = f"{hint} ({'; '.join(errors)})"
    raise VoiceError(hint)


def _whisper_cpp_model_path() -> Path:
    if os.environ.get("WHISPER_CPP_MODEL"):
        return Path(os.environ["WHISPER_CPP_MODEL"])
    name = default_whisper_model()
    if name.endswith(".bin"):
        return Path(name)
    fname = name if name.startswith("ggml-") else f"ggml-{name}.bin"
    cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return cache / "whisper.cpp" / fname


def _find_todo_stt() -> Path | None:
    root = Path(__file__).resolve().parent
    candidates = [
        root / "native" / "bin" / "todo-stt",
        root / "native" / "todo-stt" / "target" / "release" / "todo-stt",
    ]
    env = os.environ.get("TODO_STT_BIN", "").strip()
    if env:
        candidates.insert(0, Path(env))
    for c in candidates:
        if c.is_file() and os.access(c, os.X_OK):
            return c
    return None


def _transcribe_whisper_cpp(path: Path) -> str | None:
    """Распознавание через whisper.cpp (C++) вне Python — без PyTorch в RAM демона."""
    model = _whisper_cpp_model_path()
    if not model.is_file():
        return None

    todo_stt = _find_todo_stt()
    threads = os.environ.get("TORCH_NUM_THREADS", "2")
    env = os.environ.copy()
    env.setdefault("OMP_NUM_THREADS", threads)

    if todo_stt is not None:
        cmd = [
            str(todo_stt),
            "--wav",
            str(path),
            "--lang",
            "ru",
            "--model",
            default_whisper_model(),
        ]
    else:
        cli = os.environ.get("WHISPER_CPP_BIN", "whisper-cli")
        if not shutil_which(cli):
            return None
        cmd = [
            cli,
            "-m",
            str(model),
            "-l",
            "ru",
            "-nt",
            "-np",
            "-t",
            threads,
            str(path),
        ]

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=int(os.environ.get("WHISPER_CPP_TIMEOUT", "120")),
            env=env,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"[voice] whisper_cpp failed: {exc}", file=sys.stderr, flush=True)
        return None

    text = (proc.stdout or "").strip()
    # если звали whisper-cli напрямую — вычистить скобки
    if todo_stt is None and text:
        text = re.sub(r"\[[^\]]*\]", " ", text)
        text = re.sub(r"\s+", " ", text).strip()

    if proc.returncode != 0 and not text:
        err = (proc.stderr or "").strip().splitlines()[-1:] or [""]
        print(f"[voice] whisper_cpp rc={proc.returncode}: {err}", file=sys.stderr, flush=True)
        return None
    return text or None


def shutil_which(cmd: str) -> str | None:
    from shutil import which

    return which(cmd)


def _transcribe_whisper(path: Path) -> str | None:
    try:
        import whisper  # noqa: F401
    except ImportError:
        return None
    model = _get_whisper_model()
    try:
        result = model.transcribe(
            str(path),
            language="ru",
            fp16=False,
            condition_on_previous_text=False,
        )
        return (result.get("text") or "").strip()
    finally:
        if _env_flag("WHISPER_UNLOAD", default=_is_linux()):
            unload_whisper()


def _transcribe_vosk(path: Path) -> str | None:
    try:
        from vosk import KaldiRecognizer
    except ImportError:
        return None

    model = _get_vosk_model()
    if model is None:
        return None

    rec = KaldiRecognizer(model, SAMPLE_RATE)
    rec.SetWords(False)

    import json as _json

    with wave.open(str(path), "rb") as wf:
        while True:
            data = wf.readframes(4000)
            if not data:
                break
            rec.AcceptWaveform(data)
    final = _json.loads(rec.FinalResult())
    return (final.get("text") or "").strip()


def capture_and_parse(
    *,
    seconds: int = MAX_SECONDS,
    stop_event: threading.Event | None = None,
    on_status: Callable[[str], None] | None = None,
) -> VoiceCommand:
    """
    Полный цикл: запись → STT → разбор.
    VOICE_FAKE_TEXT — пропуск микрофона (удобно тестировать на Arch).
    """
    fake = os.environ.get("VOICE_FAKE_TEXT", "").strip()
    if fake:
        if on_status:
            on_status("тестовый режим VOICE_FAKE_TEXT")
        return parse_voice_command(fake)

    if on_status:
        on_status(f"запись до {seconds}с · Enter — стоп")

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        wav_path = Path(tmp.name)

    try:
        record_wav(wav_path, seconds=seconds, stop_event=stop_event)
        if on_status:
            on_status("распознаю речь…")
        transcript = transcribe_wav(wav_path)
        if not transcript:
            raise VoiceError("голос не был расслышан")
        return parse_voice_command(transcript)
    finally:
        try:
            wav_path.unlink(missing_ok=True)
        except OSError:
            pass


def stt_backend_hint() -> str:
    parts = []
    order = "+".join(_stt_backends())
    parts.append(f"order={order}")
    model = _whisper_cpp_model_path()
    if model.is_file() or shutil_which(os.environ.get("WHISPER_CPP_BIN", "whisper-cli")):
        tag = "whisper.cpp"
        if _find_todo_stt():
            tag += "+todo-stt"
        if model.is_file():
            tag += f":{model.name}"
        parts.append(tag)
    try:
        import whisper  # noqa: F401

        if _env_flag("WHISPER_TORCH", default=False) or not _is_linux():
            parts.append(f"torch-whisper:{default_whisper_model()}")
    except ImportError:
        pass
    try:
        import vosk  # noqa: F401

        vosk_path = Path(
            os.environ.get(
                "VOSK_MODEL",
                str(Path.home() / ".cache" / "vosk" / "vosk-model-small-ru"),
            )
        )
        parts.append("vosk" + ("✓" if vosk_path.exists() else "(нет модели)"))
    except ImportError:
        pass
    try:
        import sounddevice  # noqa: F401

        parts.append("sounddevice")
    except ImportError:
        parts.append("ffmpeg/pipewire")
    return ", ".join(parts) if parts else "нет backend"


if __name__ == "__main__":
    samples = [
        "поставь задачу купить молоко на завтра 18:30",
        "Поставь задачу пойти в зал на сегодня 20:00",
        "закрой задачу пойти в зал",
        "закрой задачу купить молоко",
        "закрой все задачи",
        "закрыть все открытые задачи",
        "просто шум без команды",
    ]
    for s in samples:
        try:
            cmd = parse_voice_command(s)
            print("OK ", cmd)
        except VoiceError as e:
            print("ERR", s, "->", e)
    print("backends:", stt_backend_hint())
