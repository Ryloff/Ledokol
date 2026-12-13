"""Short, unambiguous edits to a previously validated report."""
import re
from dataclasses import replace

from bi import (DIMENSIONS, FILTERS, METRICS, MONTHS, clarification, grouping_mentions,
                metric_mentions, period, requested_filters)

MONTH_NAME = rf"(?:{'|'.join(MONTHS)}|май|мае)\w*"
DATE_EDIT = re.compile(
    rf"(?:за |в )?(?:{MONTH_NAME}(?: 20\d{{2}})?|20\d{{2}}(?: год)?|"
    r"(?:прошл|текущ|последн)\w* (?:\d+ )?(?:месяц|недел|дн|год|квартал)\w*|"
    r"[1-4] квартал(?: 20\d{2})?|вчера|сегодня|позавчера)"
)
GROUP_EDIT = re.compile(r"по (?:неделям|месяцам|дням|менеджерам|регионам|городам|категориям|сотрудникам)|"
                        r"помесячно|понедельно|ежедневно")
METRIC_EDIT = re.compile(r"(?:по )?(?:выручк[аеу]|заказы|количество заказов|средний чек|"
                         r"валов(?:ая|ую) прибыл[ьи]|марж[ау]|валовая маржа|себестоимость|штуки)")
EXPLAIN_EDIT = re.compile(r"(?:а )?(?:почему(?: так)?|в чем причина|что повлияло(?: на это)?|"
                          r"объясни (?:результат|изменение|падение|рост)|что делать|как это улучшить)[?!.]*")


def report_title(plan):
    parts = [METRICS[plan.metric][0]]
    if plan.dimension:
        parts.append(DIMENSIONS[plan.dimension][2] + (f" · топ-{plan.limit}" if plan.limit else ""))
    parts.extend(", ".join(values) for values in plan.filters.values())
    parts.append(f"{plan.start:%d.%m.%Y} – {plan.end:%d.%m.%Y}")
    return " · ".join(parts)


def follow_up(question, previous, latest):
    """Only inherit filters when the entire utterance is an edit."""
    text = question.lower().replace("ё", "е").strip(" ?.!")
    tail = re.sub(r"^(?:а |и )?(?:теперь |еще )?(?:покажи |давай )?", "", text)
    if tail in {"без фильтров", "убери фильтры", "все данные"}:
        return replace(previous, filters={})
    if tail in {"итого", "всего", "общий итог", "одной цифрой", "без разбивки", "без группировки"}:
        return replace(previous, dimension=None, limit=None)
    if GROUP_EDIT.fullmatch(tail):
        return replace(previous, dimension=grouping_mentions(tail)[0], limit=None)
    filters = requested_filters(tail)
    if len(filters) == 1:
        column, values = next(iter(filters.items()))
        if len(values) == 1:
            stem = FILTERS[column][values[0]]
            if re.fullmatch(rf"(?:(?:в|во|по|для|только|только в) )?(?:санкт[- ])?(?:{stem})\w*", tail):
                return replace(previous, filters={**previous.filters, column: values}, limit=None,
                               dimension=None if previous.dimension == column else previous.dimension)
    if DATE_EDIT.fullmatch(tail):
        if not re.search(r"\b20\d{2}\b", tail) and re.search(MONTH_NAME, tail):
            tail += f" {previous.start.year}"
        try:
            start, end, assumed = period(tail, latest)
        except ValueError as exc:
            return clarification(str(exc), reason="period")
        if not assumed:
            clipped = start <= latest < end
            return replace(previous, start=start, end=latest if clipped else end, assumed_period=False,
                           requested_end=end if clipped else None)
    if tail != text and METRIC_EDIT.fullmatch(tail):
        return replace(previous, metric=metric_mentions(tail)[0])
    return None
