"""
Postgres connection for the load and transform steps.

Connection settings come from the standard libpq environment variables
(PGHOST, PGPORT, PGUSER, PGPASSWORD, PGDATABASE). The defaults match
docker-compose.yml. The password comes from PGPASSWORD, or failing that from
POSTGRES_PASSWORD in the repo's .env file.
"""

import os
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent
SQL_DIR = ROOT / "sql"


def password_from_env_file(path: Path | None = None) -> str | None:
    """POSTGRES_PASSWORD from the repo's .env, the file Docker Compose reads."""
    path = path or ROOT / ".env"
    if not path.exists():
        return None
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.strip().partition("=")
        if sep and key == "POSTGRES_PASSWORD":
            return value.strip().strip("\"'") or None
    return None


def connect(schema: str | None = None) -> psycopg.Connection:
    conn = psycopg.connect(
        # 127.0.0.1, not "localhost": on Windows "localhost" can try IPv6 first
        # and stall before falling back.
        host=os.getenv("PGHOST", "127.0.0.1"),
        connect_timeout=int(os.getenv("PGCONNECT_TIMEOUT", "10")),
        port=os.getenv("PGPORT", "5432"),
        user=os.getenv("PGUSER", "nhluser"),
        dbname=os.getenv("PGDATABASE", "nhldb"),
        # PGPASSWORD wins when set (libpq reads it); otherwise use the .env file,
        # so the database and this code share one place for the password.
        password=None if os.getenv("PGPASSWORD") else password_from_env_file(),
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
