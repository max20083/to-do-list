"""Алерты задач: парсинг времени, db.json, Windows toast."""

from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "db.json"
PID_PATH = Path(__file__).resolve().parent / "alert_watcher.pid"
POLL_SECONDS = 20


def load_db(path: Path | None = None) -> list[dict]:
    db = path or DB_PATH
    if not db.exists():
        return []
    with db.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def save_db(data: list[dict], path: Path | None = None) -> None:
    db = path or DB_PATH
    with db.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=3, ensure_ascii=False)


def task_title(item: dict) -> str:
    return next(iter(item))


def task_meta(item: dict) -> dict:
    return item[task_title(item)]


def format_alert(meta: dict) -> str:
    raw = meta.get("alert_at")
    if not raw:
        return "—"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return "—"
    mark = " ✓" if meta.get("alert_sent") else ""
    return dt.strftime("%H:%M %d.%m") + mark


def parse_alert_input(text: str, now: datetime | None = None) -> datetime | None:
    """
    Поддерживает цифровые и разговорные форматы:

      Enter / пусто
      ДД.ММ.ГГГГ ЧЧ:ММ | ДД.ММ ЧЧ:ММ
      сегодня / завтра (+ время)
      ЧЧ:ММ | 18.30 | 18 30
      9 часов вечера | в девять вечера | в 9 вечера
      семь утра | 7 утра | час дня | полдень | полночь
      полседьмого / пол седьмого вечера
      четверть девятого | без четверти восемь
      через час | через 30 минут
      послезавтра …
      третье августа 19.00 | 3 августа в 19:00 | третья августа 19 00
    """
    raw = (text or "").strip().lower().replace("ё", "е")
    if not raw:
        return None

    now = now or datetime.now()

    # строгий цифровой формат до сноса точек
    strict = _parse_strict_dotted_datetime(raw, now)
    if strict is not None:
        return strict

    raw = _normalize_time_text(raw)

    # относительные «через N …»
    rel = _parse_relative(raw, now)
    if rel is not None:
        return rel

    day_offset, rest = _split_day_offset(raw, now)
    base_day = (now + timedelta(days=day_offset)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )

    # «третье августа 19.00» / «3 августа в семь вечера»
    spoken_date = _parse_spoken_calendar(rest, now)
    if spoken_date is not None:
        return spoken_date

    # дата вида ДД.ММ[.ГГГГ] + время
    dated = _parse_dotted_date_time(rest, now)
    if dated is not None:
        return dated

    # только время (в т.ч. разговорное)
    hour, minute = _parse_any_clock(rest)
    dt = base_day.replace(hour=hour, minute=minute)
    # если день не указан явно и время уже прошло — сдвиг на завтра
    if day_offset == 0 and "сегодня" not in raw and dt <= now:
        dt += timedelta(days=1)
    return dt


def _parse_strict_dotted_datetime(text: str, now: datetime) -> datetime | None:
    """ДД.ММ.ГГГГ ЧЧ:ММ / ДД.ММ.ГГГГ / ДД.ММ ЧЧ:ММ / ЧЧ:ММ."""
    t = re.sub(r"\s+", " ", (text or "").strip())
    m = re.match(
        r"^(\d{1,2})\.(\d{1,2})\.(\d{4})\s+(\d{1,2})[:\.](\d{2})$",
        t,
    )
    if m:
        try:
            d, mo, y, h, mi = map(int, m.groups())
            return datetime(y, mo, d, h, mi, 0)
        except ValueError:
            return None
    m = re.match(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})$", t)
    if m:
        try:
            d, mo, y = map(int, m.groups())
            return datetime(y, mo, d, 12, 0, 0)
        except ValueError:
            return None
    m = re.match(r"^(\d{1,2})\.(\d{1,2})\s+(\d{1,2})[:\.](\d{2})$", t)
    if m:
        try:
            d, mo, h, mi = map(int, m.groups())
            return datetime(now.year, mo, d, h, mi, 0)
        except ValueError:
            return None
    m = re.match(r"^(\d{1,2})[:\.](\d{2})$", t)
    if m:
        h, mi = int(m.group(1)), int(m.group(2))
        if not (0 <= h <= 23 and 0 <= mi <= 59):
            return None
        dt = now.replace(hour=h, minute=mi, second=0, microsecond=0)
        if dt <= now:
            dt += timedelta(days=1)
        return dt
    return None


