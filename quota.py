import logging
from dataclasses import dataclass
from datetime import date

from psycopg import Error

from database import connect

DAILY_TOKEN_LIMIT = 5_000_000
MOSCOW_DATE = "(clock_timestamp() AT TIME ZONE 'Europe/Moscow')::date"
log = logging.getLogger(__name__)


class TokenBudgetUnavailable(Exception):
    pass


class TokenLimitReached(Exception):
    pass


@dataclass(frozen=True)
class Reservation:
    day: date
    amount: int


class DailyTokenBudget:
    def reserve(self, amount):
        if not 0 < amount <= DAILY_TOKEN_LIMIT:
            raise TokenLimitReached
        try:
            with connect(read_only=False) as connection:
                row = connection.execute(f"""
                    INSERT INTO workspace.gigachat_budget AS budget (day, reserved_tokens)
                    VALUES ({MOSCOW_DATE}, %s)
                    ON CONFLICT (day) DO UPDATE
                    SET reserved_tokens = budget.reserved_tokens + EXCLUDED.reserved_tokens
                    WHERE budget.used_tokens + budget.reserved_tokens + EXCLUDED.reserved_tokens <= %s
                    RETURNING day
                """, (amount, DAILY_TOKEN_LIMIT)).fetchone()
        except (Error, OSError, ValueError):
            raise TokenBudgetUnavailable from None
        if row is None:
            raise TokenLimitReached
        return Reservation(row[0], amount)

    def settle(self, reservation, used):
        try:
            with connect(read_only=False) as connection:
                connection.execute("""
                    UPDATE workspace.gigachat_budget
                    SET reserved_tokens = reserved_tokens - %s, used_tokens = used_tokens + %s
                    WHERE day = %s AND reserved_tokens >= %s
                """, (reservation.amount, used, reservation.day, reservation.amount))
        except (Error, OSError, ValueError):
            # Keep the committed reservation if usage cannot be written back.
            log.warning("Could not reconcile a GigaChat token reservation.")

    def status(self):
        with connect() as connection:
            day, used, reserved = connection.execute(f"""
                SELECT today.day, coalesce(budget.used_tokens, 0), coalesce(budget.reserved_tokens, 0)
                FROM (SELECT {MOSCOW_DATE} AS day) AS today
                LEFT JOIN workspace.gigachat_budget AS budget ON budget.day = today.day
            """).fetchone()
        return dict(day=day, timezone="Europe/Moscow", limit=DAILY_TOKEN_LIMIT, used=used,
                    reserved=reserved, remaining=max(0, DAILY_TOKEN_LIMIT - used - reserved))


token_budget = DailyTokenBudget()
