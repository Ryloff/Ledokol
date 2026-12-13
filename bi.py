import re
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta

MONTHS = "январ феврал март апрел мая июн июл август сентябр октябр ноябр декабр".split()
MONTH_LABELS = "янв фев мар апр май июн июл авг сен окт ноя дек".split()
NUMBERS = {"один": 1, "два": 2, "три": 3, "четыре": 4, "пять": 5, "шесть": 6}
SHORT_NUMBERS = {
    **NUMBERS, "одну": 1, "одного": 1, "две": 2, "двух": 2, "трех": 3,
    "четырех": 4, "пяти": 5, "шести": 6, "семь": 7, "семи": 7, "восемь": 8, "девять": 9, "десять": 10,
}
METRICS = {
    "revenue": ("Выручка", "₽", r"выручк|доход|оборот", "SUM(amount)",
                "Сумма оплаченных заказов", "Выручка по регионам за 4 квартал"),
    "orders": ("Количество заказов", "шт.", r"заказ", "COUNT(DISTINCT order_id)",
               "Число уникальных оплаченных заказов", "Сколько заказов по месяцам за год"),
    "avg_check": ("Средний чек", "₽", r"\bчек", "ROUND(SUM(amount)::numeric / NULLIF(COUNT(DISTINCT order_id), 0))",
                  "Выручка ÷ количество заказов, округлённая до рубля", "Средний чек по категориям за ноябрь"),
    "units": ("Проданные единицы", "шт.", r"\bштук|единиц|количество товаров", "SUM(qty)",
              "Суммарное количество товаров в оплаченных заказах", "Проданные единицы по менеджерам за три месяца"),
    "cost": ("Себестоимость", "₽", r"\bсебестоим|\bcogs\b", "SUM(cost)",
             "Сумма тестовой себестоимости проданных товаров", "Себестоимость за прошлую неделю"),
    "gross_profit": ("Валовая прибыль", "₽", r"\bвалов\w+\s+прибыл|\bмарж\w*\s+в рубл", "SUM(amount - cost)",
                     "Выручка минус себестоимость, без учёта операционных расходов и налогов",
                     "Валовая прибыль по неделям за ноябрь 2026"),
    "gross_margin": ("Валовая маржа", "%", r"\bмаржинальност|\bмарж(?:[ауыеий]|ой)?\b",
                     "ROUND(100 * SUM(amount - cost)::numeric / NULLIF(SUM(amount), 0), 2)",
                     "Валовая прибыль ÷ выручка × 100%", "Валовая маржа по категориям за ноябрь 2026"),
}
FINANCIAL_METRICS = ("revenue", "cost", "gross_profit", "gross_margin")
DIMENSIONS = {
    "region": (r"по\s+(регион|город)|топ[- ]?\d+\s+(регион|город)", "region", "Регион"),
    "category": (r"по\s+категор|топ[- ]?\d+\s+категор", "category", "Категория"),
    "manager": (r"по\s+(менеджер|сотрудник)|топ[- ]?\d+\s+(менеджер|сотрудник)", "manager", "Менеджер"),
    "month": (r"по\s+месяц|помесяч", "date_trunc('month', sale_date)::date", "Месяц"),
    "week": (r"по\s+недел|понедельно|еженедельн|кажд\w+\s+недел", "date_trunc('week', sale_date)::date", "Неделя"),
    "day": (r"по\s+дням|по\s+дню|ежедневн|кажд\w+\s+день|подневно", "sale_date", "Дата"),
}
TIME_DIMENSIONS = {"month", "week", "day"}
TOTAL_INTENT = re.compile(r"\b(?:суммарн\w*|итого|всего|общ[а-я]+|одной цифрой|без разбивки|без группировки)\b")
FILTERS = {
    "region": {"Москва": r"москв|\bмск\b", "Санкт-Петербург": r"петербург|питер|\bспб\b", "Казань": "казан",
               "Новосибирск": "новосибирск", "Екатеринбург": "екатеринбург"},
    "category": {"Электроника": "электроник", "Одежда": "одежд", "Дом и сад": "дом и сад|для дома",
                 "Продукты": "продукт"},
    "manager": {name: name.lower() for name in ("Ильин", "Смирнова", "Орлов", "Кузнецова", "Белов", "Громова")},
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


def catalog():
    return [
        dict(id=key, name=name, unit=unit, formula=formula, example=example)
        for key, (name, unit, _, _, formula, example) in METRICS.items()
    ]


def clarification(text, keys=(), reason="metric"):
    return dict(type="clarify", reason=reason, text=text,
                options=[dict(label=METRICS[key][0], metric_id=key) for key in keys])


def metric_mentions(question):
    normalized = question.lower().replace("ё", "е")
    keys = [key for key, (_, _, pattern, _, _, _) in METRICS.items() if re.search(pattern, normalized)]
    if "gross_profit" in keys and "gross_margin" in keys and re.search(r"\bмарж\w*\s+в рубл", normalized):
        keys.remove("gross_margin")
    return keys


def missing_financial_data(question):
    unavailable = (
        (r"\bчист\w*\s+прибыл|\bоперационн\w*\s+прибыл|\bebitda\b",
         "В базе есть выручка и тестовая себестоимость. Для этого показателя нужны операционные расходы, налоги и другие статьи отчёта о прибылях и убытках."),
        (r"\bденежн\w+\s+поток|\bcash\s*flow\b|\bликвидност",
         "В базе нет платёжных операций, остатков на счетах и обязательств, поэтому этот показатель по продажам не рассчитать."),
        (r"\bндс\b|\bналог\b|\broi\b|\bплан[ -]факт|\bбюджет",
         "Для этого расчёта нужны дополнительные данные, например налоговые ставки и база, суммы вложений или утверждённый план. В базе проекта есть только продажи и тестовая себестоимость."),
    )
    return next((message for pattern, message in unavailable if re.search(pattern, question)), None)


def grouping_mentions(question):
    dimensions = [key for key, (pattern, _, _) in DIMENSIONS.items() if re.search(pattern, question)]
    if not dimensions and re.search(r"\bдинамик|\bкак\s+(?:изменял|менял)", question):
        return ["month"]
    return dimensions


def requested_filters(question):
    normalized = question.lower().replace("ё", "е")
    filters = {
        column: [label for label, pattern in labels.items() if re.search(pattern, normalized)]
        for column, labels in FILTERS.items()
    }
    return {column: values for column, values in filters.items() if 0 < len(values) < len(FILTERS[column])}


def period(question, latest, *, today=None):
    today = today or date.today()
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
        rf"\b(прошл\w*|предыдущ\w*|последн\w*)?\s*(\d{{1,3}}|{counts})\s+(?:дня|дней|день|суток)\b", question,
    )
    if relative_days:
        word = relative_days[2]
        count = int(word) if word.isdigit() else SHORT_NUMBERS[word]
        if not 1 <= count <= 366:
            raise ValueError("Укажи период от 1 до 366 дней.")
        previous_days = (relative_days[1] or "").startswith(("прошл", "предыдущ"))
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
    if "квартал" in question:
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


