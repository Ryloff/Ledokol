import re
from calendar import monthrange
from datetime import date, timedelta

from bi import DIMENSIONS, METRICS, format_amount, period
from giga import Advice, GigaChatError

ANALYSIS_QUESTION = re.compile(
    r"\b(?:почему|из-за чего|что повлияло|проанализируй|"
    r"как\b.{0,60}\b(?:увелич|подня|повыс|улучш|растит|нараст)|"
    r"что\s+(?:(?:можно|нужно|стоит)\s+)?(?:сделать|проверить|попробовать)|"
    r"посоветуй|рекомендац)"
)
COMPARISON = re.compile(r"\s+(?:по сравнению с|относительно|против|в сравнении с)\s+")
TOTAL = (0, 0, 0, 0)
DIMENSION_MASKS = {"region": 3, "category": 5, "manager": 6}


def analysis_questions(question):
    normalized = question.lower().replace("ё", "е")
    if not ANALYSIS_QUESTION.search(normalized):
        return None
    parts = COMPARISON.split(normalized, maxsplit=1)
    return parts[0], parts[1] if len(parts) == 2 else None


def move_month(day, delta):
    year, month = divmod(day.year * 12 + day.month - 1 + delta, 12)
    month += 1
    return date(year, month, min(day.day, monthrange(year, month)[1]))


def comparison_period(plan, latest, explicit):
    if explicit:
        if plan.assumed_period:
            raise ValueError("Укажи отчётный период перед словами «по сравнению с».")
        start, end, assumed = period(explicit, latest)
        if assumed:
            raise ValueError("Укажи месяц, квартал или год для сравнения.")
        return start, min(end, latest) if start <= latest else end
    end_of_month = monthrange(plan.end.year, plan.end.month)[1]
    if plan.start.day == 1 and (plan.end.day == end_of_month or plan.end == latest):
        months = (plan.end.year - plan.start.year) * 12 + plan.end.month - plan.start.month + 1
        start = move_month(plan.start, -months)
        end = plan.start - timedelta(days=1) if plan.end.day == end_of_month else move_month(plan.end, -months)
        return start, end
    return plan.start - (plan.end - plan.start) - timedelta(days=1), plan.start - timedelta(days=1)


def diagnostic_query(plan, reference):
    params = [plan.start, plan.end, *reference]
    conditions = ["sales.sale_date BETWEEN periods.start_date AND periods.end_date"]
    for column in DIMENSION_MASKS:
        if values := plan.filters.get(column):
            conditions.append(f"sales.{column} = ANY(%s)")
            params.append(values)
    conditions_sql = " AND ".join(conditions)
    query = f"""
        WITH periods(side, start_date, end_date) AS (
            VALUES ('current', %s::date, %s::date), ('previous', %s::date, %s::date)
        )
        SELECT periods.side, GROUPING(region, category, manager),
               COALESCE(region, category, manager) AS label,
               SUM(amount), COUNT(DISTINCT order_id), SUM(qty), SUM(cost)
        FROM periods
        JOIN analytics.sales AS sales ON {conditions_sql}
        GROUP BY periods.side, GROUPING SETS ((), (region), (category), (manager))
    """
    return query, params


def range_label(start, end):
    return f"{start:%d.%m.%Y} – {end:%d.%m.%Y}"


def change(current, previous):
    if current is None or previous is None:
        return dict(current=current, previous=previous, delta=None, percent=None)
    return dict(current=current, previous=previous, delta=current - previous,
                percent=round((current - previous) / previous * 100, 1) if previous else None)


def verified_analysis(plan, reference, rows):
    data = {"current": {}, "previous": {}}
    for side, mask, label, amount, orders, qty, cost in rows:
        data[side][mask, label] = (amount, orders, qty, cost)
    current, previous = (data[key].get((7, None), TOTAL) for key in ("current", "previous"))
    comparable = bool(current[1] and previous[1])
    metrics = [
        ("revenue", current[0], previous[0]),
        ("orders", current[1], previous[1]),
        ("avg_check", round(current[0] / current[1], 2) if current[1] else None,
         round(previous[0] / previous[1], 2) if previous[1] else None),
        ("units", current[2], previous[2]),
    ]
    if plan.metric in {"cost", "gross_profit", "gross_margin"}:
        gross = [revenue - cost for revenue, _, _, cost in (current, previous)]
        margins = [round(profit / values[0] * 100, 2) if values[0] else None
                   for profit, values in zip(gross, (current, previous))]
        metrics.extend([
            ("cost", current[3], previous[3]), ("gross_profit", *gross), ("gross_margin", *margins),
        ])
    facts = [
        dict(metric=metric, label=METRICS[metric][0], unit=METRICS[metric][1], **change(
            now if current[1] else None, then if previous[1] else None,
        ))
        for metric, now, then in metrics
    ]
    factors, groups = [], []
    if comparable:
        orders_effect = round((current[1] - previous[1]) * previous[0] / previous[1])
        factors = [
            dict(label="Изменение числа заказов", value=orders_effect),
            dict(label="Изменение среднего чека", value=current[0] - previous[0] - orders_effect),
        ]
        for dimension, mask in DIMENSION_MASKS.items():
            labels = {label for side in data.values() for group, label in side if group == mask}
            values = [dict(label=label, delta=data["current"].get((mask, label), TOTAL)[0]
                           - data["previous"].get((mask, label), TOTAL)[0]) for label in labels]
            ranked = sorted((item for item in values if item["delta"]),
                            key=lambda item: (-abs(item["delta"]), item["label"]))
            if ranked:
                groups.append(dict(dimension=DIMENSIONS[dimension][2], values=ranked[:3]))
    return dict(current_period=range_label(plan.start, plan.end), previous_period=range_label(*reference),
                comparable=comparable, facts=facts, factors=factors, groups=groups,
                focus_metric=METRICS[plan.metric][0], filters=plan.filters)


