"""Short, unambiguous edits to a previously validated report."""
import re
from dataclasses import replace

from bi import (DIMENSIONS, FILTERS, METRICS, MONTHS, clarification, grouping_mentions,
                interpret, metric_mentions, period, requested_filters)

MONTH_NAME = rf"(?:{'|'.join(MONTHS)}|май|мае)\w*"
DATE_EDIT = re.compile(
    rf"(?:за |в )?(?:{MONTH_NAME}(?: 20\d{{2}})?|20\d{{2}}(?: год)?|"
    r"(?:прошл|текущ|последн)\w* (?:\d+ )?(?:месяц|недел|дн|год|квартал)\w*|"
    r"[1-4] квартал(?: 20\d{2})?|вчера|сегодня|позавчера)"
)
GROUP_EDIT = re.compile(r"по (?:дням недели|кварталам|неделям|месяцам|дням|менеджерам|регионам|городам|категориям|сотрудникам)|"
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
    parts.append(plan.interval_label())
    return " · ".join(parts)


def follow_up(question, previous, latest):
    """Only inherit filters when the entire utterance is an edit."""
    text = question.lower().replace("ё", "е").strip(" ?.!")
    tail = re.sub(r"^(?:а |и )?(?:теперь |еще )?(?:покажи |давай )?", "", text)
    # Apply both edits only when the entire phrase is a date plus a recognized
    # grouping/filter. A fresh standalone question must not inherit context.
    date_part = DATE_EDIT.match(tail)
    if date_part and date_part.end() < len(tail) and tail[date_part.end()] == " ":
        change = tail[date_part.end():].strip()
        if GROUP_EDIT.fullmatch(change) or change.startswith(("только ", "в ", "по ")):
            dated = follow_up(date_part[0], previous, latest)
            if isinstance(dated, dict):
                return dated
            if dated is not None:
                result = follow_up(change, dated, latest)
                if result is not None:
                    return result
                return clarification("Уточни разрез или фильтр для нового периода.", reason="filter")
    if previous.rank:
        if re.fullmatch(r"(?:самая |самый |самое )?(?:худш\w*|слаб\w*|наименее прибыльн\w*)", tail):
            return replace(previous, rank="asc")
        if re.fullmatch(r"(?:самая |самый |самое )?(?:лучш\w*|прибыльн\w*)", tail):
            return replace(previous, rank="desc")
    if tail in {"по часам", "почасово", "по минутам", "каждые 15 минут", "по 15 минут"}:
        return replace(previous, dimension=grouping_mentions(tail)[0], limit=None, rank="", secondary="")
    if re.fullmatch(r"за (?:последн\w* |прошл\w* |текущ\w* )?(?:\d+ )?(?:час\w*|минут\w*|полчаса|сутки|день|дня|дней)(?: по мск)?", tail):
        changed = interpret(tail, latest, previous.metric)
        if isinstance(changed, dict):
            return changed
        return replace(changed, filters=previous.filters, dimension=previous.dimension)
    if tail in {"без фильтров", "убери фильтры", "все данные"}:
        return replace(previous, filters={}, min_amount=0, max_amount=0, days="")
    if tail in {"итого", "всего", "общий итог", "одной цифрой", "без разбивки", "без группировки"}:
        return replace(previous, dimension=None, limit=None, rank="", secondary="")
    if GROUP_EDIT.fullmatch(tail):
        return replace(previous, dimension=grouping_mentions(tail)[0], limit=None, rank="", secondary="")
    try:
        filters = requested_filters(tail)
    except ValueError as exc:
        return clarification(str(exc), reason="data")
    if len(filters) == 1:
        column, values = next(iter(filters.items()))
        if len(values) == 1:
            stem = FILTERS[column][values[0]]
            if re.fullmatch(rf"(?:(?:в|во|по|для|только|только в|только по) )?(?:санкт[- ])?(?:{stem})\w*", tail):
                return replace(previous, filters={**previous.filters, column: values},
                               secondary="" if column in {previous.dimension, previous.secondary} else previous.secondary,
                               limit=None if previous.dimension == column else previous.limit,
                               rank="" if previous.dimension == column else previous.rank,
                               dimension=None if previous.dimension == column else previous.dimension)
    tail = tail.removeprefix("только ")
    if DATE_EDIT.fullmatch(tail) or re.fullmatch(
        r"с начала (?:месяца|года|недели|квартала)|(?:за )?(?:[iv]+|[1-4]|перв\w*|втор\w*) (?:квартал|полугодие)(?: 20\d{2})?", tail
    ):
        if not re.search(r"\b20\d{2}\b", tail) and re.search(MONTH_NAME, tail):
            tail += f" {previous.start.year}"
        try:
            start, end, assumed = period(tail, latest)
        except ValueError as exc:
            return clarification(str(exc), reason="period")
        if not assumed:
            clipped = start <= latest < end
            return replace(previous, start=start, end=latest if clipped else end, assumed_period=False,
                           requested_end=end if clipped else None, window=None)
    if tail != text and METRIC_EDIT.fullmatch(tail):
        return replace(previous, metric=metric_mentions(tail)[0], more=())
    return None
