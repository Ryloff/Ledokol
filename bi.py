import re
from calendar import monthrange
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta

from time_windows import (DEMO, MSK, QUARTER_HOUR, SALES, day_bounds, moscow_now, parse_window,
                          time_label, window_dates)

MONTHS = "январ феврал март апрел мая июн июл август сентябр октябр ноябр декабр".split()
MONTH_LABELS = "янв фев мар апр май июн июл авг сен окт ноя дек".split()
NUMBERS = {"один": 1, "два": 2, "три": 3, "четыре": 4, "пять": 5, "шесть": 6}
SHORT_NUMBERS = {
    **NUMBERS, "одну": 1, "одного": 1, "две": 2, "двух": 2, "трех": 3,
    "четырех": 4, "пяти": 5, "шести": 6, "семь": 7, "семи": 7, "восемь": 8, "девять": 9, "десять": 10,
}
METRICS = {
    "revenue": ("Выручка", "₽", r"выручк|доход|оборот|заработал|сумм\w* продаж|сколько денег|(?:принес|получил)\w*.{0,35}денег", "SUM(amount)",
                "Сумма оплаченных заказов", "Выручка по регионам за 4 квартал"),
    "orders": ("Количество заказов", "шт.", r"заказ", "COUNT(DISTINCT order_id)",
               "Число уникальных оплаченных заказов", "Сколько заказов по месяцам за год"),
    "avg_check": ("Средний чек", "₽", r"\bчек", "ROUND(SUM(amount)::numeric / NULLIF(COUNT(DISTINCT order_id), 0))",
                  "Выручка ÷ количество заказов, округлённая до рубля", "Средний чек по категориям за ноябрь"),
    "units": ("Проданные единицы", "шт.", r"\bштук|единиц|количество товаров", "SUM(qty)",
              "Суммарное количество товаров в оплаченных заказах", "Проданные единицы по менеджерам за три месяца"),
    "cost": ("Себестоимость", "₽", r"\bсебестоим|\bcogs\b", "SUM(cost)",
             "Сумма тестовой себестоимости проданных товаров", "Себестоимость за прошлую неделю"),
    "gross_profit": ("Валовая прибыль", "₽", r"\bвалов\w+\s+прибыл|\bмарж\w*\s+в рубл|\bприбыльн", "SUM(amount - cost)",
                     "Выручка минус себестоимость, без учёта операционных расходов и налогов",
                     "Валовая прибыль по неделям за ноябрь 2026"),
    "gross_margin": ("Валовая маржа", "%", r"\bмаржинальност|\bмарж(?:[ауыеий]|ой)?\b",
                     "ROUND(100 * SUM(amount - cost)::numeric / NULLIF(SUM(amount), 0), 2)",
                     "Валовая прибыль ÷ выручка × 100%", "Валовая маржа по категориям за ноябрь 2026"),
    "median": ("Медианный чек", "₽", r"медиан\w*\s+(?:чек|стоимост|сумм)",
               "ROUND((percentile_cont(0.5) WITHIN GROUP (ORDER BY amount))::numeric, 2)",
               "Середина упорядоченного ряда сумм заказов", "Медианный чек по городам за вчера"),
    "max_order": ("Самый крупный заказ", "₽", r"(?:максимальн|крупн|дорог|больш)\w* (?:чек|заказ)",
                  "MAX(amount)", "Максимальная сумма заказа", "Максимальный чек по категориям за ноябрь"),
    "min_order": ("Самый маленький заказ", "₽", r"(?:минимальн|маленьк|дешев)\w* (?:чек|заказ)",
                  "MIN(amount)", "Минимальная сумма заказа", "Минимальный чек за последние сутки"),
}
EXTRA_METRICS = {"median", "max_order", "min_order"}
FINANCIAL_METRICS = ("revenue", "cost", "gross_profit", "gross_margin")
DIMENSIONS = {
    "region": (r"по\s+(регион|город)|топ[- ]?\d+\s+(регион|город)", "region", "Регион"),
    "category": (r"по\s+категор|топ[- ]?\d+\s+категор", "category", "Категория"),
    "manager": (r"по\s+(менеджер|сотрудник)|топ[- ]?\d+\s+(менеджер|сотрудник)", "manager", "Менеджер"),
    "quarter": (r"по\s+кварталам|поквартальн", "date_trunc('quarter', sale_date)::date", "Квартал"),
    "month": (r"по\s+месяц|помесяч", "date_trunc('month', sale_date)::date", "Месяц"),
    "week": (r"по\s+недел|понедельно|еженедельн|кажд\w+\s+недел", "date_trunc('week', sale_date)::date", "Неделя"),
    "day": (r"по\s+дням|по\s+дню|ежедневн|кажд\w+\s+день|подневно", "sale_date", "Дата"),
    "hour": (r"по\s+часам|почасов", "date_trunc('hour', sold_at AT TIME ZONE 'Europe/Moscow')", "Час"),
    "quarter_hour": (QUARTER_HOUR, "date_bin('15 minutes', sold_at AT TIME ZONE 'Europe/Moscow', timestamp '2000-01-01')", "15 минут"),
    "minute": (r"по\s+минутам|поминут", "date_trunc('minute', sold_at AT TIME ZONE 'Europe/Moscow')", "Минута"),
    "weekday": (r"по дням недели|день недели", "EXTRACT(ISODOW FROM sale_date)::int", "День недели"),
}
STEPS = {"hour": timedelta(hours=1), "quarter_hour": timedelta(minutes=15), "minute": timedelta(minutes=1)}
CALENDAR_DIMENSIONS = {"quarter", "month", "week", "day"}
TIME_DIMENSIONS = CALENDAR_DIMENSIONS | set(STEPS)
TOTAL_INTENT = re.compile(r"\b(?:суммарн\w*|итого|всего|общ[а-я]+|одной цифрой|без разбивки|без группировки)\b")
FILTERS = {
    "region": {"Москва": r"москв|\bмск\b", "Санкт-Петербург": r"петербург|питер|\bспб\b", "Казань": "казан",
               "Новосибирск": "новосибирск", "Екатеринбург": "екатеринбург"},
    "category": {"Электроника": "электроник", "Одежда": "одежд", "Дом и сад": "дом и сад|для дома",
                 "Продукты": "продукт"},
    "manager": {
        name: rf"\b{name.lower().removesuffix('а')}(?:а|у|е|ой|ою|ым|ом|ы)?\b"
        for name in ("Ильин", "Смирнова", "Орлов", "Кузнецова", "Белов", "Громова")
    },
}