def interpret(question, latest, selected_metric=None):
    normalized = question.lower().replace("ё", "е")
    if not selected_metric and (unavailable := missing_financial_data(normalized)):
        return clarification(unavailable, FINANCIAL_METRICS, reason="data")
    keys = [selected_metric] if selected_metric else metric_mentions(question)
    if len(keys) != 1:
        if len(keys) > 1:
            return clarification("Какой показатель посчитать в этом отчёте?", keys)
        if re.search(r"\bпродаж", normalized):
            return clarification("Что посчитать под продажами?", METRICS)
        if re.search(r"\bприбыл", normalized):
            return clarification("Какую прибыль посчитать? По текущим данным доступна валовая прибыль.",
                                 ("gross_profit",), reason="data")
        return clarification("Такого показателя пока нет в каталоге. Можно выбрать один из доступных.", METRICS)
    try:
        start, end, assumed = period(normalized, latest)
    except ValueError as error:
        return clarification(str(error), reason="period")
    dimensions = grouping_mentions(normalized)
    if len(dimensions) > 1:
        return clarification("Оставь в вопросе одну группировку для этого отчёта.", reason="dimension")
    limit = re.search(r"\bтоп[- ]?(\d{1,3})\b", normalized)
    return Plan(keys[0], start, min(end, latest) if start <= latest else end, assumed,
                dimensions[0] if dimensions else None,
                requested_filters(normalized),
                min(max(int(limit[1]), 1), 100) if limit else None,
                requested_end=end if start <= latest < end else None)


