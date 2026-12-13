from dataclasses import replace
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg import OperationalError
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, field_validator

from bi import (METRICS, TIME_DIMENSIONS, TOTAL_INTENT, catalog, clarification, grouping_mentions,
                interpret, make_answer, metric_mentions, query_for, requested_filters)
from chat import ChatTurn, Mode, chat_answer, use_chat
from database import ROOT, connect, latest_sale
from diagnosis import add_analysis, analysis_questions, comparison_period, diagnostic_query
from giga import Advice, GigaChatError, ReportIntent, load_client
from quota import token_budget

app = FastAPI(title="BI без аналитика")
DIST = ROOT / "dist"


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    metric_id: str | None = None
    context_question: str | None = Field(default=None, min_length=1, max_length=500)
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


@app.exception_handler(OperationalError)
def database_unavailable(request: Request, exc: OperationalError):
    return JSONResponse(status_code=503, content={"detail": "PostgreSQL недоступен. Проверь запуск базы данных."})


@app.get("/api/health")
def health():
    with connect() as connection:
        latest = latest_sale(connection)
    client = load_client()
    return {"status": "ok", "database": "PostgreSQL", "latest_sale": latest,
            "mode": "gigachat" if client else "local", "model": client.model if client else None}


@app.get("/api/catalog")
def metrics():
    return catalog()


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
    if not client:
        return local, "local", None
    if isinstance(local, dict) and (local["reason"] in {"period", "dimension", "data"}
                                   or (not metric_id and len(metric_mentions(question)) > 1)):
        return local, "local", None
    try:
        plan = client.interpret(question, latest, metric_id).to_plan(latest)
    except GigaChatError as error:
        return local, "local", str(error)
    if not isinstance(local, dict) and not isinstance(plan, dict):
        # Preserve periods and filters that can already be verified from the question.
        dates = {} if local.assumed_period else {
            "start": local.start, "end": local.end, "assumed_period": False, "requested_end": local.requested_end,
        }
        normalized = question.lower().replace("ё", "е")
        dimension = local.dimension or plan.dimension
        if not grouping_mentions(normalized) and (TOTAL_INTENT.search(normalized) or dimension in TIME_DIMENSIONS):
            dimension = None
        plan = replace(plan, metric=local.metric, dimension=dimension, limit=local.limit or plan.limit, **dates)
    if not isinstance(plan, dict):
        plan = replace(plan, filters=requested_filters(question))
    return plan, "gigachat", None


def report_for(question, plan, latest, parser, notice=None):
    if isinstance(plan, dict):
        return dict(plan, question=question, parser=parser, parser_notice=notice)
    sql, params = query_for(plan)
    with connect() as connection:
        rows = connection.execute(sql, params).fetchall()
    return dict(make_answer(plan, latest, rows, sql, params), question=question, metric_id=plan.metric,
                parser=parser, parser_notice=notice, plan=ReportIntent.from_plan(plan))


def detailed_report(report, plan, latest, explicit, client=None, saved=None):
    try:
        reference = comparison_period(plan, latest, explicit)
        if reference == (plan.start, plan.end):
            raise ValueError("Для сравнения укажи два разных периода.")
    except ValueError as error:
        return dict(clarification(str(error), reason="period"), question=report["question"],
                    parser=report["parser"], parser_notice=report["parser_notice"])
    sql, params = diagnostic_query(plan, reference)
    with connect() as connection:
        rows = connection.execute(sql, params).fetchall()
    return add_analysis(report, plan, reference, rows, client,
                        saved.advice if saved else None, saved.advice_source if saved else "local")


@app.post("/api/ask")
def ask(body: Question):
    question, metric_id = question_with_context(body)
    client = None if body.prefer_local else load_client()
    if use_chat(question, body.mode, metric_id):
        return chat_answer(question, body.chat_history, client)
    latest = data_date()
    analysis_request = analysis_questions(question)
    plan_question = analysis_request[0] if analysis_request else question
    if analysis_request and not metric_id and not metric_mentions(plan_question):
        candidate = interpret(plan_question, latest)
        if not isinstance(candidate, dict) or candidate["reason"] != "data":
            metric_id = "revenue"
    plan, parser, notice = resolve_plan(plan_question, latest, metric_id, client)
    if analysis_request and metric_id and isinstance(plan, dict) and plan["reason"] == "metric":
        plan, parser = interpret(plan_question, latest, metric_id), "local"
    report = report_for(question, plan, latest, parser, notice)
    if analysis_request and report["type"] == "answer":
        return detailed_report(report, plan, latest, analysis_request[1], None if notice else client)
    return report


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
        answer = report_for(body.question, plan, latest, body.parser)
        analysis_request = analysis_questions(body.question)
        if analysis_request and answer["type"] == "answer":
            answer = detailed_report(answer, plan, latest, analysis_request[1], saved=body)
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