@dataclass(frozen=True)
class Plan:
    metric: str
    start: date
    end: date
    assumed_period: bool
    dimension: str | None
    filters: dict[str, list[str]]
    limit: int | None
    requested_end: date | None = None
    window: tuple[datetime, datetime] | None = None
    rank: str = ""
    secondary: str = ""
    more: tuple[str, ...] = ()
    min_amount: int = 0
    max_amount: int = 0
    days: str = ""

    def bounds(self):
        return self.window or (self.start, self.end)

    def interval_label(self):
        if self.window:
            return time_label(*self.window)
        return f"{self.start:%d.%m.%Y} – {self.end:%d.%m.%Y}"

    def conditions(self, params, prefix=""):
        conditions = []
        for column, values in self.filters.items():
            if column not in FILTERS:
                raise ValueError("Неизвестный фильтр")
            conditions.append(f"{prefix}{column} = ANY(%s)")
            params.append(values)
        if self.min_amount:
            conditions.append(f"{prefix}amount >= %s")
            params.append(self.min_amount)
        if self.max_amount:
            conditions.append(f"{prefix}amount <= %s")
            params.append(self.max_amount)
        if self.days:
            op = ">" if self.days == "weekend" else "<="
            conditions.append(f"EXTRACT(ISODOW FROM {prefix}sale_date) {op} 5")
        return conditions


def catalog():
    return [
        dict(id=key, name=name, unit=unit, formula=formula, example=example)
        for key, (name, unit, _, _, formula, example) in METRICS.items()
    ]


def clarification(text, keys=(), reason="metric"):
    return dict(type="clarify", reason=reason, text=text,
                options=[dict(label=METRICS[key][0], metric_id=key) for key in keys])


RANK_LOW = re.compile(r"\b(?:худш|наименее|меньше всего|минимальн|низк|минусовой|слабейш|антитоп)")
RANK_HIGH = re.compile(r"\b(?:лучш|больше всего|больш[еи]й|наиболее|наибольш|максимальн|лидир|сам(?:ая|ый|ое|ые|ом|ую)\b|рекорд|топ|пик\b|выше всего)")
RANK_DIMS = {
    "quarter": r"квартал", "week": r"недел", "month": r"месяц", "day": r"день\b|дн[яеюи]", "hour": r"час\b|часов",
    "region": r"город|регион|где\b", "category": r"категор", "manager": r"менеджер|сотрудник|продавец|кто\b",
}


# Recognize compound measures before matching their constituent nouns.
# For example, "средняя сумма заказа" does not request the number of orders.
CHECK_NOUN = r"(?:чек\w*|заказ\w*|покупк\w*|сумм\w* заказ\w*|стоимост\w* заказ\w*)"
CHECK_EXTREMA = {
    "max_order": re.compile(rf"\b(?:сам\w* )?(?:максимальн|крупн|дорог|больш|наибольш)\w* {CHECK_NOUN}|\bчек на наибольшую сумму"),
    "min_order": re.compile(rf"\b(?:сам\w* )?(?:минимальн|маленьк|дешев|низк|наименьш)\w* {CHECK_NOUN}|\bчек на наименьшую сумму"),
}
MEASURE_PHRASES = {
    "gross_margin": r"(?:процент|доля) валовой прибыли (?:от|в) выручк\w*|валов\w* рентабельност\w* продаж",
    "gross_profit": r"(?:выручк\w*|валов\w* доход от продаж) (?:минус|за вычетом|[-−]) себестоимост\w*|прибыл\w* до вычета операционных расходов",
    "cost": r"затрат\w* на закупку проданн\w* товар\w*",
    "avg_check": r"средн\w* (?:сумм\w*|стоимост\w*|цен\w*|размер\w*) (?:заказ|покупк|чек)\w*|средн\w* (?:доход|выручк\w*) на заказ|в среднем платил\w* за заказ",
    "median": r"чек\w* по медиане|медиан\w* (?:размер\w* )?(?:чек|стоимост|сумм)\w*(?: (?:заказ|покупк)\w*)?",
    "revenue": r"сумм\w* (?:оплаченных )?заказов|объем продаж в рублях|наторговал\w*|выручил\w*",
    "orders": r"(?:количеств\w*|число|сколько) покупок",
    "units": r"(?:сколько|число|количество) (?:проданн\w* )?товаров",
}


