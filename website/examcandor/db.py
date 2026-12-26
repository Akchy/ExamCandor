"""The database: connections, and bringing the tables up to date."""

from pathlib import Path

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

SQL = Path(__file__).parent / "sql"


def connect(url: str) -> ConnectionPool:
    pool = ConnectionPool(url, min_size=1, max_size=10, kwargs={"row_factory": dict_row}, open=True)
    with pool.connection() as c:
        c.execute("SELECT pg_advisory_xact_lock(1)")  # two programs starting together take turns
        c.execute("CREATE TABLE IF NOT EXISTS applied (file text PRIMARY KEY)")
        done = {r["file"] for r in c.execute("SELECT file FROM applied")}
        for f in sorted(SQL.glob("*.sql")):
            if f.name not in done:
                c.execute(f.read_text())
                c.execute("INSERT INTO applied VALUES (%s)", [f.name])
    return pool


def log(c, user_id: str | None, action: str, exam_id: str | None = None, subject: str | None = None, at=None, **detail) -> None:
    """Every action needs its words in logbook.py. detail: numbers, and names of exams and folders, but never of people or students:
    an entry cannot be deleted. at: if it happened earlier"""
    c.execute("INSERT INTO log (user_id, action, exam_id, subject, at, detail) VALUES (%s, %s, %s, %s, coalesce(%s, now()), %s)",
              [user_id, action, exam_id, subject, at, Jsonb(detail)])
