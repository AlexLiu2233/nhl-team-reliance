"""
Postgres connection for the load and transform steps.

Connection settings come from the standard libpq environment variables
(PGHOST, PGPORT, PGUSER, PGPASSWORD, PGDATABASE). The defaults match
docker-compose.yml, except the password, which is never defaulted here.
"""

import os
from pathlib import Path

import psycopg

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"


def connect(schema: str | None = None) -> psycopg.Connection:
    conn = psycopg.connect(
        # 127.0.0.1, not "localhost": on Windows "localhost" can try IPv6 first
        # and stall before falling back.
        host=os.getenv("PGHOST", "127.0.0.1"),
        connect_timeout=int(os.getenv("PGCONNECT_TIMEOUT", "10")),
        port=os.getenv("PGPORT", "5432"),
        user=os.getenv("PGUSER", "nhluser"),
        dbname=os.getenv("PGDATABASE", "nhldb"),
        # PGPASSWORD is read by libpq itself.
    )
    schema = schema or os.getenv("NHL_SCHEMA")
    if schema:
        # Identifier is quoted by psycopg, so a schema name cannot inject SQL.
        from psycopg import sql

        conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
        conn.commit()
    return conn


def run_sql_file(conn: psycopg.Connection, path: Path) -> None:
    conn.execute(path.read_text(encoding="utf-8"))