def ranking(text):
    # A minimum check per city is not a request for the worst city.
    for pattern in CHECK_EXTREMA.values():
        text = pattern.sub("чек", text)
    low = RANK_LOW.search(text)
    if not low and not RANK_HIGH.search(text):
        return "", None
    dims = grouping_mentions(text)
    if len(dims) == 1:
        return ("asc" if low else "desc"), dims[0]
    matches = []
    # "Худшая выручка за неделю" asks for the worst week, while
    # "худший менеджер за неделю" ranks managers.
    for key, pattern in RANK_DIMS.items():
        for match in re.finditer(rf"\b(?:{pattern})", text):
            if re.search(r"(?:\d+|за|последн\w*|прошл\w*|эт\w*|текущ\w*)\s+$", text[:match.start()]) and not re.search(
                    r"(?:топ[- ]?\d+|лучш\w*|худш\w*)\s+$", text[:match.start()]):
                continue
            matches.append((match.start(), key))
    if not matches:
        interval = re.search(r"\bза (неделю|месяц|день|квартал)\b", text)
        if interval:
            dimension = {"неделю":"week", "месяц":"month", "день":"day", "квартал":"quarter"}[interval[1]]
            return ("asc" if low else "desc"), dimension
        return "", None
    return ("asc" if low else "desc"), min(matches)[1]


def metric_mentions(question):
    normalized = question.lower().replace("ё", "е")
    normalized = re.sub(r"\b(максимальный|минимальный) и (минимальный|максимальный) чек", r"\1 чек и \2 чек", normalized)
    found = set()
    for key, pattern in CHECK_EXTREMA.items():
        normalized, count = pattern.subn(" ", normalized)
        if count:
            found.add(key)
    for key, phrase in MEASURE_PHRASES.items():
        normalized, count = re.subn(rf"\b(?:{phrase})\b", " ", normalized)
        if count:
            found.add(key)
    keys = [key for key, (_, _, pattern, _, _, _) in METRICS.items()
            if key in found or re.search(pattern, normalized)]
    if "gross_profit" in keys and "gross_margin" in keys and re.search(r"\bмарж\w*\s+в рубл", normalized):
        keys.remove("gross_margin")
    if not keys and ranking(normalized)[0] and re.search(r"\bприбыл", normalized):
        keys.append("gross_profit")
    if EXTRA_METRICS.intersection(keys):
        if "средн" not in normalized and "avg_check" not in found and "avg_check" in keys:
            keys.remove("avg_check")
        if "orders" in keys and "orders" not in found and not re.search(r"сколько заказ|количеств\w* заказ", normalized):
            keys.remove("orders")
    if "orders" in keys and len(keys) > 1 and re.search(r"заказ\w* (?:от|до|дороже|дешевле|свыше|больше|на сумму)", normalized):
        keys.remove("orders")
    return keys


def missing_financial_data(question):
    unavailable = (
        (r"\b(?:возврат|возвращенн|вернул|отмененн|отмен[ауые]|неоплачен|не оплат|не оплачен|отказов)",
         "В источнике есть только оплаченные продажи. Нет статусов отмены, неоплаты и возврата. "
         "Для такого отчёта нужна история статусов заказов."),
        (r"\b(?:сколько|число|количеств\w*|уникальн\w*|нов\w*|повторн\w*)\s+(?:уникальн\w*\s+)?(?:клиент|покупател)|\b(?:по|на)\s+(?:клиент|покупател)",
         "В продажах нет идентификатора клиента. Можно посчитать заказы, но один клиент мог сделать несколько заказов."),
        (r"\b(?:реклам\w*|маркетинг\w*)\b.*\b(?:расход|бюджет|затрат|потрат)|\b(?:расход|бюджет|затрат|потрат|стоимост|ушло|траты)\w*.*\b(?:реклам|маркетинг)",
         "В базе нет расходов на рекламу. Для расчёта нужны суммы рекламных расходов с датами за выбранный период."),
        (r"\bчист\w*\s+прибыл|\bоперационн\w*\s+прибыл|\bebitda\b",
         "В базе есть выручка и тестовая себестоимость. Для этого показателя нужны операционные расходы, налоги и другие статьи отчёта о прибылях и убытках."),
        (r"\bденежн\w+\s+поток|\bcash\s*flow\b|\bликвидност",
         "В базе нет платёжных операций, остатков на счетах и обязательств, поэтому этот показатель по продажам не рассчитать."),
        (r"\bндс\b|\bналог\b|\broi\b|\bплан[ -]факт|\bбюджет",
         "Для этого расчёта нужны дополнительные данные, например налоговые ставки и база, суммы вложений или утверждённый план. В базе проекта есть только продажи и тестовая себестоимость."),
    )
    return next((message for pattern, message in unavailable if re.search(pattern, question)), None)


def grouping_mentions(question):
    question = re.sub(r"\bв разрезе\s+", "по ", question)
    question = re.sub(r"\s+и\s+(?=(?:категориям|городам|регионам|менеджерам|месяцам|неделям)\b)", " по ", question)
    dimensions = [key for key, (pattern, _, _) in DIMENSIONS.items() if re.search(pattern, question)]
    if "weekday" in dimensions and "day" in dimensions:
        dimensions.remove("day")
    if not dimensions and re.search(r"\bдинамик|\bкак\s+(?:изменял|менял)", question):
        return ["month"]
    return dimensions


EXCLUDE = re.compile(r"\b(?:кроме|исключая|за исключением|без(?!\s+(?:разбивки|группировки|фильтров)))\s+")
LOCATION = re.compile(r"\b(?:в|во|из|кроме|без|исключая|по городу|в городе|из города|за исключением|по)\s+(?:г\.\s*)?([а-я-]+)")
NON_PLACE = re.compile(
    r"(?:прошл|предыдущ|следующ|последн|эт|текущ|перв|втор|трет|четверт|кажд|како|котор|одн|сам(?:ом|ой|ые|ый|ое|ую|ая)\b|"
    r"минимальн|максимальн|валов|оборот|доход|крупн|дорог|дешев|числ|рабоч|медиан|средн|целом|сумм|рубл|процент|штук|будн|выходн|разрез|регион|город|категор|магазин|"
    r"компани|сравнен|динамик|таблиц|виде|час|день|дни|месяц|недел|год|квартал|период|итог|том|целых|денежн|раза|два|три|выручк|продаж|прибыли|"
    r"сотрудник|менеджер|мск|московск|московскому|дням|дневн|недел|минут|товар|количеств|стоимост|"
    r"убыван|возрастан|себестоим|марж|прибыл|заказ|чек|сравнени|всем|кажд|продукц|"
    r"базе|данных|наш|разбивк|группировк|фильтр|ма[йея]|" + "|".join(MONTHS) + r")"
)