def query_for(plan):
    _, _, _, expression, _, _ = METRICS[plan.metric]
    dimension = DIMENSIONS[plan.dimension][1] if plan.dimension else None
    params = [plan.start, plan.end]
    conditions = ["sale_date BETWEEN %s AND %s"]
    for column, values in plan.filters.items():
        if column not in FILTERS:
            raise ValueError("Неизвестный фильтр")
        conditions.append(f"{column} = ANY(%s)")
        params.append(values)
    selection = f"{dimension} AS dim, " if dimension else ""
    sql = f"SELECT {selection}{expression} AS value\nFROM analytics.sales\nWHERE " + "\n  AND ".join(conditions)
    if dimension:
        sql += "\nGROUP BY 1\nORDER BY " + ("1" if plan.dimension in TIME_DIMENSIONS else "value DESC, 1")
        if plan.limit:
            sql += "\nLIMIT %s"
            params.append(plan.limit)
    return sql, params


def format_amount(value, unit):
    text = f"{value:,.2f}".rstrip("0").rstrip(".") if isinstance(value, float) else f"{value:,}"
    return text.replace(",", " ").replace(".", ",") + f" {unit}"


def amount_sentence(prefix, value, unit):
    return (prefix + format_amount(value, unit)).rstrip(".") + "."


def drill_targets(plan, rows):
    """Keep exact bucket boundaries separate from localized chart labels."""
    for key, _ in rows:
        if plan.dimension in TIME_DIMENSIONS:
            end = key
            if plan.dimension == "month":
                end = key.replace(day=monthrange(key.year, key.month)[1])
            elif plan.dimension == "week":
                end += timedelta(days=6)
            yield {"start": max(key, plan.start).isoformat(), "end": min(end, plan.end).isoformat()}
        elif key in FILTERS[plan.dimension]:
            field = {"region": "regions", "category": "categories", "manager": "managers"}[plan.dimension]
            yield {field: [key]}
        else:
            yield None


def make_answer(plan, latest, rows, sql, params):
    name, unit, _, _, formula, _ = METRICS[plan.metric]
    numeric = float if unit == "%" else int
    chart = None
    value = None
    if plan.start > latest:
        text = f"За этот период данных ещё нет. Последняя доступная дата — {latest:%d.%m.%Y}."
    elif plan.dimension:
        data = rows
        partial = []
        if plan.dimension == "month":
            data = [(f"{MONTH_LABELS[day.month - 1]} {day.year}", metric) for day, metric in rows]
            partial = [day < plan.start or date(day.year, day.month, monthrange(day.year, day.month)[1]) > plan.end
                       for day, _ in rows]
        elif plan.dimension == "week":
            data = [(f"{max(day, plan.start):%d.%m}–{min(day + timedelta(days=6), plan.end):%d.%m.%Y}", metric)
                    for day, metric in rows]
            partial = [day < plan.start or day + timedelta(days=6) > plan.end for day, _ in rows]
        elif plan.dimension == "day":
            data = [(f"{day:%d.%m.%Y}", metric) for day, metric in rows]
        chart = dict(kind="line" if plan.dimension in TIME_DIMENSIONS else "bar", labels=[row[0] for row in data],
                     values=[numeric(row[1]) for row in data], dimension=DIMENSIONS[plan.dimension][2], partial=partial,
                     targets=list(drill_targets(plan, rows)))
        if data:
            label, largest = max(data, key=lambda row: row[1])
            text = amount_sentence(f"Максимум — {label}, ", numeric(largest), unit)
        else:
            text = "За выбранный период и с этими фильтрами данных нет."
    else:
        value = numeric(rows[0][0]) if rows[0][0] is not None else None
        text = amount_sentence(f"{name} — ", value, unit) if value is not None else "Данных для расчёта нет."
    filter_labels = {"region": "Регион", "category": "Категория", "manager": "Менеджер"}
    filters = ", ".join(f"{filter_labels[key]} — {', '.join(values)}" for key, values in plan.filters.items())
    coverage = (f"Запрошено по {plan.requested_end:%d.%m.%Y}. Учтены данные по {plan.end:%d.%m.%Y}."
                if plan.requested_end else None)
    return dict(type="answer", text=text, metric=name, unit=unit, chart=chart, value=value,
                sql=sql, parameters=params, explain=dict(
                    formula=formula, period=f"{plan.start:%d.%m.%Y} – {plan.end:%d.%m.%Y}",
                    assumed_period=plan.assumed_period, filters=filters or "Все данные за период",
                    source="PostgreSQL · analytics.sales", freshness=f"{latest:%d.%m.%Y}", coverage=coverage))
