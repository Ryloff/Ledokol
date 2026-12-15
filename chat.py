import re
from typing import Literal

from pydantic import BaseModel, Field

from bi import metric_mentions, missing_financial_data, ranking
from diagnosis import analysis_questions
from giga import GigaChatBudgetError, GigaChatError

Mode = Literal["auto", "report", "chat"]
DEFINITION = re.compile(
    r"^\W*(?:что\s+(?:такое|значит|означает)|чем\s+отлича|"
    r"как\s+(?:считается|рассчитывается|понимать|работает|посчитать|рассчитать)|"
    r"объясни\s+(?:простыми\s+словами\s+)?(?:понятие|термин|разницу))"
)
CREATIVE = re.compile(r"^\W*(?:напиши|составь|придумай|переведи|сочини|перефразируй|объясни)\b")
REPORT_SIGNAL = re.compile(
    r"\b(?:покаж\w*|вывед\w*|посчитай|отчет|график|сколько|сравни\w*|динамик\w*|"
    r"за\s+|по\s+(?:регионам|городам|категориям|менеджерам|месяцам))"
)
BUSINESS = re.compile(r"\b(?:продаж|продал|продан|марж|прибыл|заказ|выручк|чек|товар|оборот|конверс|возврат|платеж|сбыт|реализова)")
FINANCE = re.compile(r"\b(?:себестоим|cogs|ebitda|roi|ндс|налог|денежн\w+\s+поток|ликвидност|бюджет|план[ -]факт)")


class ChatTurn(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    answer: str = Field(min_length=1, max_length=6000)


def use_chat(question, mode, metric_id=None):
    if mode != "auto":
        return mode == "chat"
    if metric_id:
        return False
    normalized = question.lower().replace("ё", "е").strip()
    if DEFINITION.search(normalized):
        return True
    if re.search(r"\b(?:если|допустим|предположим)\b", normalized) and re.search(r"\d", normalized):
        return True
    if missing_financial_data(normalized) and REPORT_SIGNAL.search(normalized):
        return False
    has_business_topic = BUSINESS.search(normalized) or FINANCE.search(normalized)
    if ranking(normalized)[0] and (has_business_topic or re.search(r"\b(?:продал|заработал|менеджер|категор|денег|бизнес)", normalized)):
        return False
    if has_business_topic and re.search(r"\b(?:како|кака|каки|где|когда|скольк|кто|у кого|у нас|вчера|сегодня|последн)", normalized):
        return False
    if has_business_topic and analysis_questions(normalized):
        return False
    if CREATIVE.search(normalized) and not re.search(r"\b(?:отчет|график)\b", normalized):
        return True
    if re.search(r"\b(?:наша компания|у нас|наш бизнес|наши магазины)\b", normalized) and REPORT_SIGNAL.search(normalized):
        return False
    if metric_mentions(normalized):
        return False
    if has_business_topic:
        return not (REPORT_SIGNAL.search(normalized) or re.search(r"\bу\s+нас\b|\bв\s+нашей\s+компании\b", normalized)
                    or re.fullmatch(r"продажи[?.!]*", normalized))
    return True


def financial_example(question):
    """Use checked examples for definitions. Never substitute examples for user figures."""
    text = question.lower().replace("ё", "е")
    if re.search(r"\d|наши|наших|у нас|по моим|сравни за", text):
        return None
    if "безубыточност" in text and DEFINITION.search(text):
        fixed, price, variable = 300_000, 1000, 500
        contribution = price - variable
        count = (fixed + contribution - 1) // contribution
        return (
            "**Точка безубыточности** — объём продаж, при котором выручка покрывает все расходы.\n\n"
            "Количество товаров = постоянные расходы за период ÷ (цена единицы − переменные затраты на единицу). "
            "Округляем вверх. Если разница в скобках нулевая или отрицательная, рост продаж не покроет постоянные расходы.\n\n"
            f"Например, магазин платит {money(fixed)} в месяц за аренду и другие постоянные расходы. "
            f"При цене {price} ₽ и переменных затратах {variable} ₽ с каждой продажи остаётся {contribution} ₽. "
            f"Нужно продать **{count} штук** в месяц. При этом выручка составит {money(price * count)}."
        )
    if ("выручк" in text and "прибыл" in text and re.search(r"разниц|отлич", text)
            and not re.search(r"операционн|чист|валов|марж", text)):
        units, price, costs = 500, 20_000, 8_000_000
        sales = units * price
        return (
            "**Выручка** — сумма продаж до вычета расходов. **Прибыль** — то, что остаётся после вычета расходов. "
            "Для валовой прибыли вычитают только себестоимость, для чистой учитывают также остальные расходы, налоги и другие доходы.\n\n"
            f"Пример. Магазин продал {units} телефонов по {money(price)}. Выручка составила "
            f"{units} × {money(price)} = **{money(sales)}**. Если все расходы составили {money(costs)} "
            f"и других доходов не было, прибыль равна **{money(sales - costs)}**."
        )
    return None


def money(value):
    return f"{value:,} ₽".replace(",", " ")


def chat_answer(question, turns, client):
    if example := financial_example(question):
        return dict(type="chat", question=question, parser="local", text=example)
    if not client:
        return dict(type="chat", question=question, parser="local",
                    text="Для обычного чата нужен подключённый GigaChat. Отчёты из базы пока доступны.")
    try:
        text = client.chat(question, turns)
    except GigaChatBudgetError as error:
        return dict(type="chat", question=question, parser="local", text=str(error))
    except GigaChatError as error:
        return dict(type="chat", question=question, parser="local",
                    text=f"{error} Попробуй отправить вопрос ещё раз.")
    return dict(type="chat", question=question, parser="gigachat", text=text)
