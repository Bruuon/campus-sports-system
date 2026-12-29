from __future__ import annotations

import hashlib
import secrets
import sqlite3

from backend.database import Database
from backend.domain.rules import DomainError


def hash_password(password: str) -> str:
    salt = "campus_sports_se2_salt"
    return hashlib.sha256(f"{salt}:{password}".encode("utf-8")).hexdigest()


class AuthService:
    def __init__(self, db: Database) -> None:
        self.db = db

    def login(self, username: str, password: str) -> dict:
        with self.db.transaction(write=True) as conn:
            row = conn.execute(
                "SELECT id, username, display_name, role, student_id, college, gender, password_hash "
                "FROM users WHERE username = ?",
                (username.strip(),),
            ).fetchone()
            if not row or row["password_hash"] != hash_password(password):
                raise DomainError("账号或密码不正确。", status_code=401, code="AUTH_FAILED")
            token = secrets.token_hex(24)
            conn.execute("INSERT INTO sessions (token, user_id) VALUES (?, ?)", (token, row["id"]))
            return {
                "token": token,
                "user": self._row_to_user(row),
            }

    def logout(self, token: str) -> None:
        with self.db.transaction(write=True) as conn:
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))

    def get_user_by_token(self, token: str | None) -> dict | None:
        if not token:
            return None
        with self.db.transaction() as conn:
            row = conn.execute(
                """
                SELECT u.id, u.username, u.display_name, u.role, u.student_id, u.college, u.gender
                FROM sessions s
                JOIN users u ON u.id = s.user_id
                WHERE s.token = ?
                """,
                (token,),
            ).fetchone()
            return self._row_to_user(row) if row else None

    def list_users(self, role: str | None = None) -> list[dict]:
        with self.db.transaction() as conn:
            if role:
                rows = conn.execute(
                    "SELECT id, username, display_name, role, student_id, college, gender "
                    "FROM users WHERE role = ? ORDER BY id",
                    (role,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, username, display_name, role, student_id, college, gender "
                    "FROM users ORDER BY CASE role WHEN 'organizer' THEN 1 WHEN 'referee' THEN 2 WHEN 'athlete' THEN 3 ELSE 4 END, id"
                ).fetchall()
            return [self._row_to_user(r) for r in rows]

    @staticmethod
    def _row_to_user(row: sqlite3.Row) -> dict:
        return {
            "id": row["id"],
            "username": row["username"],
            "display_name": row["display_name"],
            "role": row["role"],
            "student_id": row["student_id"],
            "college": row["college"],
            "gender": row["gender"],
        }
