from __future__ import annotations

import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Iterator

DEFAULT_DB_PATH = Path(__file__).resolve().parents[1] / "data" / "campus_sports.db"


SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('organizer', 'referee', 'athlete', 'spectator')),
    student_id TEXT UNIQUE,
    college TEXT NOT NULL DEFAULT '',
    gender TEXT CHECK(gender IN ('M', 'F') OR gender IS NULL),
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS courts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    venue TEXT NOT NULL,
    surface_note TEXT NOT NULL DEFAULT '标准塑胶羽球场地',
    is_active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS tournaments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    sport TEXT NOT NULL DEFAULT '羽毛球',
    entry_mode TEXT NOT NULL CHECK(entry_mode IN ('singles', 'doubles')),
    format_type TEXT NOT NULL CHECK(format_type IN ('single_elimination', 'round_robin', 'double_elimination')),
    scoring_format TEXT NOT NULL DEFAULT 'single_game_21' CHECK(scoring_format IN ('single_game_21', 'best_of_3_21')),
    max_teams INTEGER NOT NULL CHECK(max_teams IN (4, 8, 16)),
    gender_rule TEXT NOT NULL DEFAULT 'any' CHECK(gender_rule IN ('any', 'men', 'women', 'mixed')),
    allowed_colleges TEXT NOT NULL DEFAULT '',
    registration_deadline TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'registration' CHECK(status IN ('registration', 'ready_for_draw', 'in_progress', 'completed')),
    description TEXT NOT NULL DEFAULT '',
    organizer_id INTEGER NOT NULL REFERENCES users(id),
    champion_team_id INTEGER REFERENCES teams(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS teams (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tournament_id INTEGER NOT NULL REFERENCES tournaments(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    entry_mode TEXT NOT NULL CHECK(entry_mode IN ('singles', 'doubles')),
    status TEXT NOT NULL CHECK(status IN ('pending_partner', 'confirmed', 'withdrawn', 'rejected')),
    seed_number INTEGER,
    created_by INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(tournament_id, name)
);

CREATE TABLE IF NOT EXISTS team_members (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    team_id INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    tournament_id INTEGER NOT NULL REFERENCES tournaments(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id),
    member_role TEXT NOT NULL CHECK(member_role IN ('captain', 'partner')),
    confirmed INTEGER NOT NULL DEFAULT 0,
    joined_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(team_id, user_id)
);

CREATE TABLE IF NOT EXISTS matches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tournament_id INTEGER NOT NULL REFERENCES tournaments(id) ON DELETE CASCADE,
    round_number INTEGER NOT NULL,
    round_name TEXT NOT NULL,
    match_order INTEGER NOT NULL,
    match_code TEXT NOT NULL,
    side_a_team_id INTEGER REFERENCES teams(id),
    side_b_team_id INTEGER REFERENCES teams(id),
    next_match_id INTEGER REFERENCES matches(id),
    next_slot TEXT CHECK(next_slot IN ('side_a', 'side_b') OR next_slot IS NULL),
    court_id INTEGER REFERENCES courts(id),
    referee_id INTEGER REFERENCES users(id),
    scheduled_start TEXT,
    duration_minutes INTEGER NOT NULL DEFAULT 40,
    status TEXT NOT NULL CHECK(status IN (
        'pending_players', 'scheduled', 'in_progress',
        'pending_confirmation', 'disputed', 'completed', 'appealed'
    )),
    official_score_a INTEGER,
    official_score_b INTEGER,
    official_game_scores TEXT NOT NULL DEFAULT '',
    winner_team_id INTEGER REFERENCES teams(id),
    result_type TEXT CHECK(result_type IN ('normal', 'forfeit', 'adjudicated', 'bye') OR result_type IS NULL),
    result_note TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(tournament_id, match_code)
);

CREATE TABLE IF NOT EXISTS score_submissions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    match_id INTEGER NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
    submitted_by_user_id INTEGER NOT NULL REFERENCES users(id),
    submitted_side TEXT NOT NULL CHECK(submitted_side IN ('side_a', 'side_b')),
    score_a INTEGER NOT NULL,
    score_b INTEGER NOT NULL,
    game_scores TEXT NOT NULL DEFAULT '',
    claimed_winner_team_id INTEGER NOT NULL REFERENCES teams(id),
    note TEXT NOT NULL DEFAULT '',
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS appeals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    match_id INTEGER NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
    tournament_id INTEGER NOT NULL REFERENCES tournaments(id) ON DELETE CASCADE,
    filed_by_user_id INTEGER NOT NULL REFERENCES users(id),
    filed_by_team_id INTEGER REFERENCES teams(id),
    reason TEXT NOT NULL,
    requested_score_a INTEGER,
    requested_score_b INTEGER,
    requested_winner_team_id INTEGER REFERENCES teams(id),
    next_round_started INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open', 'upheld', 'rejected', 'organizer_ruling')),
    resolution_note TEXT NOT NULL DEFAULT '',
    resolved_by_user_id INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    resolved_at TEXT
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tournament_id INTEGER REFERENCES tournaments(id) ON DELETE CASCADE,
    match_id INTEGER REFERENCES matches(id) ON DELETE CASCADE,
    actor_user_id INTEGER REFERENCES users(id),
    action_type TEXT NOT NULL,
    summary TEXT NOT NULL,
    detail_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_teams_tournament ON teams(tournament_id);
CREATE INDEX IF NOT EXISTS idx_team_members_lookup ON team_members(tournament_id, user_id);
CREATE INDEX IF NOT EXISTS idx_matches_tournament ON matches(tournament_id, round_number, match_order);
CREATE INDEX IF NOT EXISTS idx_matches_schedule ON matches(scheduled_start);
CREATE UNIQUE INDEX IF NOT EXISTS uq_active_submission_per_side
    ON score_submissions(match_id, submitted_side) WHERE is_active = 1;
CREATE UNIQUE INDEX IF NOT EXISTS uq_open_appeal_per_match
    ON appeals(match_id) WHERE status = 'open';
CREATE INDEX IF NOT EXISTS idx_submissions_match ON score_submissions(match_id, is_active);
CREATE INDEX IF NOT EXISTS idx_appeals_match ON appeals(match_id, status);
CREATE INDEX IF NOT EXISTS idx_audit_match ON audit_logs(match_id, created_at);
"""


class Database:
    def __init__(self, db_path: Path | str = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    @contextmanager
    def transaction(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            # Acquire the SQLite write lock before reading the state used to authorize a change.
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_schema(self) -> None:
        with closing(self.connect()) as conn, conn:
            # executescript commits a pending transaction before running the script.
            try:
                conn.executescript("BEGIN IMMEDIATE;\n" + SCHEMA_SQL)
            except sqlite3.IntegrityError as exc:
                duplicates = conn.execute(
                    """
                    SELECT match_id, '重复有效比分' FROM score_submissions
                    WHERE is_active = 1 GROUP BY match_id, submitted_side HAVING COUNT(*) > 1
                    UNION
                    SELECT match_id, '重复待审申诉' FROM appeals
                    WHERE status = 'open' GROUP BY match_id HAVING COUNT(*) > 1
                    """
                ).fetchall()
                if not duplicates:
                    raise
                issues = "、".join(f"场次 ID {mid} {reason}" for mid, reason in duplicates)
                raise RuntimeError(f"请先备份并复核数据库 {self.db_path} 中的记录。{issues}。") from exc