def filter_problem(text):
    owner = re.search(r"\bу (?:менеджера |сотрудника )?([а-я-]+)", text)
    if owner and owner[1] not in {"нас", "кого", "какого", "какой", "всех", "меня", "них"}:
        if not any(re.fullmatch(pattern, owner[1]) for pattern in FILTERS["manager"].values()):
            return "Проверь имя менеджера. В базе есть: " + ", ".join(FILTERS["manager"]) + "."
    for match in LOCATION.finditer(text):
        word = match[1]
        if any(re.search(pattern, word) for pattern in FILTERS["region"].values()):
            extra = re.match(r"\s+(?:и|или)\s+([а-я-]+)", text[match.end():])
            if not extra or extra[1] in {"в", "во", "по", "за"}:
                continue
            word = extra[1]
        if NON_PLACE.match(word) or any(re.search(pattern, word) for pattern in FILTERS["region"].values()):
            continue
        if any(re.search(pattern, word) for key in ("category", "manager") for pattern in FILTERS[key].values()):
            continue
        if word == "дом" and text[match.start(1):].startswith("дом и сад"):
            continue
        return f"Не удалось распознать фильтр «{word}». Доступные города: " + ", ".join(FILTERS["region"]) + "."
    return None


def requested_filters(question):
    normalized = question.lower().replace("ё", "е")
    if re.search(r"час|минут|\d:\d\d|времен|сегодня|вчера|сутки", normalized):
        normalized = re.sub(r"\bпо\s+(?:московскому времени|москве|мск)\b|(?<!в )\bмск\b", "", normalized)
    else:
        normalized = re.sub(r"\bпо мск\b", "", normalized)
    filters = {}
    # Use the same allow-list for exclusions, drill-down, saved reports and comparisons.
    for column, labels in FILTERS.items():
        included, excluded = set(), set()
        for label, pattern in labels.items():
            for match in re.finditer(pattern, normalized):
                prefix = normalized[:match.start()]
                negation = list(EXCLUDE.finditer(prefix))
                negative = False
                if negation:
                    tail = prefix[negation[-1].end():].strip()
                    negative = not tail or (bool(re.search(r"(?:,|\bи)$", tail)) and
                                            any(re.search(p, tail) for p in labels.values()))
                (excluded if negative else included).add(label)
        values = [label for label in labels if (not included or label in included) and label not in excluded]
        if not values:
            raise ValueError("Фильтры исключают все значения. Выбери другой набор.")
        if len(values) < len(labels):
            filters[column] = values
    return filters


