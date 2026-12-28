from pathlib import Path
import sqlite3

from backend.database import SCHEMA_SQL


def test_schema_sql_matches_application():
    sql = (Path(__file__).resolve().parents[1] / "sql" / "schema.sql").read_text(encoding="utf-8")
    assert sql == SCHEMA_SQL.lstrip()
    with sqlite3.connect(":memory:") as conn:
        conn.executescript(sql)
        count = conn.execute("SELECT count(*) FROM sqlite_master WHERE type = 'table'").fetchone()[0]
        assert count > 0
