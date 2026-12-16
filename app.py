import re
import os
from dataclasses import replace
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg import OperationalError
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, field_validator

from bi import (CALENDAR_DIMENSIONS, EXTRA_METRICS, METRICS, STEPS, TIME_DIMENSIONS, TOTAL_INTENT, catalog, clarification, complete_periods, grouping_mentions,
                fill_demo_gaps, interpret, make_answer, metric_mentions, query_for, requested_filters)
from chat import ChatTurn, Mode, chat_answer, use_chat
from database import ROOT, connect, latest_sale
from diagnosis import add_analysis, analysis_questions, comparison_period, diagnostic_query, verified_analysis
from explore import EXPLAIN_EDIT, follow_up, report_title
from giga import Advice, GigaChatError, ReportIntent, load_client
from quota import token_budget
from time_windows import DEMO, SALES, WINDOW_WORDS, day_bounds, moscow_now, stamp

app = FastAPI(title="BI без аналитика")
DIST = ROOT / "dist"


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    metric_id: str | None = None
    context_question: str | None = Field(default=None, min_length=1, max_length=500)
    previous_plan: ReportIntent | None = None
    prefer_local: bool = False
    mode: Mode = "auto"
    chat_history: list[ChatTurn] = Field(default_factory=list, max_length=4)

    @field_validator("question", "context_question", mode="before")
    @classmethod
    def trim_question(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("metric_id")
    @classmethod
    def valid_metric(cls, value):
        if value is not None and value not in METRICS:
            raise ValueError("Такого показателя нет в каталоге")
        return value


class SaveQuestion(Question):
    plan: ReportIntent | None = None
    parser: Literal["local", "gigachat"] = "local"
    assumed_period: bool = False
    advice: Advice | None = None
    advice_source: Literal["local", "gigachat"] = "local"
    detailed: bool = False


class ExploreRequest(BaseModel):
    plan: ReportIntent
    detailed: bool = False


@app.exception_handler(OperationalError)
def database_unavailable(request: Request, exc: OperationalError):
    return JSONResponse(status_code=503, content={"detail": "PostgreSQL недоступен. Проверь запуск базы данных."})


@app.get("/api/health")
def health():
    with connect() as connection:
        latest = latest_sale(connection)
    client = load_client()
    return {"status": "ok", "database": "PostgreSQL", "latest_sale": latest, "demo": DEMO,
            "metric_catalog": os.environ.get("BI_METRICS_SOURCE", "file"),
            "mode": "gigachat" if client else "local", "model": client.model if client else None}


@app.get("/api/catalog")
def metrics():
    return catalog()


@app.get("/api/metrics/search")
def metric_search(q: str = Query(min_length=1, max_length=500)):
    from metric_catalog import search_metrics
    try:
        return {"candidates": search_metrics(q)}
    except Exception:
        raise HTTPException(503, "Векторный поиск метрик временно недоступен.") from None


@app.get("/api/ai-budget")
def ai_budget():
    return token_budget.status()


def data_date():
    with connect() as connection:
        latest = latest_sale(connection)
    if latest is None:
        raise HTTPException(503, "В базе ещё нет данных о продажах.")
    return latest


def question_with_context(body):
    if body.context_question and not body.metric_id:
        answer_phrase = body.question.lower().strip(" .!?")
        for prefix in ("по ", "давай ", "посчитай "):
            answer_phrase = answer_phrase.removeprefix(prefix)
        if answer_phrase in ("выручка", "выручке", "выручку", "доход", "оборот", "заказы",
                             "количеству заказов", "количество заказов", "средний чек",
                             "среднему чеку", "единицы", "проданные единицы", "штуки",
                             "себестоимость", "валовая прибыль", "валовую прибыль", "валовой прибыли",
                             "валовая маржа", "валовую маржу", "валовой марже", "маржа"):
            mentions = metric_mentions(answer_phrase)
            if len(mentions) == 1:
                return body.context_question, mentions[0]
    return body.question, body.metric_id


def resolve_plan(question, latest, metric_id, client):
    local = interpret(question, latest, metric_id)
    if isinstance(local, dict) and local["reason"] == "metric" and re.search(
            r"\b(?:продаж|продал|продан|реализова)", question.lower()):
        return local, "local", None
    if not client or (not isinstance(local, dict) and (
        (not local.assumed_period and re.search(r"\b20\d{2}\b|с начала|полугод|квартал", question.lower()))
        or local.window or local.rank or local.dimension in STEPS or local.days or local.secondary
        or local.more or local.metric in EXTRA_METRICS or local.min_amount or local.max_amount
    )):
        return local, "local", None
    if isinstance(local, dict) and (local["reason"] in {"period", "dimension", "data"}
                                   or (not metric_id and len(metric_mentions(question)) > 1)):
        return local, "local", None
    try:
        plan = client.interpret(question, latest, metric_id).to_plan(latest)
    except GigaChatError as error:
        return local, "local", str(error)
    if isinstance(plan, dict) and not isinstance(local, dict) and plan["reason"] == "metric":
        return local, "local", None
    if not isinstance(local, dict) and not isinstance(plan, dict):
        # Preserve periods and filters that can already be verified from the question.
        dates = {} if local.assumed_period else {
            "start": local.start, "end": local.end, "assumed_period": False, "requested_end": local.requested_end,
        }
        normalized = question.lower().replace("ё", "е")
        dimension = local.dimension or plan.dimension
        if not plan.rank and not grouping_mentions(normalized) and (TOTAL_INTENT.search(normalized) or dimension in TIME_DIMENSIONS):
            dimension = None
        if local.dimension or TOTAL_INTENT.search(normalized) or (dimension in local.filters and not plan.rank):
            return replace(local, **dates), "gigachat", None
        plan = replace(plan, metric=local.metric, dimension=dimension, limit=local.limit,
                       rank=plan.rank if dimension else "", secondary="", more=(), **dates)
    if not isinstance(plan, dict):
        # A provider may resolve an unfamiliar metric synonym. Re-apply local
        # time parsing so that no sub-day question can become a 90-day report.
        if isinstance(local, dict) and WINDOW_WORDS.search(question.lower()):
            precise = interpret(question, latest, plan.metric)
            if isinstance(precise, dict):
                return precise, "local", None
            return precise, "gigachat", None
        text = question.lower()
        money_filter = bool(re.search(r"(?:свыше|дороже|более|от|до|сумм\w*)\s+\d+", text))
        plan = replace(plan, filters=requested_filters(question),
                       days=plan.days if re.search(r"будн|выходн|рабоч\w* дн", text) else "",
                       min_amount=plan.min_amount if money_filter else 0,
                       max_amount=plan.max_amount if money_filter else 0)
    return plan, "gigachat", None


def report_for(question, plan, latest, parser, notice=None, *, detailed=False, explicit=None, client=None, saved=None):
    if isinstance(plan, dict):
        return dict(plan, question=question, parser=parser, parser_notice=notice)
    timed = bool(plan.window or plan.dimension in STEPS)
    if timed and not DEMO:
        with connect() as connection:
            has_time = connection.execute("""SELECT 1 FROM information_schema.columns
                WHERE table_schema='analytics' AND table_name='sales' AND column_name='sold_at'
                AND data_type='timestamp with time zone'""").fetchone()
        if not has_time:
            return dict(clarification("В источнике нет времени оплаты sold_at. Доступны отчёты по дням.",
                                      reason="data"), question=question)
    if plan.rank:
        with connect() as connection:
            earliest = connection.execute(f"SELECT min(sale_date) FROM {SALES}").fetchone()[0]
        try:
            plan = complete_periods(plan, earliest, latest, moscow_now())
        except ValueError as exc:
            return dict(clarification(str(exc), reason="period"), question=question)
    if plan.dimension in STEPS and not plan.rank:
        first, last = plan.window or day_bounds(plan.start, plan.end)
        if (last - first) / STEPS[plan.dimension] > 2200:
            return dict(clarification("Слишком много точек. Сократи интервал или выбери более крупную разбивку.",
                                      reason="period"), question=question)
    try:
        reference = comparison_period(plan, latest, explicit)
        if reference == (plan.start, plan.end):
            raise ValueError("Для сравнения укажи два разных периода.")
    except ValueError as error:
        return dict(clarification(str(error), reason="period"), question=question,
                    parser=parser, parser_notice=notice)
    sql, params = query_for(plan)
    comparison_sql, comparison_params = diagnostic_query(plan, reference)
    with connect() as connection:
        connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        rows = connection.execute(sql, params).fetchmany(2501)
        if len(rows) > 2500:
            return dict(clarification("Более 2500 строк. Выбери меньший период или меньше группировок.",
                                      reason="dimension"), question=question)
        totals = None if plan.rank else connection.execute(comparison_sql, comparison_params).fetchall()
        if timed:
            fresh = connection.execute(f"SELECT MAX(sold_at) FROM {SALES}").fetchone()[0]
    rows = fill_demo_gaps(plan, rows, moscow_now())
    report = dict(make_answer(plan, latest, rows, sql, params), question=question, metric_id=plan.metric,
                  parser=parser, parser_notice=notice, plan=ReportIntent.from_plan(plan))
    if timed and fresh:
        report["explain"]["freshness"] = stamp(fresh) + " МСК"
        if plan.window and not DEMO and fresh < plan.window[0]:
            report.update(value=None, text="За выбранное время записей нет. Последняя продажа — " + stamp(fresh) + " МСК.")
    if plan.rank:
        report["explain"]["whole_periods"] = plan.dimension in CALENDAR_DIMENSIONS
        return report
    summary = verified_analysis(plan, reference, totals)
    if any(fact["metric"] == "orders" and fact["current"] for fact in summary["facts"]):
        report["overview"] = {key: summary[key] for key in ("facts", "previous_period", "comparable")}
    if not detailed:
        return report
    return add_analysis(report, plan, reference, totals, client,
                        saved.advice if saved else None, saved.advice_source if saved else "local", analysis=summary)


@app.post("/api/explore")
def explore(body: ExploreRequest):
    latest = data_date()
    plan = body.plan.to_plan(latest)
    if isinstance(plan, dict):
        raise HTTPException(422, "Сначала уточни параметры отчёта.")
    return report_for(report_title(plan), plan, latest, "local", detailed=body.detailed)


@app.post("/api/ask")
def ask(body: Question):
    question, metric_id = question_with_context(body)
    latest = None
    if body.previous_plan and body.mode != "chat" and not metric_id and not body.previous_plan.issue:
        latest = data_date()
        previous = body.previous_plan.to_plan(latest)
        edit = question.lower().replace("ё", "е")
        explain = EXPLAIN_EDIT.fullmatch(edit) or re.fullmatch(r"(?:а )?почему именно (?:она|он|эта неделя|этот месяц|этот день)[?!.]*", edit)
        if previous.rank and (explain or re.fullmatch(r"(?:а )?(?:по дням|разбери лидера|покажи по дням)[?!.]*", edit)):
            ranking = report_for(question, previous, latest, "local")
            targets = (ranking.get("chart") or {}).get("targets", [])
            if not targets or not targets[0]:
                return ranking
            updated = body.previous_plan.model_dump()
            updated.update(targets[0])
            updated.update(rank="", limit=0, secondary="", dimension={"week":"day", "month":"day", "quarter":"month"}.get(previous.dimension, "category"))
            previous = ReportIntent.model_validate(updated).to_plan(latest)
            if not explain:
                return report_for(report_title(previous), previous, latest, "local")
        if explain:
            title = f"{question} · {report_title(previous)}"
            return report_for(title, previous, latest, "local", detailed=True,
                              client=None if body.prefer_local else load_client())
        edited = follow_up(question, previous, latest)
        if edited is not None:
            title = question if isinstance(edited, dict) else report_title(edited)
            return report_for(title, edited, latest, "local")
    client = None if body.prefer_local else load_client()
    if use_chat(question, body.mode, metric_id):
        return chat_answer(question, body.chat_history, client)
    latest = latest or data_date()
    analysis_request = analysis_questions(question)
    plan_question = analysis_request[0] if analysis_request else question
    if analysis_request and not metric_id and not metric_mentions(plan_question):
        candidate = interpret(plan_question, latest)
        if not isinstance(candidate, dict) or candidate["reason"] != "data":
            metric_id = "revenue"
    # A parsed pair has already been separated into two time ranges. Sending
    # only half a comparison to the intent model can trigger a false ambiguity.
    if analysis_request and analysis_request[1] and (metric_id or metric_mentions(plan_question)):
        plan, parser, notice = interpret(plan_question, latest, metric_id), "local", None
    else:
        plan, parser, notice = resolve_plan(plan_question, latest, metric_id, client)
    if analysis_request and metric_id and isinstance(plan, dict) and plan["reason"] == "metric":
        plan, parser = interpret(plan_question, latest, metric_id), "local"
    return report_for(question, plan, latest, parser, notice, detailed=bool(analysis_request),
                      explicit=analysis_request[1] if analysis_request else None, client=None if notice else client)


@app.get("/api/reports")
def reports():
    with connect() as connection:
        rows = connection.execute("""
            SELECT id, question, answer, created_at
            FROM workspace.reports
            ORDER BY id DESC LIMIT 50
        """).fetchall()
    return [dict(id=row[0], question=row[1], answer=row[2], created_at=row[3]) for row in rows]


@app.post("/api/reports", status_code=201)
def save_report(body: SaveQuestion):
    if body.plan:
        latest = data_date()
        plan = body.plan.to_plan(latest)
        if not isinstance(plan, dict):
            if body.metric_id and plan.metric != body.metric_id:
                raise HTTPException(422, "Показатель в плане отчёта не совпадает с выбранным.")
            plan = replace(plan, assumed_period=body.assumed_period)
        analysis_request = analysis_questions(body.question)
        answer = report_for(body.question, plan, latest, body.parser, detailed=body.detailed or bool(analysis_request),
                            explicit=analysis_request[1] if analysis_request else None, saved=body)
    else:
        answer = ask(body)
    if answer["type"] != "answer":
        raise HTTPException(422, "Перед сохранением уточни параметры отчёта.")
    snapshot = jsonable_encoder(answer)
    with connect(read_only=False) as connection:
        row = connection.execute("""
            INSERT INTO workspace.reports (question, answer)
            VALUES (%s, %s) RETURNING id, created_at
        """, (answer["question"], Jsonb(snapshot))).fetchone()
    return dict(id=row[0], question=answer["question"], answer=snapshot, created_at=row[1])


app.mount("/assets", StaticFiles(directory=DIST / "assets", check_dir=False), name="assets")


@app.get("/", include_in_schema=False)
def index():
    if not (DIST / "index.html").is_file():
        raise HTTPException(503, "Сначала собери Vue-фронтенд командой npm run build.")
    return FileResponse(DIST / "index.html")
