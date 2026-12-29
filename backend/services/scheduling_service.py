from __future__ import annotations

import sqlite3

from backend.database import Database
from backend.domain.conflicts import ConflictDetector, ScheduledMatchSnapshot, parse_iso_datetime
from backend.domain.rules import DomainError
from backend.services.tournament_service import log_audit


class SchedulingService:
    def __init__(self, db: Database) -> None:
        self.db = db

    def list_resources(self) -> dict:
        with self.db.transaction() as conn:
            courts = conn.execute("SELECT * FROM courts WHERE is_active = 1 ORDER BY id").fetchall()
            referees = conn.execute(
                "SELECT id, username, display_name, college FROM users WHERE role = 'referee' ORDER BY id"
            ).fetchall()
            return {
                "courts": [dict(c) for c in courts],
                "referees": [dict(r) for r in referees],
            }

    def check_conflicts(
        self,
        match_id: int,
        *,
        court_id: int | None,
        referee_id: int | None,
        scheduled_start: str,
        duration_minutes: int = 40,
    ) -> list[dict]:
        with self.db.transaction() as conn:
            target = self._load_target(conn, match_id)
            return self._find_conflicts(conn, target, court_id, referee_id, scheduled_start, duration_minutes)

    @staticmethod
    def _load_target(conn: sqlite3.Connection, match_id: int) -> sqlite3.Row:
        target = conn.execute("SELECT * FROM matches WHERE id = ?", (match_id,)).fetchone()
        if not target:
            raise DomainError("比赛场次不存在。", status_code=404, code="NOT_FOUND")
        return target

    @staticmethod
    def _next_matches(conn: sqlite3.Connection) -> dict[int, int]:
        # Include unscheduled rounds so an early final still conflicts with its quarterfinals.
        return dict(conn.execute(
            "SELECT id, next_match_id FROM matches WHERE next_match_id IS NOT NULL AND result_type IS NOT 'bye'"
        ))

    @classmethod
    def _find_conflicts(
        cls, conn: sqlite3.Connection, target: sqlite3.Row, court_id: int | None,
        referee_id: int | None, scheduled_start: str, duration_minutes: int,
    ) -> list[dict]:
        try:
            start = parse_iso_datetime(scheduled_start)
            if start.tzinfo or start.second or start.microsecond:
                raise ValueError
        except ValueError as exc:
            raise DomainError("开赛时间格式无效，请使用 YYYY-MM-DD HH:MM 格式。") from exc
        if duration_minutes < 15 or duration_minutes > 180:
            raise DomainError("单场预计时长应在 15 至 180 分钟之间。")

        conflicts = ConflictDetector.detect(
            target_match_id=target["id"],
            court_id=court_id,
            referee_id=referee_id,
            scheduled_start=scheduled_start,
            duration_minutes=duration_minutes,
            target_athlete_ids=cls._get_match_athlete_ids(conn, target["side_a_team_id"], target["side_b_team_id"]),
            existing_matches=cls._load_scheduled_snapshots(conn),
            next_matches=cls._next_matches(conn),
        )
        return [c.to_dict() for c in conflicts]

    @classmethod
    def ensure_available(
        cls, conn: sqlite3.Connection, target: sqlite3.Row, court_id: int | None,
        referee_id: int | None, scheduled_start: str, duration_minutes: int,
    ) -> None:
        conflicts = cls._find_conflicts(conn, target, court_id, referee_id, scheduled_start, duration_minutes)
        if conflicts:
            raise DomainError(
                f"排班存在冲突，请调整后再操作。{conflicts[0]['message']}",
                status_code=409,
                code="SCHEDULE_CONFLICT",
                details={"conflicts": conflicts},
            )

    def assign_schedule(
        self,
        match_id: int,
        actor_user_id: int,
        *,
        court_id: int | None,
        referee_id: int | None,
        scheduled_start: str,
        duration_minutes: int = 40,
    ) -> dict:
        with self.db.transaction(write=True) as conn:
            m = self._load_target(conn, match_id)
            self.ensure_available(conn, m, court_id, referee_id, scheduled_start, duration_minutes)
            if court_id is not None:
                c = conn.execute("SELECT id, name FROM courts WHERE id = ?", (court_id,)).fetchone()
                if not c:
                    raise DomainError("指定场地不存在。", status_code=404)
                court_label = c["name"]
            else:
                court_label = "未指定场地"

            if referee_id is not None:
                r = conn.execute("SELECT id, display_name, role FROM users WHERE id = ?", (referee_id,)).fetchone()
                if not r or r["role"] != "referee":
                    raise DomainError("指定用户不是裁判角色。", status_code=400)
                ref_label = r["display_name"]
            else:
                ref_label = "未指派裁判"

            normalized_start = parse_iso_datetime(scheduled_start).strftime("%Y-%m-%d %H:%M")
            conn.execute(
                """
                UPDATE matches
                SET court_id = ?, referee_id = ?, scheduled_start = ?, duration_minutes = ?, updated_at = datetime('now')
                WHERE id = ?
                """,
                (court_id, referee_id, normalized_start, duration_minutes, match_id),
            )
            log_audit(
                conn,
                tournament_id=m["tournament_id"],
                match_id=match_id,
                actor_user_id=actor_user_id,
                action_type="schedule_assigned",
                summary=f"排班更新（{m['match_code']}）：{normalized_start} · {court_label} · 裁判 {ref_label}",
                detail={
                    "court_id": court_id,
                    "referee_id": referee_id,
                    "scheduled_start": normalized_start,
                    "duration_minutes": duration_minutes,
                },
            )
            return {
                "match_id": match_id,
                "court_id": court_id,
                "court_name": court_label,
                "referee_id": referee_id,
                "referee_name": ref_label,
                "scheduled_start": normalized_start,
                "duration_minutes": duration_minutes,
                "conflicts": [],
            }

    def list_schedule_board(self, tournament_id: int | None = None) -> dict:
        with self.db.transaction() as conn:
            params: tuple = ()
            where = ""
            if tournament_id is not None:
                where = "WHERE m.tournament_id = ?"
                params = (tournament_id,)

            rows = conn.execute(
                f"""
                SELECT m.id, m.tournament_id, t.name AS tournament_name, m.round_number, m.round_name,
                       m.match_code, m.status, m.court_id, c.name AS court_name,
                       m.referee_id, u.display_name AS referee_name,
                       m.scheduled_start, m.duration_minutes,
                       m.side_a_team_id, ta.name AS side_a_name,
                       m.side_b_team_id, tb.name AS side_b_name
                FROM matches m
                JOIN tournaments t ON t.id = m.tournament_id
                LEFT JOIN courts c ON c.id = m.court_id
                LEFT JOIN users u ON u.id = m.referee_id
                LEFT JOIN teams ta ON ta.id = m.side_a_team_id
                LEFT JOIN teams tb ON tb.id = m.side_b_team_id
                {where}
                ORDER BY CASE WHEN m.scheduled_start IS NULL THEN 1 ELSE 0 END, m.scheduled_start ASC, m.tournament_id, m.round_number, m.match_order
                """,
                params,
            ).fetchall()

            snapshots = self._load_scheduled_snapshots(conn)
            next_matches = self._next_matches(conn)
            snap_by_id = {s.match_id: s for s in snapshots}

            matches_out = []
            all_conflicts = []
            seen_pairs: set[tuple[int, int, str]] = set()
            for r in rows:
                d = dict(r)
                m_conflicts = []
                if r["id"] in snap_by_id:
                    s = snap_by_id[r["id"]]
                    found = ConflictDetector.detect(
                        target_match_id=s.match_id,
                        court_id=s.court_id,
                        referee_id=s.referee_id,
                        scheduled_start=s.scheduled_start,
                        duration_minutes=s.duration_minutes,
                        target_athlete_ids=set(s.athlete_ids),
                        existing_matches=snapshots,
                        next_matches=next_matches,
                    )
                    m_conflicts = [c.to_dict() for c in found]
                    for c in found:
                        key = (min(s.match_id, c.conflicting_match_id), max(s.match_id, c.conflicting_match_id), c.conflict_type)
                        if key not in seen_pairs:
                            seen_pairs.add(key)
                            all_conflicts.append(
                                {
                                    "match_id": s.match_id,
                                    "match_code": s.match_code,
                                    "tournament_name": s.tournament_name,
                                    **c.to_dict(),
                                }
                            )
                d["conflicts"] = m_conflicts
                matches_out.append(d)

            resources = self.list_resources()
            return {
                "matches": matches_out,
                "active_conflicts": all_conflicts,
                **resources,
            }

    @staticmethod
    def _get_match_athlete_ids(
        conn: sqlite3.Connection, side_a_team_id: int | None, side_b_team_id: int | None
    ) -> set[int]:
        team_ids = [tid for tid in (side_a_team_id, side_b_team_id) if tid is not None]
        if not team_ids:
            return set()
        placeholders = ",".join("?" for _ in team_ids)
        rows = conn.execute(
            f"SELECT DISTINCT user_id FROM team_members WHERE team_id IN ({placeholders})",
            tuple(team_ids),
        ).fetchall()
        return {r["user_id"] for r in rows}

    @staticmethod
    def _load_scheduled_snapshots(conn: sqlite3.Connection) -> list[ScheduledMatchSnapshot]:
        rows = conn.execute(
            """
            SELECT m.id, m.tournament_id, t.name AS tournament_name, m.match_code,
                   m.court_id, c.name AS court_name,
                   m.referee_id, u.display_name AS referee_name,
                   m.scheduled_start, m.duration_minutes,
                   m.side_a_team_id, m.side_b_team_id
            FROM matches m
            JOIN tournaments t ON t.id = m.tournament_id
            LEFT JOIN courts c ON c.id = m.court_id
            LEFT JOIN users u ON u.id = m.referee_id
            WHERE m.scheduled_start IS NOT NULL AND m.scheduled_start != ''
            """
        ).fetchall()

        # Preload all team members once
        tm_rows = conn.execute(
            """
            SELECT tm.team_id, tm.user_id, u.display_name
            FROM team_members tm
            JOIN users u ON u.id = tm.user_id
            """
        ).fetchall()
        members_by_team: dict[int, list[tuple[int, str]]] = {}
        for tm in tm_rows:
            members_by_team.setdefault(tm["team_id"], []).append((tm["user_id"], tm["display_name"]))

        snapshots: list[ScheduledMatchSnapshot] = []
        for r in rows:
            a_ids: list[int] = []
            a_names: dict[int, str] = {}
            for tid in (r["side_a_team_id"], r["side_b_team_id"]):
                if tid:
                    for uid, uname in members_by_team.get(tid, []):
                        a_ids.append(uid)
                        a_names[uid] = uname
            snapshots.append(
                ScheduledMatchSnapshot(
                    match_id=r["id"],
                    tournament_id=r["tournament_id"],
                    tournament_name=r["tournament_name"],
                    match_code=r["match_code"],
                    court_id=r["court_id"],
                    court_name=r["court_name"],
                    referee_id=r["referee_id"],
                    referee_name=r["referee_name"],
                    scheduled_start=r["scheduled_start"],
                    duration_minutes=r["duration_minutes"],
                    athlete_ids=tuple(sorted(set(a_ids))),
                    athlete_names=a_names,
                )
            )
        return snapshots