def period(question, latest, *, today=None):
    today = today or moscow_now().date()
    complete_dates = re.search(
        r"\bс\s+(\d{1,2})\.(\d{1,2})\.(20\d{2})\s+по\s+(\d{1,2})\.(\d{1,2})\.(20\d{2})\b",
        question,
    )
    if complete_dates:
        day1, month1, year1, day2, month2, year2 = map(int, complete_dates.groups())
        try:
            start, end = date(year1, month1, day1), date(year2, month2, day2)
        except ValueError:
            raise ValueError("Укажи существующие даты в формате ДД.ММ.ГГГГ.") from None
        if start > end:
            raise ValueError("Начало периода должно быть раньше окончания.")
        return start, end, False
    numeric_dates = re.findall(r"\b(\d{1,2})\.(\d{1,2})\.(20\d{2})\b", question)
    if numeric_dates:
        if len(numeric_dates) != 1 or re.search(r"\b(?:с|по|до)\s+\d{1,2}\.", question):
            raise ValueError("Укажи диапазон в формате «с 01.11.2026 по 15.11.2026».")
        day, month, year = map(int, numeric_dates[0])
        try:
            target = date(year, month, day)
        except ValueError:
            raise ValueError("Укажи существующую дату в формате ДД.ММ.ГГГГ.") from None
        return target, target, False
    months = "|".join(MONTHS)
    named_dates = re.search(
        rf"\b(?:с\s+)?(\d{{1,2}})(?:\s+({months})\w*(?:\s+(20\d{{2}}))?)?"
        rf"(?:\s+(?:по|до)\s+|\s*[–—-]\s*)(\d{{1,2}})\s+({months})\w*(?:\s+(20\d{{2}}))?\b",
        question,
    )
    if named_dates:
        first, m1, y1, last, m2, y2 = named_dates.groups()
        start_month, end_month = MONTHS.index(m1 or m2) + 1, MONTHS.index(m2) + 1
        crosses_year = int(start_month > end_month)
        end_year = int(y2) if y2 else int(y1) + crosses_year if y1 else latest.year
        start_year = int(y1) if y1 else end_year - crosses_year
        try:
            start = date(start_year, start_month, int(first))
            end = date(end_year, end_month, int(last))
        except ValueError:
            raise ValueError("Проверь даты начала и конца периода.") from None
        if start > end:
            raise ValueError("Начало периода должно быть раньше окончания.")
        return start, end, False
    single_day = re.search(rf"\b(\d{{1,2}})\s+({months})\w*\s+(20\d{{2}})\b", question)
    if single_day:
        try:
            target = date(int(single_day[3]), MONTHS.index(single_day[2]) + 1, int(single_day[1]))
        except ValueError:
            raise ValueError("Проверь число и месяц.") from None
        return target, target, False
    counts = "|".join(SHORT_NUMBERS)
    days_ago = re.search(rf"\b(\d{{1,3}}|{counts})\s+(?:дня|дней|день|суток)\s+назад\b", question)
    if days_ago:
        word = days_ago[1]
        count = int(word) if word.isdigit() else SHORT_NUMBERS[word]
        day = today - timedelta(days=count)
        return day, day, False
    relative_days = re.search(
        rf"\b(прошл\w*|прошедш\w*|предыдущ\w*|последн\w*)?\s*(\d{{1,3}}|{counts})\s+(?:дня|дней|день|суток)\b", question,
    )
    if relative_days:
        word = relative_days[2]
        count = int(word) if word.isdigit() else SHORT_NUMBERS[word]
        if not 1 <= count <= 366:
            raise ValueError("Укажи период от 1 до 366 дней.")
        previous_days = (relative_days[1] or "").startswith(("прошл", "прошедш", "предыдущ"))
        end = today - timedelta(days=1) if previous_days and "с данными" not in question else latest
        return end - timedelta(days=count - 1), end, False
    relative_weeks = re.search(
        rf"\b(?:последн\w*\s+|за\s+)(\d{{1,2}}|{counts})\s+недел", question,
    )
    if relative_weeks:
        word = relative_weeks[1]
        count = int(word) if word.isdigit() else SHORT_NUMBERS[word]
        if not 1 <= count <= 52:
            raise ValueError("Укажи от 1 до 52 недель.")
        return latest - timedelta(days=latest.weekday(), weeks=count - 1), latest, False
    years = set(re.findall(r"\b(20\d{2})\b", question))
    if len(years) > 1:
        raise ValueError("Укажи один год для этого отчёта.")
    year = int(next(iter(years))) if years else latest.year
    previous = r"(?:прошл|предыдущ|последн)\w*"
    since = re.search(r"\bс начала (?:текущего |этого )?(месяца|года|квартала|недели)\b", question)
    if since:
        if years and year != today.year:
            raise ValueError("Для другого года укажи даты начала и окончания.")
        start = {"месяца": today.replace(day=1), "года": today.replace(month=1, day=1),
                 "квартала": today.replace(month=1 + (today.month - 1) // 3 * 3, day=1),
                 "недели": today - timedelta(days=today.weekday())}[since[1]]
        return start, today, False
    if "полугод" in question:
        half = re.search(r"\b(перв\w*|втор\w*|[12](?:-?е)?|ii?)\s+полугод", question)
        if not half or re.search(r"\b(?:и|или)\s+\S+\s+полугод", question):
            raise ValueError("Укажи первое или второе полугодие и год.")
        if half[1].startswith(("перв", "1")) or half[1] == "i":
            return date(year, 1, 1), date(year, 6, 30), False
        return date(year, 7, 1), date(year, 12, 31), False
    if re.search(rf"\b(?:{previous}|текущ\w*|эт\w*)\s+недел", question):
        monday = latest - timedelta(days=latest.weekday())
        if re.search(rf"\b{previous}\s+недел", question):
            return monday - timedelta(days=7), monday - timedelta(days=1), False
        return monday, latest, False
    relative = re.search(r"\b(?:последн\w*\s+|за\s+)(\d{1,3}|один|два|три|четыре|пять|шесть)\s+мес", question)
    if relative:
        count = int(relative[1]) if relative[1].isdigit() else NUMBERS[relative[1]]
        if not 1 <= count <= 120:
            raise ValueError("Укажи период от 1 до 120 месяцев.")
        year_index, month_index = divmod(latest.year * 12 + latest.month - 1 - count, 12)
        month = month_index + 1
        day = min(latest.day, monthrange(year_index, month)[1])
        return date(year_index, month, day) + timedelta(days=1), latest, False
    month_matches = []
    for month, stem in enumerate(MONTHS, 1):
        pattern = r"\bма[йяе]\b" if month == 5 else rf"\b{stem}"
        if re.search(pattern, question):
            month_matches.append(month)
    if len(month_matches) > 1:
        raise ValueError("Укажи один месяц или выбери общий период — квартал или год.")
    question = re.sub(r"\b(?:по кварталам|поквартально)", "", question)
    if "квартал" in question:
        roman = {"i": "1", "ii": "2", "iii": "3", "iv": "4"}
        question = re.sub(r"\b[ivx]+(?=\s+квартал)", lambda m: roman.get(m[0], "0"), question)
        quarters = re.findall(r"\b(\d{1,2})\s*(?:-?й)?\s*квартал", question)
        if month_matches or len(quarters) > 1 or re.search(r"\b\d\s+(?:и|или)\s+\d\s*квартал", question):
            raise ValueError("Укажи один квартал для этого отчёта.")
        if quarters:
            number = int(quarters[0])
        else:
            number = (latest.month - 1) // 3 + 1
            ordinal = re.search(r"\b(перв|втор|трет|четверт)\w*\s+квартал", question)
            if ordinal:
                number = ("перв", "втор", "трет", "четверт").index(ordinal[1]) + 1
            elif re.search(rf"\b{previous}\s+квартал", question):
                number -= 1
                if number == 0:
                    year, number = year - 1, 4
        if not 1 <= number <= 4:
            raise ValueError("Укажи квартал от 1 до 4.")
        final_month = 3 * number
        return date(year, final_month - 2, 1), date(year, final_month, monthrange(year, final_month)[1]), False
    if month_matches:
        if re.search(rf"\b(?:с|по|за)\s+\d{{1,2}}\s|\b\d{{1,2}}\s+(?:{months})", question):
            raise ValueError("Для одного дня укажи дату в формате ДД.ММ.ГГГГ.")
        month = month_matches[0]
        return date(year, month, 1), date(year, month, monthrange(year, month)[1]), False
    if re.search(rf"\b(?:{previous}|текущ\w*)\s+мес", question):
        month_start = latest.replace(day=1)
        if re.search(rf"\b{previous}\s+мес", question):
            previous_end = month_start - timedelta(days=1)
            return previous_end.replace(day=1), previous_end, False
        return month_start, latest, False
    if offset := re.search(r"\b(позавчера|вчера|сегодня)\b", question):
        day = today - timedelta(days={"сегодня": 0, "вчера": 1, "позавчера": 2}[offset[1]])
        return day, day, False
    if not years and re.search(rf"\b{previous}\s+год", question):
        year -= 1
    if years or re.search(r"\bгод", question):
        return date(year, 1, 1), date(year, 12, 31), False
    if re.search(r"\b(за|с|по)\s+\d|\b(?:прошл|текущ)\w*\s+(?:мес|недел)", question):
        raise ValueError("Укажи период, например последние 7 дней, ноябрь или 4 квартал.")
    return latest - timedelta(days=89), latest, True


def amount_bounds(text):
    match = re.search(r"\b(?:заказ\w*|чек\w*)\s+(?:на сумму\s+)?(от|до|дороже|дешевле|свыше|больше|меньше)\s+"
                      r"(\d+(?:[ \u00a0]\d{3})*)(?:\s+до\s+(\d+(?:[ \u00a0]\d{3})*))?", text)
    if not match:
        return text, 0, 0
    op, amount, high = match.groups()
    value = int("".join(amount.split()))
    lo, hi = 0, 0
    if op in {"до", "дешевле", "меньше"}:
        hi = value - int(op != "до")
    else:
        lo = value + int(op != "от")
        hi = int("".join(high.split())) if high else 0
    if (not lo and not hi) or hi < 0 or (hi and hi < lo) or max(lo, hi) > 2_147_483_647:
        raise ValueError("Проверь границы суммы заказа в рублях.")
    return text[:match.start()] + text[match.end():], lo, hi


def interpret(question, latest, selected_metric=None, *, now=None):
    normalized = question.lower().replace("ё", "е")
    if problem := filter_problem(normalized):
        return clarification(problem, reason="data")
    try:
        filters = requested_filters(normalized)
    except ValueError as exc:
        return clarification(str(exc), reason="data")
    rank, rank_dimension = ranking(normalized)
    if not selected_metric and (unavailable := missing_financial_data(normalized)):
        return clarification(unavailable, FINANCIAL_METRICS, reason="data")
    keys = [selected_metric] if selected_metric else metric_mentions(question)
    if not keys or len(keys) > 5 or (len(keys) > 1 and " или " in normalized):
        if keys:
            return clarification("Какой показатель посчитать в этом отчёте?", keys)
        if re.search(r"\b(?:продаж|продал|продан|реализова)", normalized):
            return clarification("Что посчитать под продажами?", METRICS)
        if re.search(r"\bприбыл", normalized):
            return clarification("Какую прибыль посчитать? По текущим данным доступна валовая прибыль.",
                                 ("gross_profit",), reason="data")
        return clarification("Такого показателя пока нет в каталоге. Можно выбрать один из доступных.", METRICS)
    try:
        now = now or moscow_now()
        def calendar(text):
            return period(text, latest, today=now.date())
        timing, lo, hi = amount_bounds(normalized)
        if rank_dimension == "quarter":
            timing = re.sub(r"\b(?:за квартал|квартал(?:ов|ы|е)?)\b", "", timing)
        if rank_dimension == "hour" and "по часам" not in normalized:
            timing = re.sub(r"\bчас\b(?!\s+назад)", "", timing, count=1)
        window = parse_window(timing, calendar, now)
        if window:
            start, end = window_dates(*window)
            assumed = False
        else:
            start, end, assumed = calendar(timing)
    except ValueError as error:
        return clarification(str(error), reason="period")
    dimensions = grouping_mentions(normalized)
    if len(dimensions) > 2 or (len(dimensions) == 2 and not any(d in FILTERS for d in dimensions)):
        return clarification("Выбери до двух разрезов, например по неделям и регионам.", reason="dimension")
    if len(dimensions) == 2 and dimensions[1] not in FILTERS:
        dimensions.reverse()
    if not window and ("за все время" in normalized or "за всю историю" in normalized):
        start, end, assumed = date(2021, 1, 1) if DEMO else date(1900, 1, 1), latest, False
    if not rank and dimensions and dimensions[0] in STEPS and assumed:
        start = end = now.date()
        assumed = False
    limit = re.search(r"\b(?:анти)?топ[- ]?(\d{1,3})\b", normalized)
    if not limit and rank:
        limit = re.search(r"\b(\d{1,3})\s+(?:лучш|худш)", normalized)
    if len(dimensions) == 2 and rank:
        rank_dimension = dimensions[0]
    return Plan(keys[0], start, min(end, latest) if start <= latest and not window else end, assumed,
                rank_dimension or (dimensions[0] if dimensions else None),
                filters,
                min(max(int(limit[1]), 1), 100) if limit else (5 if rank else None),
                requested_end=end if start <= latest < end and not window else None, window=window, rank=rank,
                secondary=dimensions[1] if len(dimensions) == 2 else "", more=tuple(keys[1:]),
                min_amount=lo, max_amount=hi,
                days="weekend" if "выходн" in normalized else "weekday" if re.search(r"будн|рабоч\w* дн", normalized) else "")


def quarter_end(start):
    month = 3 * ((start.month - 1) // 3 + 1)
    return date(start.year, month, monthrange(start.year, month)[1])


def complete_periods(plan, earliest, latest, now):
    start = earliest if plan.assumed_period else max(plan.start, earliest)
    end = min(plan.end, latest)
    if plan.window and plan.dimension not in CALENDAR_DIMENSIONS:
        return plan
    if plan.dimension in CALENDAR_DIMENSIONS:
        end = min(end, now.date() - timedelta(days=1))
        if plan.window:
            if plan.window[0].time() != datetime.min.time():
                start = max(start, plan.window[0].date() + timedelta(days=1))
            end = min(end, plan.window[1].date() - timedelta(days=1))
        if plan.dimension == "week":
            start += timedelta(days=(-start.weekday()) % 7)
            end -= timedelta(days=(end.weekday() + 1) % 7)
        elif plan.dimension == "quarter":
            if start.day != 1 or start.month % 3 != 1:
                start = quarter_end(start) + timedelta(days=1)
            if end != quarter_end(end):
                end = end.replace(month=(end.month-1)//3*3+1, day=1) - timedelta(days=1)
        elif plan.dimension == "month":
            if start.day > 1:
                start += timedelta(days=monthrange(start.year, start.month)[1] - start.day + 1)
            if end.day < monthrange(end.year, end.month)[1]:
                end = end.replace(day=1) - timedelta(days=1)
        plan = replace(plan, window=None)
    if start > end:
        raise ValueError("В выбранном интервале нет полных периодов для рейтинга. Расширь диапазон дат.")
    return replace(plan, start=start, end=end, requested_end=None)


def query_for(plan):
    _, _, _, expression, _, _ = METRICS[plan.metric]
    dimension = DIMENSIONS[plan.dimension][1] if plan.dimension else None
    params = list(plan.bounds())
    conditions = ["sold_at >= %s AND sold_at < %s" if plan.window else "sale_date BETWEEN %s AND %s"]
    conditions.extend(plan.conditions(params))
    selection = f"{dimension} AS dim, " if dimension else ""
    details = ", SUM(amount), SUM(cost), COUNT(DISTINCT order_id)" if plan.rank else ""
    details += "".join(", " + METRICS[metric][3] for metric in plan.more)
    if plan.secondary:
        details += ", " + DIMENSIONS[plan.secondary][1]
    sql = f"SELECT {selection}{expression} AS value{details}\nFROM {SALES}\nWHERE " + "\n  AND ".join(conditions)
    if dimension:
        order = "1" if plan.dimension in TIME_DIMENSIONS else "value DESC, 1"
        if plan.rank:
            order = "value ASC NULLS LAST, 1" if plan.rank == "asc" else "value DESC NULLS LAST, 1"
        extra_group = ", " + DIMENSIONS[plan.secondary][1] if plan.secondary else ""
        sql += "\nGROUP BY 1" + extra_group + "\nORDER BY " + order + extra_group
        if plan.limit:
            sql += "\nLIMIT %s"
            params.append(plan.limit)
    return sql, params


def format_amount(value, unit):
    text = f"{value:,.2f}".rstrip("0").rstrip(".") if isinstance(value, float) else f"{value:,}"
    return text.replace(",", " ").replace(".", ",") + f" {unit}"


def amount_sentence(prefix, value, unit):
    return (prefix + format_amount(value, unit)).rstrip(".") + "."


def fill_demo_gaps(plan, rows, now):
    """Include empty slots only for additive measures in the covered demo stream."""
    if (not DEMO or not rows or plan.rank or plan.secondary or plan.limit or plan.dimension not in STEPS
            or not {plan.metric, *plan.more} <= {"revenue", "orders", "units", "cost", "gross_profit"}):
        return rows
    start, end = plan.window or day_bounds(plan.start, plan.end)
    if start.date() <= date(2026, 12, 10):
        return rows
    step = STEPS[plan.dimension]
    slot = start.replace(second=0, microsecond=0, tzinfo=None)
    slot -= timedelta(seconds=(slot.hour * 3600 + slot.minute * 60) % int(step.total_seconds()))
    stop = min(end, now).replace(tzinfo=None)
    by_slot = {row[0]: row for row in rows}
    result = []
    while slot < stop:
        result.append(by_slot.get(slot, (slot, *([0] * (1 + len(plan.more))))))
        slot += step
    return result


def drill_targets(plan, rows):
    """Keep exact bucket boundaries separate from localized chart labels."""
    for key, _ in rows:
        if plan.dimension in STEPS or (plan.window and plan.dimension in TIME_DIMENSIONS):
            if plan.dimension in STEPS:
                first = key.replace(tzinfo=MSK)
                last = first + STEPS[plan.dimension]
            else:
                end = quarter_end(key) if plan.dimension == "quarter" else key
                if plan.dimension == "month":
                    end = key.replace(day=monthrange(key.year, key.month)[1])
                elif plan.dimension == "week":
                    end += timedelta(days=6)
                first, last = day_bounds(key, end)
            if plan.window:
                first, last = max(first, plan.window[0]), min(last, plan.window[1])
            start_date, end_date = window_dates(first, last)
            yield dict(start=start_date.isoformat(), end=end_date.isoformat(),
                       from_time=first.isoformat(), until_time=last.isoformat())
        elif plan.dimension in TIME_DIMENSIONS:
            end = quarter_end(key) if plan.dimension == "quarter" else key
            if plan.dimension == "month":
                end = key.replace(day=monthrange(key.year, key.month)[1])
            elif plan.dimension == "week":
                end += timedelta(days=6)
            yield {"start": max(key, plan.start).isoformat(), "end": min(end, plan.end).isoformat()}
        elif plan.dimension in FILTERS and key in FILTERS[plan.dimension]:
            field = {"region": "regions", "category": "categories", "manager": "managers"}[plan.dimension]
            yield {field: [key]}
        else:
            yield None


def make_answer(plan, latest, rows, sql, params):
    name, unit, _, _, formula, _ = METRICS[plan.metric]
    numeric = float if unit == "%" or plan.metric == "median" else int
    chart = None
    value = None
    leader = None
    side = [row[-1] for row in rows] if plan.secondary else []
    offset = 1 + int(bool(plan.dimension)) + (3 if plan.rank else 0)
    columns = [dict(metric=METRICS[key][0], unit=METRICS[key][1],
                    values=[float(row[offset + index]) if row[offset + index] is not None else None for row in rows])
               for index, key in enumerate(plan.more)]
    if plan.rank and rows:
        leader = rows[0]
    if plan.dimension:
        rows = [row[:2] for row in rows]
    if plan.start > latest:
        text = f"За этот период данных ещё нет. Последняя доступная дата — {latest:%d.%m.%Y}."
    elif plan.dimension:
        data = rows
        partial = []
        if plan.dimension == "weekday":
            names = "Понедельник Вторник Среда Четверг Пятница Суббота Воскресенье".split()
            data = [(names[day - 1], metric) for day, metric in rows]
        elif plan.dimension == "quarter":
            data = [(f"{(day.month-1)//3+1} кв. {day.year}", metric) for day, metric in rows]
            partial = [day < plan.start or quarter_end(day) > plan.end for day, _ in rows]
        elif plan.dimension == "month":
            data = [(f"{MONTH_LABELS[day.month - 1]} {day.year}", metric) for day, metric in rows]
            partial = [day < plan.start or date(day.year, day.month, monthrange(day.year, day.month)[1]) > plan.end
                       for day, _ in rows]
        elif plan.dimension == "week":
            data = [(f"{max(day, plan.start):%d.%m}–{min(day + timedelta(days=6), plan.end):%d.%m.%Y}", metric)
                    for day, metric in rows]
            partial = [day < plan.start or day + timedelta(days=6) > plan.end for day, _ in rows]
        elif plan.dimension == "day":
            data = [(f"{day:%d.%m.%Y}", metric) for day, metric in rows]
        elif plan.dimension in STEPS:
            data = [(f"{hour:%d.%m %H:%M}", metric) for hour, metric in rows]
            first, last = plan.window or day_bounds(plan.start, plan.end)
            last = min(last, moscow_now())
            partial = [hour.replace(tzinfo=MSK) < first or hour.replace(tzinfo=MSK) + STEPS[plan.dimension] > last
                       for hour, _ in rows]
        if side:
            data = [(f"{label} · {group}", value) for (label, value), group in zip(data, side)]
        chart = dict(kind="line" if plan.dimension in TIME_DIMENSIONS and not plan.rank and not side else "bar", labels=[row[0] for row in data],
                     values=[numeric(row[1]) for row in data], dimension=DIMENSIONS[plan.dimension][2], partial=partial,
                     targets=list(drill_targets(plan, rows)))
        if side:
            chart["dimension"] += " · " + DIMENSIONS[plan.secondary][2]
            key = {"region": "regions", "category": "categories", "manager": "managers"}[plan.secondary]
            for target, label in zip(chart["targets"], side):
                if target is not None:
                    target[key] = [label]
        if leader:
            label, best = data[0]
            direction = "Минимум" if plan.rank == "asc" else "Максимум"
            if plan.dimension == "week" and plan.metric == "gross_profit":
                direction = "Наименее прибыльная неделя" if plan.rank == "asc" else "Самая прибыльная неделя"
            text = f"{direction} — {label}. " + amount_sentence(f"{name} — ", numeric(best), unit)
            chart["leader"] = dict(label=label, value=numeric(best), revenue=leader[2], cost=leader[3], orders=leader[4],
                                   gap=abs(numeric(best) - numeric(data[1][1])) if len(data) > 1 else None)
        elif data:
            label, largest = max(data, key=lambda row: row[1])
            text = amount_sentence(f"Максимум — {label}, ", numeric(largest), unit)
        else:
            text = "За выбранный период и с этими фильтрами данных нет."
    else:
        value = numeric(rows[0][0]) if rows[0][0] is not None else None
        text = amount_sentence(f"{name} — ", value, unit) if value is not None else "Данных для расчёта нет."
    filter_labels = {"region": "Регион", "category": "Категория", "manager": "Менеджер"}
    filters = ", ".join(f"{filter_labels[key]} — {', '.join(values)}" for key, values in plan.filters.items())
    filters = ", ".join(filter(None, [filters, f"Заказы от {plan.min_amount} ₽" if plan.min_amount else "",
                                      f"Заказы до {plan.max_amount} ₽" if plan.max_amount else "",
                                      {"weekend": "Выходные", "weekday": "Будни"}.get(plan.days)]))
    coverage = (f"Запрошено по {plan.requested_end:%d.%m.%Y}. Учтены данные по {plan.end:%d.%m.%Y}."
                if plan.requested_end else None)
    return dict(type="answer", text=text, metric=name, unit=unit, chart=chart, value=value, columns=columns,
                sql=sql, parameters=params, explain=dict(
                    formula=formula, period=plan.interval_label(),
                    assumed_period=plan.assumed_period, filters=filters or "Все данные за период",
                    source=f"PostgreSQL · {SALES}", freshness=f"{latest:%d.%m.%Y}", coverage=coverage,
                    demo=DEMO, timed=bool(plan.window or plan.dimension in STEPS)))