def _normalize_time_text(text: str) -> str:
    t = text.lower().replace("ё", "е")
    # частые ASR / диктовка
    replacements = {
        "час ов": "часов",
        "агуста": "августа",
        "авг уста": "августа",
        "ав г уста": "августа",
        "сентебря": "сентября",
        "сентеберя": "сентября",
        "сентябре": "сентября",
        "сентебре": "сентября",
        "октябр я": "октября",
        "октябре": "октября",
        "ноябр я": "ноября",
        "ноябре": "ноября",
        "декабр я": "декабря",
        "декабре": "декабря",
        "январ я": "января",
        "январе": "января",
        "феврал я": "февраля",
        "феврале": "февраля",
        "марте": "марта",
        "апреле": "апреля",
        "июне": "июня",
        "июле": "июля",
        "трицать": "тридцать",
        "двацать": "двадцать",
        "двацат": "двадцать",
        "трицат": "тридцать",
        "часоф": "часов",
        "минуты": "минут",
        "число": "",
        "числа": "",
    }
    for bad, good in replacements.items():
        t = t.replace(bad, good)

    # падежи порядковых дней → средний род («первую» → «первое»)
    t = _normalize_day_ordinal_words(t)

    # мусор ASR: «сегодня вот 1350»
    t = re.sub(
        r"\b(вот|ну|там|типа|значит|как[- ]бы|ээ+|эм+|это|блин)\b",
        " ",
        t,
    )

    # сохранить ДД.ММ.ГГГГ до сноса точек
    t = re.sub(
        r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b",
        r"DATE_\1_\2_\3",
        t,
    )

    # «1350» / «930» → «13 50» / «9 30»
    def _compact_clock(m: re.Match[str]) -> str:
        digits = m.group(1)
        if len(digits) == 3:
            h, mi = int(digits[0]), int(digits[1:])
        else:
            h, mi = int(digits[:2]), int(digits[2:])
        if 0 <= h <= 23 and 0 <= mi <= 59:
            return f"{h} {mi:02d}"
        return digits

    t = re.sub(r"\b(\d{3,4})\b", _compact_clock, t)

    # «19.00» / «19:00» / «19-00»
    t = re.sub(r"\b(\d{1,2})[.:\-](\d{2})\b", r"\1 \2", t)
    # «1-е» / «1го» / «1-го» сентября
    t = re.sub(r"\b(\d{1,2})\s*[- ]?(?:го|е|ье|ое|ой|ая|ую|ю)\b", r"\1", t)
    t = t.replace(",", " ")
    # оставшиеся точки (не часть времени) — пробел
    t = t.replace(".", " ").replace(":", " ")
    t = re.sub(
        r"\bDATE_(\d{1,2})_(\d{1,2})_(\d{4})\b",
        r"\1 \2 \3",
        t,
    )
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"\bпожалуйста\b", "", t)
    t = re.sub(r"\bпримерно\b", "", t)
    t = re.sub(r"\bгде[- ]то\b", "", t)
    t = re.sub(r"\bоколо\b", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def _normalize_day_ordinal_words(text: str) -> str:
    """Свести падежи порядковых к форме из _DAY_ORDS (обычно «…ое»)."""
    # (день, варианты слова)
    forms: list[tuple[int, tuple[str, ...]]] = [
        (1, ("первое", "первый", "первая", "первого", "первому", "первым", "первом", "первую", "первой")),
        (2, ("второе", "второй", "вторая", "второго", "второму", "вторым", "втором", "вторую", "второй")),
        (3, ("третье", "третий", "третья", "третьего", "третьему", "третьим", "третьем", "третью", "третьей")),
        (4, ("четвертое", "четвертый", "четвертая", "четвертого", "четвертому", "четвертым", "четвертом", "четвертую", "четвертой")),
        (5, ("пятое", "пятый", "пятая", "пятого", "пятому", "пятым", "пятом", "пятую", "пятой")),
        (6, ("шестое", "шестой", "шестая", "шестого", "шестому", "шестым", "шестом", "шестую", "шестой")),
        (7, ("седьмое", "седьмой", "седьмая", "седьмого", "седьмому", "седьмым", "седьмом", "седьмую", "седьмой")),
        (8, ("восьмое", "восьмой", "восьмая", "восьмого", "восьмому", "восьмым", "восьмом", "восьмую", "восьмой")),
        (9, ("девятое", "девятый", "девятая", "девятого", "девятому", "девятым", "девятом", "девятую", "девятой")),
        (10, ("десятое", "десятый", "десятая", "десятого", "десятому", "десятым", "десятом", "десятую", "десятой")),
        (11, ("одиннадцатое", "одиннадцатый", "одиннадцатая", "одиннадцатого", "одиннадцатому", "одиннадцатым", "одиннадцатом", "одиннадцатую", "одиннадцатой")),
        (12, ("двенадцатое", "двенадцатый", "двенадцатая", "двенадцатого", "двенадцатому", "двенадцатым", "двенадцатом", "двенадцатую", "двенадцатой")),
        (13, ("тринадцатое", "тринадцатый", "тринадцатая", "тринадцатого", "тринадцатому", "тринадцатым", "тринадцатом", "тринадцатую", "тринадцатой")),
        (14, ("четырнадцатое", "четырнадцатый", "четырнадцатая", "четырнадцатого", "четырнадцатому", "четырнадцатым", "четырнадцатом", "четырнадцатую", "четырнадцатой")),
        (15, ("пятнадцатое", "пятнадцатый", "пятнадцатая", "пятнадцатого", "пятнадцатому", "пятнадцатым", "пятнадцатом", "пятнадцатую", "пятнадцатой")),
        (16, ("шестнадцатое", "шестнадцатый", "шестнадцатая", "шестнадцатого", "шестнадцатому", "шестнадцатым", "шестнадцатом", "шестнадцатую", "шестнадцатой")),
        (17, ("семнадцатое", "семнадцатый", "семнадцатая", "семнадцатого", "семнадцатому", "семнадцатым", "семнадцатом", "семнадцатую", "семнадцатой")),
        (18, ("восемнадцатое", "восемнадцатый", "восемнадцатая", "восемнадцатого", "восемнадцатому", "восемнадцатым", "восемнадцатом", "восемнадцатую", "восемнадцатой")),
        (19, ("девятнадцатое", "девятнадцатый", "девятнадцатая", "девятнадцатого", "девятнадцатому", "девятнадцатым", "девятнадцатом", "девятнадцатую", "девятнадцатой")),
        (20, ("двадцатое", "двадцатый", "двадцатая", "двадцатого", "двадцатому", "двадцатым", "двадцатом", "двадцатую", "двадцатой")),
        (30, ("тридцатое", "тридцатый", "тридцатая", "тридцатого", "тридцатому", "тридцатым", "тридцатом", "тридцатую", "тридцатой")),
    ]
    # каноническая форма для словаря
    canon = {
        1: "первое",
        2: "второе",
        3: "третье",
        4: "четвертое",
        5: "пятое",
        6: "шестое",
        7: "седьмое",
        8: "восьмое",
        9: "девятое",
        10: "десятое",
        11: "одиннадцатое",
        12: "двенадцатое",
        13: "тринадцатое",
        14: "четырнадцатое",
        15: "пятнадцатое",
        16: "шестнадцатое",
        17: "семнадцатое",
        18: "восемнадцатое",
        19: "девятнадцатое",
        20: "двадцатое",
        30: "тридцатое",
    }
    t = text
    # длинные формы раньше коротких
    for day, variants in forms:
        target = canon[day]
        for word in sorted(set(variants), key=len, reverse=True):
            if word == target:
                continue
            t = re.sub(rf"\b{word}\b", target, t)
    return t


_DAY_WORDS = {
    "сегодня": 0,
    "завтра": 1,
    "послезавтра": 2,
}


def _split_day_offset(text: str, now: datetime) -> tuple[int, str]:
    t = text.strip()
    for word, offset in _DAY_WORDS.items():
        if t == word or t.startswith(word + " "):
            return offset, t[len(word) :].strip()
    # «в понедельник» и т.п. — ближайший такой день
    weekdays = {
        "понедельник": 0,
        "вторник": 1,
        "среду": 2,
        "среда": 2,
        "четверг": 3,
        "пятницу": 4,
        "пятница": 4,
        "субботу": 5,
        "суббота": 5,
        "воскресенье": 6,
    }
    m = re.match(
        r"(?:в\s+)?(понедельник|вторник|среду|среда|четверг|пятницу|пятница|субботу|суббота|воскресенье)\s*(.*)$",
        t,
    )
    if m:
        target = weekdays[m.group(1)]
        delta = (target - now.weekday()) % 7
        if delta == 0:
            delta = 7
        return delta, m.group(2).strip()
    return 0, t


def _parse_relative(text: str, now: datetime) -> datetime | None:
    t = text.strip()
    if t in {"через час", "час спустя"}:
        return (now + timedelta(hours=1)).replace(second=0, microsecond=0)
    if t in {"через полчаса", "через пол часа"}:
        return (now + timedelta(minutes=30)).replace(second=0, microsecond=0)

    m = re.match(
        r"через\s+(\d+)\s*(мин(?:ут[уы]?)?|час(?:а|ов)?|ч)?\s*$",
        t,
    )
    if not m:
        return None
    n = int(m.group(1))
    unit = m.group(2) or "мин"
    if unit.startswith("час") or unit == "ч":
        return (now + timedelta(hours=n)).replace(second=0, microsecond=0)
    return (now + timedelta(minutes=n)).replace(second=0, microsecond=0)


_MONTHS = {
    "января": 1,
    "январь": 1,
    "январе": 1,
    "февраля": 2,
    "февраль": 2,
    "феврале": 2,
    "марта": 3,
    "март": 3,
    "марте": 3,
    "апреля": 4,
    "апрель": 4,
    "апреле": 4,
    "мая": 5,
    "май": 5,
    "мае": 5,
    "июня": 6,
    "июнь": 6,
    "июне": 6,
    "июля": 7,
    "июль": 7,
    "июле": 7,
    "августа": 8,
    "август": 8,
    "августе": 8,
    "агуста": 8,
    "сентября": 9,
    "сентябрь": 9,
    "сентябре": 9,
    "сентебря": 9,
    "сентебре": 9,
    "октября": 10,
    "октябрь": 10,
    "октябре": 10,
    "ноября": 11,
    "ноябрь": 11,
    "ноябре": 11,
    "декабря": 12,
    "декабрь": 12,
    "декабре": 12,
}

# порядковые числительные дня (все частые падежи; нормализация тоже сводит к «…ое»)
_DAY_ORDS = {
    "первое": 1,
    "первый": 1,
    "первая": 1,
    "первого": 1,
    "первую": 1,
    "первой": 1,
    "первому": 1,
    "второе": 2,
    "второй": 2,
    "вторая": 2,
    "второго": 2,
    "вторую": 2,
    "второму": 2,
    "третье": 3,
    "третий": 3,
    "третья": 3,
    "третьего": 3,
    "третью": 3,
    "третьей": 3,
    "третьему": 3,
    "четвертое": 4,
    "четвертый": 4,
    "четвертая": 4,
    "четвертого": 4,
    "четвертую": 4,
    "четвертой": 4,
    "пятое": 5,
    "пятый": 5,
    "пятая": 5,
    "пятого": 5,
    "пятую": 5,
    "пятой": 5,
    "шестое": 6,
    "шестой": 6,
    "шестая": 6,
    "шестого": 6,
    "шестую": 6,
    "седьмое": 7,
    "седьмой": 7,
    "седьмая": 7,
    "седьмого": 7,
    "седьмую": 7,
    "восьмое": 8,
    "восьмой": 8,
    "восьмая": 8,
    "восьмого": 8,
    "восьмую": 8,
    "девятое": 9,
    "девятый": 9,
    "девятая": 9,
    "девятого": 9,
    "девятую": 9,
    "десятое": 10,
    "десятый": 10,
    "десятая": 10,
    "десятого": 10,
    "десятую": 10,
    "одиннадцатое": 11,
    "одиннадцатый": 11,
    "одиннадцатая": 11,
    "одиннадцатого": 11,
    "одиннадцатую": 11,
    "двенадцатое": 12,
    "двенадцатый": 12,
    "двенадцатая": 12,
    "двенадцатого": 12,
    "двенадцатую": 12,
    "тринадцатое": 13,
    "тринадцатый": 13,
    "тринадцатая": 13,
    "тринадцатого": 13,
    "тринадцатую": 13,
    "четырнадцатое": 14,
    "четырнадцатый": 14,
    "четырнадцатая": 14,
    "четырнадцатого": 14,
    "четырнадцатую": 14,
    "пятнадцатое": 15,
    "пятнадцатый": 15,
    "пятнадцатая": 15,
    "пятнадцатого": 15,
    "пятнадцатую": 15,
    "шестнадцатое": 16,
    "шестнадцатый": 16,
    "шестнадцатая": 16,
    "шестнадцатого": 16,
    "шестнадцатую": 16,
    "семнадцатое": 17,
    "семнадцатый": 17,
    "семнадцатая": 17,
    "семнадцатого": 17,
    "семнадцатую": 17,
    "восемнадцатое": 18,
    "восемнадцатый": 18,
    "восемнадцатая": 18,
    "восемнадцатого": 18,
    "восемнадцатую": 18,
    "девятнадцатое": 19,
    "девятнадцатый": 19,
    "девятнадцатая": 19,
    "девятнадцатого": 19,
    "девятнадцатую": 19,
    "двадцатое": 20,
    "двадцатый": 20,
    "двадцатая": 20,
    "двадцатого": 20,
    "двадцатую": 20,
    "тридцатое": 30,
    "тридцатый": 30,
    "тридцатая": 30,
    "тридцатого": 30,
    "тридцатую": 30,
}


def _parse_day_token(token: str) -> int | None:
    token = token.strip().lower().replace("ё", "е")
    token = _normalize_day_ordinal_words(token)
    token = re.sub(r"-(?:е|го|ье|ую|ю|й|я|ое|ая)$", "", token)
    if token.isdigit():
        day = int(token)
        return day if 1 <= day <= 31 else None
    if token in _DAY_ORDS:
        return _DAY_ORDS[token]
    # «двадцать третье» / «двадцать первую»
    m = re.match(r"^(двадцать|тридцать)\s+([а-я]+)$", token)
    if m:
        base = 20 if m.group(1) == "двадцать" else 30
        ones = _DAY_ORDS.get(m.group(2)) or _NUM_WORDS.get(m.group(2))
        if ones is not None and 1 <= ones <= 9:
            return base + ones
    return None


def _parse_spoken_calendar(text: str, now: datetime) -> datetime | None:
    """«третье августа 19 00», «первую сентября», «3 августа в семь вечера»."""
    t = text.strip()
    if not t:
        return None
    t = re.sub(r"^(?:на|к)\s+", "", t)

    months_alt = "|".join(sorted(_MONTHS.keys(), key=len, reverse=True))
    # день: «третье» | «3» | «двадцать третье» | «двадцать первую»
    m = re.match(
        rf"^(?:(\d{{1,2}})|((?:двадцать|тридцать)\s+[а-я]+)|([а-я]+))"
        rf"(?:\s+числ[ао])?"
        rf"\s+({months_alt})"
        rf"(?:\s+(\d{{4}}))?"
        rf"(?:\s+в)?"
        rf"\s*(.*)$",
        t,
    )
    if not m:
        return None

    if m.group(1):
        day = int(m.group(1))
    elif m.group(2):
        day = _parse_day_token(m.group(2))
    else:
        day = _parse_day_token(m.group(3) or "")
    if day is None or not (1 <= day <= 31):
        return None

    month = _MONTHS[m.group(4)]
    year = int(m.group(5)) if m.group(5) else now.year
    rest = (m.group(6) or "").strip()

    if not rest:
        # только дата — полдень по умолчанию
        hour, minute = 12, 0
    else:
        try:
            hour, minute = _parse_any_clock(rest)
        except ValueError:
            return None

    try:
        dt = datetime(year, month, day, hour, minute, 0)
    except ValueError:
        return None

    # если дата без года уже прошла в этом году — следующий год
    if m.group(5) is None and dt < now.replace(second=0, microsecond=0):
        try:
            dt = datetime(year + 1, month, day, hour, minute, 0)
        except ValueError:
            pass
    return dt


def _parse_dotted_date_time(text: str, now: datetime) -> datetime | None:
    """ДД ММ [ГГГГ] ЧЧ ММ  (точки уже убраны нормализацией)."""
    m = re.match(
        r"^(\d{1,2})\s+(\d{1,2})(?:\s+(\d{2,4}))?\s+(.+)$",
        text,
    )
    if not m:
        return None
    # отличить «9 30» (время) от «01 08 18 30» (дата): если 3-й токен год или остаток — время
    day, month = int(m.group(1)), int(m.group(2))
    if not (1 <= day <= 31 and 1 <= month <= 12):
        return None
    year_s, rest = m.group(3), m.group(4)
    # «18 30» как время без даты уже обрабатывается иначе;
    # считаем датой только если есть год ИЛИ rest похож на время и day/month правдоподобны
    # эвристика: если group3 — год (2026) или rest содержит словесное время
    if year_s is None:
        # без года: «1 8 18 30» → day=1 month=8 rest=18 30 — ok
        # но «9 30 вечера» попадёт сюда day=9 month=30 — отсеем
        if month > 12:
            return None
        year = now.year
    else:
        year = int(year_s)
        if year < 100:
            year += 2000
    try:
        hour, minute = _parse_any_clock(rest)
        return datetime(year, month, day, hour, minute, 0)
    except ValueError:
        return None


_NUM_WORDS = {
    "ноль": 0,
    "час": 1,
    "один": 1,
    "одна": 1,
    "одну": 1,
    "два": 2,
    "две": 2,
    "три": 3,
    "четыре": 4,
    "пять": 5,
    "шесть": 6,
    "семь": 7,
    "восемь": 8,
    "девять": 9,
    "десять": 10,
    "одиннадцать": 11,
    "двенадцать": 12,
    "тринадцать": 13,
    "четырнадцать": 14,
    "пятнадцать": 15,
    "шестнадцать": 16,
    "семнадцать": 17,
    "восемнадцать": 18,
    "девятнадцать": 19,
    "двадцать": 20,
    "тридцать": 30,
    "сорок": 40,
    "пятьдесят": 50,
}

_ORD_GEN = {
    "первого": 1,
    "второго": 2,
    "третьего": 3,
    "четвертого": 4,
    "пятого": 5,
    "шестого": 6,
    "седьмого": 7,
    "восьмого": 8,
    "девятого": 9,
    "десятого": 10,
    "одиннадцатого": 11,
    "двенадцатого": 12,
}


def _word_or_int(token: str) -> int | None:
    token = token.strip().lower().replace("ё", "е")
    if token.isdigit():
        return int(token)
    return _NUM_WORDS.get(token)


def _parse_any_clock(text: str) -> tuple[int, int]:
    """Извлечь (hour, minute) из цифрового или разговорного описания времени."""
    t = _normalize_time_text(text)
    t = re.sub(r"^\s*в\s+", "", t)
    t = re.sub(r"^\s*на\s+", "", t)
    t = t.strip()
    if not t:
        raise ValueError("пустое время")

    if t in {"полдень", "в полдень"}:
        return 12, 0
    if t in {"полночь", "в полночь", "полуночь"}:
        return 0, 0

    # ЧЧ:ММ уже нормализовано в «чч мм»
    m = re.match(r"^(\d{1,2})\s+(\d{2})$", t)
    if m:
        h, mi = int(m.group(1)), int(m.group(2))
        if 0 <= h <= 23 and 0 <= mi <= 59:
            return h, mi

    # «18 часов 30 минут» / «9 часов вечера» / «18 часов»
    m = re.match(
        r"^(\d{1,2}|[а-я]+)\s*(?:час(?:а|ов)?|ч)?\s*"
        r"(?:(\d{1,2}|[а-я]+)\s*минут(?:а|ы)?)?\s*"
        r"(утра|утром|дня|днем|вечера|вечером|ночи|ночью)?\s*$",
        t,
    )
    if m and m.group(1):
        h = _word_or_int(m.group(1))
        mi = _word_or_int(m.group(2)) if m.group(2) else 0
        period = m.group(3)
        if h is not None and mi is not None:
            return _apply_period(h, mi, period)

    # период без явного часа: «вечером» / «утром»
    alone = {
        "утром": (9, 0),
        "днем": (14, 0),
        "вечером": (19, 0),
        "ночью": (23, 0),
    }
    if t in alone:
        return alone[t]

    # «девять вечера» / «9 вечера» / «в 9 вечера»
    m = re.match(
        r"^(\d{1,2}|[а-я]+)\s*(утра|утром|дня|днем|вечера|вечером|ночи|ночью)\s*$",
        t,
    )
    if m:
        h = _word_or_int(m.group(1))
        if h is not None:
            return _apply_period(h, 0, m.group(2))

    # «полседьмого» / «пол седьмого вечера»
    m = re.match(
        r"^пол\s*([а-я]+го|\d{1,2})\s*(утра|утром|дня|днем|вечера|вечером|ночи|ночью)?\s*$",
        t,
    )
    if m:
        ord_h = _ORD_GEN.get(m.group(1)) or _word_or_int(m.group(1))
        if ord_h is not None and 1 <= ord_h <= 12:
            # пол X-го = (X-1):30
            h = ord_h - 1 if ord_h > 1 else 12
            return _apply_period(h, 30, m.group(2))

    # «четверть девятого [вечера]» → 8:15
    m = re.match(
        r"^четверть\s+([а-я]+го|\d{1,2})\s*(утра|утром|дня|днем|вечера|вечером|ночи|ночью)?\s*$",
        t,
    )
    if m:
        ord_h = _ORD_GEN.get(m.group(1)) or _word_or_int(m.group(1))
        if ord_h is not None and 1 <= ord_h <= 12:
            h = ord_h - 1 if ord_h > 1 else 12
            return _apply_period(h, 15, m.group(2))

    # «без четверти восемь» / «без пятнадцати 9 вечера»
    m = re.match(
        r"^без\s+(четверти|пятнадцати|десяти|пяти|\d+)\s+"
        r"(\d{1,2}|[а-я]+)\s*(утра|утром|дня|днем|вечера|вечером|ночи|ночью)?\s*$",
        t,
    )
    if m:
        how = m.group(1)
        minus = {"четверти": 15, "пятнадцати": 15, "десяти": 10, "пяти": 5}.get(how)
        if minus is None:
            minus = int(how) if how.isdigit() else None
        h = _word_or_int(m.group(2))
        if minus is not None and h is not None:
            # без N до H → (H-1):(60-N)
            base_h = h - 1 if h > 0 else 23
            if h == 0:
                base_h = 23
            elif 1 <= h <= 12:
                # ещё применим период к «целевому» часу, затем вычтем
                target_h, _ = _apply_period(h, 0, m.group(3))
                total = target_h * 60 - minus
                if total < 0:
                    total += 24 * 60
                return total // 60, total % 60
            return base_h, 60 - minus

    # чистое число часа «18» / «девять»
    h = _word_or_int(t)
    if h is not None and 0 <= h <= 23:
        return h, 0

    raise ValueError(f"некорректное время: {text}")


def _apply_period(hour: int, minute: int, period: str | None) -> tuple[int, int]:
    """12-часовой час + утра/дня/вечера/ночи → 24h."""
    if minute < 0 or minute > 59:
        raise ValueError("минуты")
    h = hour
    p = (period or "").replace("ё", "е")

    if not p:
        if not (0 <= h <= 23):
            raise ValueError("час")
        return h, minute

    # нормализуем 0..12
    if h == 0:
        h = 12
    if not (1 <= h <= 12):
        # уже 24h цифра с периодом — игнор периода мягко
        if 0 <= hour <= 23:
            return hour, minute
        raise ValueError("час")

    if p in {"утра", "утром"}:
        h24 = 0 if h == 12 else h
    elif p in {"дня", "днем"}:
        h24 = 12 if h == 12 else h + 12
    elif p in {"вечера", "вечером"}:
        # 1–4 вечера редко, но 9 вечера = 21; 12 вечера ≈ 0
        h24 = 0 if h == 12 else h + 12
    elif p in {"ночи", "ночью"}:
        h24 = 0 if h == 12 else h  # 2 ночи = 02:00
    else:
        h24 = h

    return h24, minute


def _looks_like_hm(text: str) -> bool:
    try:
        _parse_hm(text)
        return True
    except ValueError:
        return False


def _parse_hm(text: str) -> tuple[int, int]:
    text = text.strip()
    if ":" in text:
        h_s, m_s = text.split(":", 1)
        hour, minute = int(h_s), int(m_s)
    elif re.match(r"^\d{1,2}\s+\d{2}$", text):
        h_s, m_s = text.split()
        hour, minute = int(h_s), int(m_s)
    else:
        raise ValueError("нужно ЧЧ:ММ")
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("некорректное время")
    return hour, minute


def build_task_payload(
    title: str,
    *,
    is_valid: bool = True,
    alert_at: datetime | None = None,
    alert_sent: bool = False,
    extra: dict | None = None,
) -> dict:
    meta: dict = {"is_valid": is_valid}
    if extra:
        meta.update(extra)
    if alert_at is not None:
        meta["alert_at"] = alert_at.replace(second=0, microsecond=0).isoformat(
            timespec="seconds"
        )
        meta["alert_sent"] = alert_sent
    elif "alert_at" in meta and meta["alert_at"] is None:
        meta.pop("alert_at", None)
        meta.pop("alert_sent", None)
    return {title: meta}


def rename_preserving_alerts(old_item: dict, new_title: str) -> dict:
    old_meta = dict(task_meta(old_item))
    old_meta["is_valid"] = True
    return {new_title: old_meta}


def due_open_tasks(
    data: list[dict] | None = None,
    now: datetime | None = None,
) -> list[tuple[int, str, dict]]:
    """Список (index_in_db, title, meta) открытых задач, по которым пора алерт."""
    now = now or datetime.now()
    data = data if data is not None else load_db()
    due: list[tuple[int, str, dict]] = []
    for idx, item in enumerate(data):
        title = task_title(item)
        meta = item[title]
        if meta.get("is_valid") is not True:
            continue
        raw = meta.get("alert_at")
        if not raw or meta.get("alert_sent") is True:
            continue
        try:
            when = datetime.fromisoformat(raw)
        except ValueError:
            continue
        if when <= now:
            due.append((idx, title, meta))
    return due


def mark_alert_sent(db_index: int, path: Path | None = None) -> None:
    db = path or DB_PATH
    data = load_db(db)
    item = data[db_index]
    title = task_title(item)
    item[title]["alert_sent"] = True
    save_db(data, db)


def show_toast(title: str, body: str) -> None:
    if sys.platform.startswith("win"):
        try:
            from winotify import Notification, audio

            toast = Notification(
                app_id="to-do",
                title=title,
                msg=body,
                duration="short",
            )
            toast.set_audio(audio.Default, loop=False)
            toast.show()
            return
        except Exception as exc:  # noqa: BLE001
            print(f"[alerts] toast failed: {exc}", file=sys.stderr)

    # Arch / Linux: libnotify
    try:
        import shutil
        import subprocess

        if shutil.which("notify-send"):
            subprocess.run(
                [
                    "notify-send",
                    "-a",
                    "to-do",
                    "-u",
                    "normal",
                    "-t",
                    "5000",
                    title,
                    body,
                ],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return
    except Exception as exc:  # noqa: BLE001
        print(f"[alerts] notify-send failed: {exc}", file=sys.stderr)

    print(f"[to-do alert] {title}: {body}")


def find_open_task_index(name: str, data: list[dict] | None = None) -> tuple[int, str]:
    """Найти открытую задачу по названию (точное / вхождение / fuzzy)."""
    from difflib import SequenceMatcher

    data = data if data is not None else load_db()
    needle = re.sub(r"\s+", " ", (name or "").strip().lower().replace("ё", "е"))
    if not needle:
        raise ValueError("пустое название")

    candidates: list[tuple[float, int, str]] = []
    for idx, item in enumerate(data):
        title = task_title(item)
        meta = item[title]
        if meta.get("is_valid") is not True:
            continue
        hay = title.strip().lower().replace("ё", "е")
        if hay == needle:
            return idx, title
        score = SequenceMatcher(None, needle, hay).ratio()
        if needle in hay or hay in needle:
            score = max(score, 0.82)
        candidates.append((score, idx, title))

    if not candidates:
        raise ValueError(f"нет открытых задач вроде «{name}»")

    candidates.sort(reverse=True)
    best_score, best_idx, best_title = candidates[0]
    if best_score < 0.55:
        raise ValueError(f"не нашёл задачу «{name}»")
    return best_idx, best_title


def close_task_by_name(name: str, path: Path | None = None) -> str:
    """Закрыть открытую задачу по имени. Возвращает фактическое название."""
    db = path or DB_PATH
    data = load_db(db)
    idx, title = find_open_task_index(name, data)
    meta = data[idx][title]
    meta["is_valid"] = False
    # уже закрываем — алерт больше не нужен
    meta["alert_sent"] = True
    save_db(data, db)
    return title


def close_all_open_tasks(path: Path | None = None) -> list[str]:
    """Закрыть все открытые задачи. Возвращает список закрытых названий."""
    db = path or DB_PATH
    data = load_db(db)
    closed: list[str] = []
    for item in data:
        title = task_title(item)
        meta = item[title]
        if meta.get("is_valid") is not True:
            continue
        meta["is_valid"] = False
        meta["alert_sent"] = True
        closed.append(title)
    if closed:
        save_db(data, db)
    return closed


def add_task_with_alert(
    title: str,
    alert_at: datetime | None = None,
    path: Path | None = None,
) -> dict:
    """Добавить открытую задачу в db.json."""
    db = path or DB_PATH
    data = load_db(db)
    item = build_task_payload(
        title, is_valid=True, alert_at=alert_at, alert_sent=False
    )
    data.append(item)
    save_db(data, db)
    return item


def notify_task(task_name: str, alert_at: str | None = None) -> None:
    when = ""
    if alert_at:
        try:
            when = datetime.fromisoformat(alert_at).strftime("%H:%M %d.%m.%Y")
        except ValueError:
            when = alert_at
    body = task_name if not when else f"{task_name}\nвремя: {when}"
    show_toast("to-do", body)


def process_due_alerts(path: Path | None = None) -> int:
    """Отправить все просроченные алерты. Возвращает число отправленных."""
    db = path or DB_PATH
    data = load_db(db)
    due = due_open_tasks(data)
    sent = 0
    for idx, title, meta in due:
        notify_task(title, meta.get("alert_at"))
        data[idx][title]["alert_sent"] = True
        sent += 1
    if sent:
        save_db(data, db)
    return sent


def write_pid(pid: int | None = None) -> None:
    PID_PATH.write_text(str(pid or os.getpid()), encoding="utf-8")


def clear_pid() -> None:
    try:
        PID_PATH.unlink(missing_ok=True)
    except OSError:
        pass


def read_pid() -> int | None:
    if not PID_PATH.exists():
        return None
    try:
        return int(PID_PATH.read_text(encoding="utf-8").strip())
    except ValueError:
        return None


def is_watcher_running() -> bool:
    pid = read_pid()
    if pid is None:
        return False
    if sys.platform.startswith("win"):
        # os.kill(pid, 0) works on Windows for existence check in modern Python
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            clear_pid()
            return False
    # Linux: check /proc
    if Path(f"/proc/{pid}").exists():
        return True
    clear_pid()
    return False


def ensure_watcher_started() -> bool:
    """Запустить watcher в фоне, если ещё не бежит. True если уже/успешно запущен."""
    if is_watcher_running():
        return True

    watcher = Path(__file__).resolve().parent / "alert_watcher.py"
    if not watcher.exists():
        return False

    try:
        import subprocess

        if sys.platform.startswith("win"):
            exe = sys.executable
            if exe.lower().endswith("python.exe"):
                pythonw = exe[:-10] + "pythonw.exe"
                if Path(pythonw).exists():
                    exe = pythonw
            creation = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            subprocess.Popen(
                [exe, str(watcher)],
                cwd=str(watcher.parent),
                creationflags=creation,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                close_fds=True,
            )
        else:
            subprocess.Popen(
                [sys.executable, str(watcher)],
                cwd=str(watcher.parent),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
            )
        return True
    except OSError:
        return False
