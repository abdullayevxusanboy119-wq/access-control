import datetime as dt

from .rules import TASHKENT


def T(text):
    """'12-04 08:50' -> 2026-12-04 08:50 (Toshkent vaqti)."""
    day, clock = text.split()
    month, d = map(int, day.split("-"))
    hh, mm = map(int, clock.split(":"))
    return dt.datetime(2026, month, d, hh, mm, tzinfo=TASHKENT)


def D(text):
    month, d = map(int, text.split("-"))
    return dt.date(2026, month, d)


def fmt(value):
    return None if value is None else value.astimezone(TASHKENT).strftime("%m-%d %H:%M")