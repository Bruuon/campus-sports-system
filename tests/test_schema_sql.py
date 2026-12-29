from pathlib import Path
import sqlite3

import pytest

from backend.database import Database, SCHEMA_SQL
from backend.seed import seed_demo_data


def test_schema_sql_matches_application():
    sql = (Path(__file__).resolve().parents[1] / "sql" / "schema.sql").read_text(encoding="utf-8")
    assert sql == SCHEMA_SQL.lstrip()
    with sqlite3.connect(":memory:") as conn:
        conn.executescript(sql)
        count = conn.execute("SELECT count(*) FROM sqlite_master WHERE type = 'table'").fetchone()[0]
        assert count > 0


def test_legacy_duplicates_identify_match_and_preserve_records(tmp_path):
    db = Database(tmp_path / "existing.db")
    seed_demo_data(db)
    with db.transaction(write=True) as conn:
        mid = conn.execute("SELECT id FROM matches WHERE match_code = 'QF3'").fetchone()[0]
        copy_score = """
            INSERT INTO score_submissions
                (match_id, submitted_by_user_id, submitted_side, score_a, score_b, claimed_winner_team_id)
            SELECT match_id, submitted_by_user_id, submitted_side, score_a, score_b, claimed_winner_team_id
            FROM score_submissions WHERE match_id = ?
        """
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(copy_score, (mid,))
        conn.execute("DROP INDEX uq_active_submission_per_side")
        conn.execute(copy_score, (mid,))

    with pytest.raises(RuntimeError, match=f"场次 ID {mid} 重复有效比分"):
        db.init_schema()
    with db.transaction() as conn:
        assert conn.execute("SELECT COUNT(*) FROM score_submissions WHERE match_id = ?", (mid,)).fetchone()[0] == 2