def local_advice(analysis):
    orders_delta = analysis["facts"][1]["delta"]
    hypotheses = [
        "Изменение числа заказов могло быть связано с посещаемостью, конверсией или наличием товара.",
        "Динамику среднего чека могли изменить цены, скидки или состав заказов.",
    ]
    first_action = (
        "Сверь трафик, конверсию и наличие товаров в просевших сегментах за те же даты."
        if orders_delta < 0 else
        "Проверь, какие товары и каналы дали рост заказов, и сравни их с сегментами без роста."
    )
    return Advice(hypotheses=hypotheses, actions=[
        first_action,
        "Попроси команду продаж сверить цены, скидки и состав корзины. Найди позиции, которые чаще исчезают из заказов или продаются со скидкой.",
        "Возьми одну версию причины и проверь её в пилоте. Сравни выручку, количество заказов и средний чек с похожим сегментом.",
    ], experiments=[
        "Набор к популярному товару. В одной группе покажи комплект с подходящим дополнением, в другой оставь отдельные товары. Сравни средний чек и конверсию.",
        "Возврат ходового товара. В категории с падением заказов восстанови наличие найденных популярных позиций, а похожую категорию используй для сравнения. Проверь число заказов и долю дней без товара.",
    ])


def explain_revenue(factors):
    orders, invoice = (factor["value"] for factor in factors)
    if orders == invoice == 0:
        return "Изменения выручки за счёт числа заказов и среднего чека не обнаружено."
    main = "число заказов" if abs(orders) >= abs(invoice) else "средний чек"
    if orders * invoice < 0:
        counter = "среднего чека" if main == "число заказов" else "числа заказов"
        return f"На выручку сильнее всего повлияло {main}. Изменение {counter} частично компенсировало этот вклад."
    if orders and invoice:
        direction = "повысили" if orders > 0 else "снизили"
        return f"Изменения числа заказов и среднего чека вместе {direction} выручку. Сильнее повлияло {main}."
    return f"Изменение выручки объясняется изменением показателя «{main}»."


def add_analysis(report, plan, reference, rows, client=None, saved_advice=None, saved_source="local"):
    analysis = verified_analysis(plan, reference, rows)
    report["analysis"] = analysis
    if not analysis["comparable"]:
        analysis["unavailable"] = "В одном из периодов нет заказов. Для вывода о динамике выбери два периода с данными."
        return report
    analysis["summary"] = explain_revenue(analysis["factors"])

    fact = next(fact for fact in analysis["facts"] if fact["metric"] == plan.metric)
    direction = "вырос" if fact["delta"] > 0 else "снизился" if fact["delta"] < 0 else "не изменился"
    report["text"] = f"Показатель «{fact['label']}» {direction}."
    if fact["delta"]:
        unit = "п. п." if fact["unit"] == "%" else fact["unit"]
        report["text"] += f" Разница — {format_amount(abs(fact['delta']), unit)}".rstrip(".") + "."
    if not report["chart"]:
        report["chart"] = dict(kind="bar", labels=["Базовый период", "Отчётный период"],
                               values=[fact["previous"], fact["current"]], dimension="Период")
    if saved_advice:
        advice, source = saved_advice, saved_source
    elif client:
        try:
            advice, source = client.advise(report["question"], analysis), "gigachat"
        except GigaChatError as error:
            advice, source = local_advice(analysis), "local"
            analysis["notice"] = str(error)
    else:
        advice, source = local_advice(analysis), "local"
    if not advice.experiments and not saved_advice:
        advice = advice.model_copy(update={"experiments": local_advice(analysis).experiments})
    analysis.update(advice=advice, source=source)
    return report
