import json
import os
import secrets
import shutil
import subprocess
from pathlib import Path

import psycopg
from psycopg import sql

from database import DB_PORT, DEMO_END, DEMO_START_YEAR, LOCAL, demo_credentials, demo_rows

DATA = LOCAL / "postgres"


def postgres_bin():
    if configured := os.environ.get("BI_POSTGRES_BIN"):
        return Path(configured)
    if pg_ctl := shutil.which("pg_ctl"):
        return Path(pg_ctl).parent
    installed = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "PostgreSQL"
    versions = sorted((path for path in installed.glob("*/bin") if (path / "pg_ctl.exe").exists()),
                      key=lambda path: tuple(int(part) for part in path.parent.name.split(".")), reverse=True)
    if versions:
        return versions[0]
    raise SystemExit("Set BI_POSTGRES_BIN to the PostgreSQL bin directory.")


def run_pg(tool, *args, check=True, quiet=False):
    kwargs = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL} if quiet else {}
    return subprocess.run([str(postgres_bin() / tool), *map(str, args)], check=check, **kwargs)


def start_database():
    if os.environ.get("BI_BOOTSTRAP_DATABASE_URL"):
        from psycopg.conninfo import conninfo_to_dict
        settings = conninfo_to_dict(os.environ["BI_BOOTSTRAP_DATABASE_URL"])
        settings.pop("dbname", None)
        passwords = {"app": os.environ["BI_APP_PASSWORD"]}
    else:
        LOCAL.mkdir(exist_ok=True)
        credentials = LOCAL / "postgres.json"
        if not credentials.exists():
            credentials.write_text(json.dumps({role: secrets.token_urlsafe(32) for role in ("admin", "app")}),
                                   encoding="utf-8")
        passwords = demo_credentials()
        if not (DATA / "PG_VERSION").exists():
            password_file = LOCAL / "initdb-password"
            password_file.write_text(passwords["admin"] + "\n", encoding="ascii")
            try:
                run_pg("initdb", "-D", DATA, "--username=bi_admin", "--auth=scram-sha-256",
                       "--encoding=UTF8", "--locale=C", f"--pwfile={password_file}")
            finally:
                password_file.unlink(missing_ok=True)
        if run_pg("pg_ctl", "-D", DATA, "status", check=False, quiet=True).returncode:
            run_pg("pg_ctl", "-D", DATA, "-l", LOCAL / "postgres.log", "-w", "start",
                   "-o", f"-h 127.0.0.1 -p {DB_PORT}")

        settings = dict(host="127.0.0.1", port=DB_PORT, user="bi_admin", password=passwords["admin"], connect_timeout=5)
    with psycopg.connect(dbname="postgres", autocommit=True, **settings) as connection:
        if not connection.execute("SELECT 1 FROM pg_database WHERE datname = 'bi_demo'").fetchone():
            connection.execute("CREATE DATABASE bi_demo")
    with psycopg.connect(dbname="bi_demo", **settings) as connection:
        connection.execute("SELECT pg_advisory_xact_lock(17408)")
        if not connection.execute("SELECT 1 FROM pg_roles WHERE rolname = 'bi_app'").fetchone():
            connection.execute(sql.SQL("CREATE ROLE bi_app LOGIN PASSWORD {}").format(sql.Literal(passwords["app"])))
        connection.execute("CREATE SCHEMA IF NOT EXISTS analytics")
        connection.execute("CREATE SCHEMA IF NOT EXISTS workspace")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS analytics.sales (
                order_id INTEGER PRIMARY KEY,
                sale_date DATE NOT NULL,
                region TEXT NOT NULL,
                category TEXT NOT NULL,
                manager TEXT NOT NULL,
                qty INTEGER NOT NULL,
                amount INTEGER NOT NULL
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS workspace.reports (
                id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                question TEXT NOT NULL,
                answer JSONB NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
        """)
        connection.execute("""
            ALTER TABLE analytics.sales
            ADD COLUMN IF NOT EXISTS cost INTEGER GENERATED ALWAYS AS (
                round(amount * (
                    CASE category
                        WHEN 'Электроника' THEN .72
                        WHEN 'Одежда' THEN .53
                        WHEN 'Дом и сад' THEN .61
                        WHEN 'Продукты' THEN .79
                        ELSE .65
                    END + (order_id % 13 - 6)::numeric / 100
                ))
            ) STORED
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS workspace.gigachat_budget (
                day DATE PRIMARY KEY,
                used_tokens BIGINT NOT NULL DEFAULT 0 CHECK (used_tokens >= 0),
                reserved_tokens BIGINT NOT NULL DEFAULT 0 CHECK (reserved_tokens >= 0)
            )
        """)
        connection.execute("CREATE TEMP TABLE demo_sales (LIKE analytics.sales) ON COMMIT DROP")
        columns = "order_id, sale_date, region, category, manager, qty, amount"
        with connection.cursor().copy(f"COPY demo_sales ({columns}) FROM STDIN") as copy:
            for year in range(DEMO_START_YEAR, DEMO_END.year + 1):
                for row in demo_rows(year):
                    copy.write_row(row)
        inserted = connection.execute(f"""
            INSERT INTO analytics.sales ({columns})
            SELECT {columns} FROM demo_sales
            ON CONFLICT (order_id) DO NOTHING
        """).rowcount
        connection.execute("GRANT USAGE ON SCHEMA analytics, workspace TO bi_app")
        connection.execute("GRANT SELECT ON analytics.sales TO bi_app")
        connection.execute(Path(__file__).with_name("demo_feed.sql").read_text(encoding="utf-8"))
        connection.execute("GRANT SELECT ON analytics.sales_feed TO bi_app")
        connection.execute("GRANT SELECT, INSERT ON workspace.reports TO bi_app")
        connection.execute("GRANT SELECT, INSERT, UPDATE ON workspace.gigachat_budget TO bi_app")
        connection.execute("GRANT USAGE ON SEQUENCE workspace.reports_id_seq TO bi_app")
    print(f"PostgreSQL ready on {settings.get('host', 'localhost')}:{settings.get('port', DB_PORT)}. Added sales: {inserted}")


if __name__ == "__main__":
    start_database()
