import json
import os
import random
from datetime import date, timedelta
from pathlib import Path

import psycopg

from bi import FILTERS
from time_windows import SALES

ROOT = Path(__file__).resolve().parent
LOCAL = ROOT / ".local"
DB_PORT = 55432
DEMO_START_YEAR = 2021
DEMO_END = date(2026, 12, 10)


def demo_rows(year):
    original = year == DEMO_END.year
    randomizer = random.Random(7 if original else year)
    prices = {"Электроника": 42000, "Одежда": 6500, "Дом и сад": 9000, "Продукты": 1800}
    regions = {"Москва": 1.6, "Санкт-Петербург": 1.2, "Казань": .8, "Новосибирск": .7, "Екатеринбург": .9}
    managers = list(FILTERS["manager"])
    day = date(year, 1, 1)
    last_day = DEMO_END if original else date(year, 12, 31)
    # Keep the original order IDs and use a separate range for each earlier year.
    order_id = 1000 if original else year * 100_000
    age = DEMO_END.year - year
    daily_orders = 14 * (1 - .04 * age)
    price_scale = 1 - .045 * age
    while day <= last_day:
        season = 1 + .035 * day.month + (.35 if day.month >= 11 else 0)
        if not original and day.weekday() >= 5:
            season *= .87
        for _ in range(int(daily_orders * season)):
            order_id += 1
            region = randomizer.choices(list(regions), weights=list(regions.values()))[0]
            category = randomizer.choice(list(prices))
            qty = randomizer.randint(1, 2 if category == "Электроника" else 4)
            amount = round(prices[category] * qty * randomizer.uniform(.7, 1.3) * regions[region] ** .3 * price_scale)
            yield order_id, day, region, category, randomizer.choice(managers), qty, amount
        day += timedelta(days=1)


def demo_credentials():
    return json.loads((LOCAL / "postgres.json").read_text(encoding="utf-8"))


def connect(read_only=True):
    settings = dict(connect_timeout=4, options="-c statement_timeout=5000")
    if dsn := os.environ.get("BI_DATABASE_URL"):
        connection = psycopg.connect(dsn, **settings)
    else:
        connection = psycopg.connect(host="127.0.0.1", port=DB_PORT, dbname="bi_demo",
                                     user="bi_app", password=demo_credentials()["app"], **settings)
    connection.read_only = read_only
    return connection


def latest_sale(connection):
    return connection.execute(f"SELECT max(sale_date) FROM {SALES}").fetchone()[0]
