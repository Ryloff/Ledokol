import os
import re
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

MSK = ZoneInfo("Europe/Moscow")
DEMO = os.environ.get("BI_DEMO", "").lower() in {"1", "true"} or not os.environ.get("BI_DATABASE_URL")
SALES = "analytics.sales_feed" if DEMO else "analytics.sales"
QUARTER_HOUR = r"\b(?:каждые|по|с шагом(?: в)?)\s+15\s+мин(?:ут\w*)?\b"
WINDOW_WORDS = re.compile(r"\b(?:час(?:а|ов|у)?|минут\w*|мин|полчаса|сутки|почасов\w*|поминут\w*)\b|\d:\d\d")
ZONE = re.compile(r"\b(?:по\s+(?:мск|москве|московскому времени)|мск|msk|московск\w+ времен\w*)\b")
COUNT = {"один": 1, "одну": 1, "два": 2, "две": 2, "три": 3, "четыре": 4,
         "пять": 5, "шесть": 6, "семь": 7, "восемь": 8, "десять": 10, "двенадцать": 12}
CLOCK = re.compile(r"\b(?:с\s*)?(\d{1,2})(?::(\d\d))?\s*(?:до|по|[-–—])\s*(\d{1,2})(?::(\d\d))?(?:\s+час(?:ов|а)?)?\b")
ROLLING = re.compile(rf"\b(?:за\s+|за\s+прошедш\w+\s+)?(?:последн\w+\s+|прошедш\w+\s+|минувш\w+\s+)?"
                     rf"(?:(\d+|{'|'.join(COUNT)})\s*)?(час(?:а|ов)?|минут[ыуа]?|мин|полчаса|сутки)\b")


def moscow_now():
    return datetime.now(MSK).replace(microsecond=0)


def stamp(value):
    return value.astimezone(MSK).strftime("%d.%m.%Y %H:%M:%S")


def time_label(start, end):
    return f"{stamp(start)} – {stamp(end)} МСК"


def day_bounds(first, last):
    return datetime.combine(first, time.min, MSK), datetime.combine(last + timedelta(days=1), time.min, MSK)


def window_dates(start, end):
    return start.astimezone(MSK).date(), (end.astimezone(MSK) - timedelta(microseconds=1)).date()


def parse_window(text, calendar, now=None):
    """Return a half-open instant range, or None for a plain calendar query."""
    now = (now or moscow_now()).astimezone(MSK)
    if re.search(r"\b(?:utc|gmt|екб|по местному времени)\b", text):
        raise ValueError("Укажи время по Москве (МСК, UTC+3).")
    text = re.sub(QUARTER_HOUR, "", text)
    text = ZONE.sub("", text).strip(" .?!")
    text = re.sub(r"\b(?:по\s+часам|по\s+минутам|почасов\w*|поминут\w*)\b", "", text)
    if not WINDOW_WORDS.search(text) and not re.search(r"\bс\s+\d{1,2}\s+(?:до|по)\s+\d{1,2}(?:\s+(?:сегодня|вчера|позавчера))?\s*$", text):
        return None
    clock = CLOCK.search(text)
    if clock and (":" in clock[0] or clock[0].startswith("с ")):
        day_text = (text[:clock.start()] + " " + text[clock.end():]).strip()
        first, last, assumed = calendar(day_text)
        if assumed:
            first = last = now.date()
        if first != last:
            raise ValueError("Выбери один день для интервала, например «вчера с 09:00 до 18:00».")
        h1, m1, h2, m2 = (int(value or 0) for value in clock.groups())
        try:
            start = datetime.combine(first, time(h1, m1), MSK)
            end = datetime.combine(first, time(h2, m2), MSK) if (h2, m2) != (24, 0) else day_bounds(first, first)[1]
        except ValueError:
            raise ValueError("Проверь время. Пример интервала — с 09:30 до 18:00 МСК.") from None
        if start == end:
            raise ValueError("Укажи разные границы интервала.")
        return start, end + timedelta(days=int(end < start))
    if re.search(r"\b(?:предыдущий|прошлый|последний полный|прошедший полный) час\b", text):
        end = now.replace(minute=0, second=0, microsecond=0)
        return end - timedelta(hours=1), end
    if re.search(r"\b(?:этот|текущий) час\b|\bс начала часа\b", text):
        start = now.replace(minute=0, second=0, microsecond=0)
        if start == now:
            raise ValueError("Текущий час только начался. Попробуй запрос за последние 60 минут.")
        return start, now
    matches = list(ROLLING.finditer(text))
    if len(matches) != 1 or re.search(r"\b(?:назад|вчера|позавчера|завтра)\b|\d:\d{2}", text):
        raise ValueError("Уточни интервал, например «за последние 2 часа» или «вчера с 09:00 до 12:00 МСК».")
    match = matches[0]
    word, unit = match.groups()
    if not word and not re.search(r"\b(?:за|последн\w*|прошедш\w*|минувш\w*)\s*$", text[:match.start()] + match[0][:-len(unit)]):
        raise ValueError("Уточни период, например «за последний час» или «по часам за сегодня».")
    count = int(word) if word and word.isdigit() else COUNT.get(word, 1)
    minutes = count * (60 if unit.startswith("час") else 30 if unit == "полчаса" else 1440 if unit == "сутки" else 1)
    if not 1 <= minutes <= 31 * 1440:
        raise ValueError("Укажи интервал от одной минуты до 31 дня.")
    return now - timedelta(minutes=minutes), now
