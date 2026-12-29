from __future__ import annotations

import json
import sqlite3

from backend.database import Database
from backend.domain.enums import (
    EntryMode,
    FormatType,
    GenderRule,
    MatchStatus,
    RegistrationStatus,
    ResultType,
    ScoringFormat,
    TournamentStatus,
)
from backend.domain.registration_time import default_deadline, normalize_deadline, registration_closed
from backend.domain.rules import DomainError
from backend.domain.strategies import FORMAT_REGISTRY, get_format_strategy


def log_audit(
    conn: sqlite3.Connection,
    *,
    tournament_id: int | None,
    match_id: int | None,
    actor_user_id: int | None,
    action_type: str,
    summary: str,
    detail: dict | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO audit_logs (tournament_id, match_id, actor_user_id, action_type, summary, detail_json)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            tournament_id,
            match_id,
            actor_user_id,
            action_type,
            summary,
            json.dumps(detail or {}, ensure_ascii=False),
        ),
    )


class TournamentService:
    def __init__(self, db: Database) -> None:
        self.db = db

    def list_format_catalog(self) -> list[dict]:
        return [
            {
                "format_type": s.format_type.value,
                "display_name": s.display_name,
                "description": s.description,
                "is_implemented": s.is_implemented,
            }
            for s in FORMAT_REGISTRY.values()
        ]

    def create_tournament(
        self,
        organizer_id: int,
        *,
        name: str,
        sport: str = "羽毛球",
        entry_mode: str = "doubles",
        format_type: str = "single_elimination",
        scoring_format: str = "single_game_21",
        max_teams: int = 8,
        gender_rule: str = "any",
        allowed_colleges: list[str] | None = None,
        registration_deadline: str | None = None,
        description: str = "",
    ) -> dict:
        if not name.strip():
            raise DomainError("赛事名称不能为空。")
        mode = EntryMode(entry_mode)
        fmt = FormatType(format_type)
        strategy = get_format_strategy(fmt)
        if not strategy.is_implemented:
            raise DomainError(
                f"「{strategy.display_name}」已预留赛制扩展接口，当前版本仅支持创建单败淘汰赛。",
                status_code=501,
                code="FORMAT_NOT_IMPLEMENTED",
            )
        ScoringFormat(scoring_format)
        g_rule = GenderRule(gender_rule)
        if mode == EntryMode.SINGLES and g_rule == GenderRule.MIXED:
            raise DomainError("单打项目不能选择混合双打性别规则。")
        if max_teams not in (4, 8, 16):
            raise DomainError("签位上限目前支持 4、8 或 16。")

        deadline = default_deadline() if registration_deadline is None else normalize_deadline(registration_deadline)
        colleges_csv = ",".join(c.strip() for c in (allowed_colleges or []) if c.strip())
        with self.db.transaction(write=True) as conn:
            cur = conn.execute(
                """
                INSERT INTO tournaments (
                    name, sport, entry_mode, format_type, scoring_format, max_teams,
                    gender_rule, allowed_colleges, registration_deadline, status,
                    description, organizer_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    name.strip(),
                    sport.strip() or "羽毛球",
                    mode.value,
                    fmt.value,
                    scoring_format,
                    max_teams,
                    g_rule.value,
                    colleges_csv,
                    deadline,
                    TournamentStatus.REGISTRATION.value,
                    description.strip(),
                    organizer_id,
                ),
            )
            tid = cur.lastrowid
            log_audit(
                conn,
                tournament_id=tid,
                match_id=None,
                actor_user_id=organizer_id,
                action_type="tournament_created",
                summary=f"创建赛事「{name.strip()}」（{mode.value} / {max_teams}签位）",
                detail={"entry_mode": mode.value, "max_teams": max_teams, "gender_rule": g_rule.value},
            )
        return self.get_tournament_detail(tid)

    def list_tournaments(self) -> list[dict]:
        with self.db.transaction() as conn:
            rows = conn.execute(
                """
                SELECT t.*, u.display_name AS organizer_name, ct.name AS champion_team_name
                FROM tournaments t
                JOIN users u ON u.id = t.organizer_id
                LEFT JOIN teams ct ON ct.id = t.champion_team_id
                ORDER BY
                    CASE t.status WHEN 'in_progress' THEN 1 WHEN 'registration' THEN 2 WHEN 'ready_for_draw' THEN 3 ELSE 4 END,
                    t.id DESC
                """
            ).fetchall()
            result = []
            for row in rows:
                tid = row["id"]
                counts = conn.execute(
                    """
                    SELECT
                        SUM(CASE WHEN status = 'confirmed' THEN 1 ELSE 0 END) AS confirmed_teams,
                        SUM(CASE WHEN status = 'pending_partner' THEN 1 ELSE 0 END) AS pending_teams
                    FROM teams WHERE tournament_id = ?
                    """,
                    (tid,),
                ).fetchone()
                mcounts = conn.execute(
                    """
                    SELECT
                        COUNT(*) AS total_matches,
                        SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed_matches,
                        SUM(CASE WHEN status = 'disputed' THEN 1 ELSE 0 END) AS disputed_matches,
                        SUM(CASE WHEN status = 'pending_confirmation' THEN 1 ELSE 0 END) AS pending_confirm_matches,
                        SUM(CASE WHEN status = 'appealed' THEN 1 ELSE 0 END) AS appealed_matches,
                        SUM(CASE WHEN status = 'in_progress' THEN 1 ELSE 0 END) AS live_matches
                    FROM matches WHERE tournament_id = ?
                    """,
                    (tid,),
                ).fetchone()
                result.append(self._format_tournament_summary(row, counts, mcounts))
            return result

    def get_tournament_detail(self, tournament_id: int) -> dict:
        with self.db.transaction() as conn:
            t_row = conn.execute(
                """
                SELECT t.*, u.display_name AS organizer_name, ct.name AS champion_team_name
                FROM tournaments t
                JOIN users u ON u.id = t.organizer_id
                LEFT JOIN teams ct ON ct.id = t.champion_team_id
                WHERE t.id = ?
                """,
                (tournament_id,),
            ).fetchone()
            if not t_row:
                raise DomainError("赛事不存在。", status_code=404, code="NOT_FOUND")

            teams = self._load_teams(conn, tournament_id)
            teams_by_id = {t["id"]: t for t in teams}
            matches = self._load_matches(conn, tournament_id, teams_by_id)
            appeals = self._load_appeals(conn, tournament_id)
            audits = self._load_audits(conn, tournament_id)

            confirmed_teams = sum(1 for t in teams if t["status"] == "confirmed")
            pending_teams = sum(1 for t in teams if t["status"] == "pending_partner")

            champion_path_match_ids: list[int] = []
            champ_id = t_row["champion_team_id"]
            if champ_id:
                champion_path_match_ids = [
                    m["id"]
                    for m in matches
                    if m["winner_team_id"] == champ_id
                    or m["side_a_team_id"] == champ_id
                    or m["side_b_team_id"] == champ_id
                ]

            return {
                "id": t_row["id"],
                "name": t_row["name"],
                "sport": t_row["sport"],
                "entry_mode": t_row["entry_mode"],
                "format_type": t_row["format_type"],
                "scoring_format": t_row["scoring_format"],
                "max_teams": t_row["max_teams"],
                "gender_rule": t_row["gender_rule"],
                "allowed_colleges": [c for c in t_row["allowed_colleges"].split(",") if c.strip()],
                "registration_deadline": t_row["registration_deadline"],
                "registration_closed": t_row["status"] != "registration" or registration_closed(t_row["registration_deadline"]),
                "status": t_row["status"],
                "description": t_row["description"],
                "organizer_id": t_row["organizer_id"],
                "organizer_name": t_row["organizer_name"],
                "champion_team_id": champ_id,
                "champion_team_name": t_row["champion_team_name"],
                "champion_path_match_ids": champion_path_match_ids,
                "confirmed_teams_count": confirmed_teams,
                "pending_teams_count": pending_teams,
                "teams": teams,
                "matches": matches,
                "appeals": appeals,
                "audit_logs": audits,
            }

    def run_draw(self, tournament_id: int, actor_user_id: int, random_seed: int | None = None) -> dict:
        with self.db.transaction(write=True) as conn:
            t_row = conn.execute("SELECT * FROM tournaments WHERE id = ?", (tournament_id,)).fetchone()
            if not t_row:
                raise DomainError("赛事不存在。", status_code=404, code="NOT_FOUND")
            if t_row["status"] in (TournamentStatus.IN_PROGRESS.value, TournamentStatus.COMPLETED.value):
                raise DomainError("该赛事已完成抽签并开赛，不能重复抽签。", code="ALREADY_DRAWN")

            existing_matches = conn.execute(
                "SELECT COUNT(*) AS cnt FROM matches WHERE tournament_id = ?", (tournament_id,)
            ).fetchone()["cnt"]
            if existing_matches > 0:
                raise DomainError("对阵表已生成，不能重复抽签。", code="ALREADY_DRAWN")

            confirmed_rows = conn.execute(
                "SELECT id, name FROM teams WHERE tournament_id = ? AND status = ? ORDER BY id",
                (tournament_id, RegistrationStatus.CONFIRMED.value),
            ).fetchall()
            team_ids = [r["id"] for r in confirmed_rows]

            strategy = get_format_strategy(t_row["format_type"])
            plans = strategy.generate_matches(team_ids, t_row["max_teams"], random_seed=random_seed)
            expired_invites = conn.execute(
                "UPDATE teams SET status = 'withdrawn' WHERE tournament_id = ? AND status = 'pending_partner'",
                (tournament_id,),
            ).rowcount

            # Insert all matches first (reverse round order so next_match_id is already created!)
            plans_by_round_desc = sorted(plans, key=lambda p: (-p.round_number, p.match_order))
            created_ids: dict[tuple[int, int], int] = {}

            for plan in plans_by_round_desc:
                next_mid = (
                    created_ids[(plan.next_round_number, plan.next_match_order)]
                    if plan.next_round_number is not None and plan.next_match_order is not None
                    else None
                )
                has_a = plan.side_a_team_id is not None
                has_b = plan.side_b_team_id is not None

                if plan.round_number == 1 and has_a and has_b:
                    initial_status = MatchStatus.SCHEDULED.value
                elif plan.round_number == 1 and (has_a ^ has_b):
                    # First-round bye: auto-completed and winner advances
                    initial_status = MatchStatus.COMPLETED.value
                else:
                    initial_status = MatchStatus.PENDING_PLAYERS.value

                bye_winner = None
                res_type = None
                res_note = ""
                if plan.round_number == 1 and (has_a ^ has_b):
                    bye_winner = plan.side_a_team_id if has_a else plan.side_b_team_id
                    res_type = ResultType.BYE.value
                    res_note = "首轮轮空自动晋级"

                cur = conn.execute(
                    """
                    INSERT INTO matches (
                        tournament_id, round_number, round_name, match_order, match_code,
                        side_a_team_id, side_b_team_id, next_match_id, next_slot,
                        status, winner_team_id, result_type, result_note
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        tournament_id,
                        plan.round_number,
                        plan.round_name,
                        plan.match_order,
                        plan.match_code,
                        plan.side_a_team_id,
                        plan.side_b_team_id,
                        next_mid,
                        plan.next_slot,
                        initial_status,
                        bye_winner,
                        res_type,
                        res_note,
                    ),
                )
                created_ids[(plan.round_number, plan.match_order)] = cur.lastrowid

            # Advance any Round-1 bye winners into Round 2 slots
            bye_matches = conn.execute(
                """
                SELECT id, winner_team_id, next_match_id, next_slot
                FROM matches
                WHERE tournament_id = ? AND result_type = 'bye' AND next_match_id IS NOT NULL
                """,
                (tournament_id,),
            ).fetchall()
            for bm in bye_matches:
                slot_col = "side_a_team_id" if bm["next_slot"] == "side_a" else "side_b_team_id"
                conn.execute(
                    f"UPDATE matches SET {slot_col} = ?, updated_at = datetime('now') WHERE id = ?",
                    (bm["winner_team_id"], bm["next_match_id"]),
                )
                nm = conn.execute(
                    "SELECT side_a_team_id, side_b_team_id, status FROM matches WHERE id = ?",
                    (bm["next_match_id"],),
                ).fetchone()
                if nm["side_a_team_id"] and nm["side_b_team_id"] and nm["status"] == MatchStatus.PENDING_PLAYERS.value:
                    conn.execute(
                        "UPDATE matches SET status = ?, updated_at = datetime('now') WHERE id = ?",
                        (MatchStatus.SCHEDULED.value, bm["next_match_id"]),
                    )

            conn.execute(
                "UPDATE tournaments SET status = ? WHERE id = ?",
                (TournamentStatus.IN_PROGRESS.value, tournament_id),
            )
            log_audit(
                conn,
                tournament_id=tournament_id,
                match_id=None,
                actor_user_id=actor_user_id,
                action_type="draw_generated",
                summary=(
                    f"完成抽签并生成 {len(plans)} 场对阵（{len(team_ids)} 支已确认队伍）"
                    + (f"，关闭 {expired_invites} 条未确认邀请" if expired_invites else "")
                ),
                detail={
                    "team_count": len(team_ids), "match_count": len(plans),
                    "random_seed": random_seed, "expired_invites": expired_invites,
                },
            )

        return self.get_tournament_detail(tournament_id)

    def get_dashboard_overview(self) -> dict:
        tournaments = self.list_tournaments()
        with self.db.transaction() as conn:
            attention_matches = conn.execute(
                """
                SELECT m.id, m.tournament_id, t.name AS tournament_name, m.match_code, m.round_name,
                       m.status, m.scheduled_start, c.name AS court_name,
                       ta.name AS side_a_name, tb.name AS side_b_name,
                       u.display_name AS referee_name
                FROM matches m
                JOIN tournaments t ON t.id = m.tournament_id
                LEFT JOIN courts c ON c.id = m.court_id
                LEFT JOIN teams ta ON ta.id = m.side_a_team_id
                LEFT JOIN teams tb ON tb.id = m.side_b_team_id
                LEFT JOIN users u ON u.id = m.referee_id
                WHERE m.status IN ('disputed', 'appealed', 'pending_confirmation', 'in_progress')
                ORDER BY
                    CASE m.status
                        WHEN 'disputed' THEN 1
                        WHEN 'appealed' THEN 2
                        WHEN 'pending_confirmation' THEN 3
                        ELSE 4
                    END,
                    m.id ASC
                LIMIT 12
                """
            ).fetchall()

            open_appeals_cnt = conn.execute(
                "SELECT COUNT(*) AS cnt FROM appeals WHERE status = 'open'"
            ).fetchone()["cnt"]

            totals = conn.execute(
                """
                SELECT
                    COUNT(*) AS total_matches,
                    SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed_matches,
                    SUM(CASE WHEN status = 'disputed' THEN 1 ELSE 0 END) AS disputed_matches,
                    SUM(CASE WHEN status = 'pending_confirmation' THEN 1 ELSE 0 END) AS pending_confirm_matches,
                    SUM(CASE WHEN status = 'in_progress' THEN 1 ELSE 0 END) AS live_matches
                FROM matches
                """
            ).fetchone()

        return {
            "stats": {
                "total_tournaments": len(tournaments),
                "active_tournaments": sum(1 for t in tournaments if t["status"] == "in_progress"),
                "registration_tournaments": sum(1 for t in tournaments if not t["registration_closed"]),
                "total_matches": totals["total_matches"] or 0,
                "completed_matches": totals["completed_matches"] or 0,
                "disputed_matches": totals["disputed_matches"] or 0,
                "pending_confirm_matches": totals["pending_confirm_matches"] or 0,
                "live_matches": totals["live_matches"] or 0,
                "open_appeals": open_appeals_cnt or 0,
            },
            "tournaments": tournaments,
            "attention_queue": [dict(r) for r in attention_matches],
            "formats": self.list_format_catalog(),
        }

    @staticmethod
    def _format_tournament_summary(row: sqlite3.Row, counts: sqlite3.Row, mcounts: sqlite3.Row) -> dict:
        return {
            "id": row["id"],
            "name": row["name"],
            "sport": row["sport"],
            "entry_mode": row["entry_mode"],
            "format_type": row["format_type"],
            "scoring_format": row["scoring_format"],
            "max_teams": row["max_teams"],
            "gender_rule": row["gender_rule"],
            "allowed_colleges": [c for c in row["allowed_colleges"].split(",") if c.strip()],
            "registration_deadline": row["registration_deadline"],
            "registration_closed": row["status"] != "registration" or registration_closed(row["registration_deadline"]),
            "status": row["status"],
            "description": row["description"],
            "organizer_id": row["organizer_id"],
            "organizer_name": row["organizer_name"],
            "champion_team_id": row["champion_team_id"],
            "champion_team_name": row["champion_team_name"],
            "confirmed_teams_count": counts["confirmed_teams"] or 0,
            "pending_teams_count": counts["pending_teams"] or 0,
            "total_matches": mcounts["total_matches"] or 0,
            "completed_matches": mcounts["completed_matches"] or 0,
            "disputed_matches": mcounts["disputed_matches"] or 0,
            "pending_confirm_matches": mcounts["pending_confirm_matches"] or 0,
            "appealed_matches": mcounts["appealed_matches"] or 0,
            "live_matches": mcounts["live_matches"] or 0,
        }

    @staticmethod
    def _load_teams(conn: sqlite3.Connection, tournament_id: int) -> list[dict]:
        team_rows = conn.execute(
            "SELECT * FROM teams WHERE tournament_id = ? ORDER BY id", (tournament_id,)
        ).fetchall()
        member_rows = conn.execute(
            """
            SELECT tm.team_id, tm.user_id, tm.member_role, tm.confirmed,
                   u.display_name, u.student_id, u.college, u.gender, u.username
            FROM team_members tm
            JOIN users u ON u.id = tm.user_id
            WHERE tm.tournament_id = ?
            ORDER BY CASE tm.member_role WHEN 'captain' THEN 1 ELSE 2 END, tm.id
            """,
            (tournament_id,),
        ).fetchall()
        members_by_team: dict[int, list[dict]] = {}
        for m in member_rows:
            members_by_team.setdefault(m["team_id"], []).append(
                {
                    "user_id": m["user_id"],
                    "username": m["username"],
                    "display_name": m["display_name"],
                    "student_id": m["student_id"],
                    "college": m["college"],
                    "gender": m["gender"],
                    "member_role": m["member_role"],
                    "confirmed": bool(m["confirmed"]),
                }
            )
        return [
            {
                "id": t["id"],
                "tournament_id": t["tournament_id"],
                "name": t["name"],
                "entry_mode": t["entry_mode"],
                "status": t["status"],
                "seed_number": t["seed_number"],
                "created_by": t["created_by"],
                "members": members_by_team.get(t["id"], []),
            }
            for t in team_rows
        ]

    @staticmethod
    def _load_matches(conn: sqlite3.Connection, tournament_id: int, teams_by_id: dict[int, dict]) -> list[dict]:
        match_rows = conn.execute(
            """
            SELECT m.*, c.name AS court_name, c.venue AS court_venue,
                   u.display_name AS referee_name
            FROM matches m
            LEFT JOIN courts c ON c.id = m.court_id
            LEFT JOIN users u ON u.id = m.referee_id
            WHERE m.tournament_id = ?
            ORDER BY m.round_number ASC, m.match_order ASC
            """,
            (tournament_id,),
        ).fetchall()

        sub_rows = conn.execute(
            """
            SELECT s.*, u.display_name AS submitted_by_name, t.name AS claimed_winner_name
            FROM score_submissions s
            JOIN users u ON u.id = s.submitted_by_user_id
            JOIN teams t ON t.id = s.claimed_winner_team_id
            WHERE s.match_id IN (SELECT id FROM matches WHERE tournament_id = ?)
              AND s.is_active = 1
            ORDER BY s.created_at ASC, s.id ASC
            """,
            (tournament_id,),
        ).fetchall()
        subs_by_match: dict[int, list[dict]] = {}
        for s in sub_rows:
            subs_by_match.setdefault(s["match_id"], []).append(dict(s))

        appeal_rows = conn.execute(
            """
            SELECT a.*, u.display_name AS filed_by_name, ru.display_name AS resolved_by_name,
                   ft.name AS filed_by_team_name, wt.name AS requested_winner_name
            FROM appeals a
            JOIN users u ON u.id = a.filed_by_user_id
            LEFT JOIN users ru ON ru.id = a.resolved_by_user_id
            LEFT JOIN teams ft ON ft.id = a.filed_by_team_id
            LEFT JOIN teams wt ON wt.id = a.requested_winner_team_id
            WHERE a.tournament_id = ?
            ORDER BY a.created_at DESC, a.id DESC
            """,
            (tournament_id,),
        ).fetchall()
        appeals_by_match: dict[int, list[dict]] = {}
        for a in appeal_rows:
            d = dict(a)
            d["next_round_started"] = bool(d["next_round_started"])
            appeals_by_match.setdefault(a["match_id"], []).append(d)

        results = []
        for m in match_rows:
            side_a = teams_by_id.get(m["side_a_team_id"]) if m["side_a_team_id"] else None
            side_b = teams_by_id.get(m["side_b_team_id"]) if m["side_b_team_id"] else None
            winner = teams_by_id.get(m["winner_team_id"]) if m["winner_team_id"] else None
            results.append(
                {
                    "id": m["id"],
                    "tournament_id": m["tournament_id"],
                    "round_number": m["round_number"],
                    "round_name": m["round_name"],
                    "match_order": m["match_order"],
                    "match_code": m["match_code"],
                    "side_a_team_id": m["side_a_team_id"],
                    "side_b_team_id": m["side_b_team_id"],
                    "side_a_team": side_a,
                    "side_b_team": side_b,
                    "next_match_id": m["next_match_id"],
                    "next_slot": m["next_slot"],
                    "court_id": m["court_id"],
                    "court_name": m["court_name"],
                    "court_venue": m["court_venue"],
                    "referee_id": m["referee_id"],
                    "referee_name": m["referee_name"],
                    "scheduled_start": m["scheduled_start"],
                    "duration_minutes": m["duration_minutes"],
                    "status": m["status"],
                    "official_score_a": m["official_score_a"],
                    "official_score_b": m["official_score_b"],
                    "official_game_scores": m["official_game_scores"],
                    "winner_team_id": m["winner_team_id"],
                    "winner_team_name": winner["name"] if winner else None,
                    "result_type": m["result_type"],
                    "result_note": m["result_note"],
                    "submissions": subs_by_match.get(m["id"], []),
                    "appeals": appeals_by_match.get(m["id"], []),
                }
            )
        return results

    @staticmethod
    def _load_appeals(conn: sqlite3.Connection, tournament_id: int) -> list[dict]:
        rows = conn.execute(
            """
            SELECT a.*, m.match_code, m.round_name, m.status AS match_status,
                   u.display_name AS filed_by_name, ru.display_name AS resolved_by_name,
                   ft.name AS filed_by_team_name, wt.name AS requested_winner_name
            FROM appeals a
            JOIN matches m ON m.id = a.match_id
            JOIN users u ON u.id = a.filed_by_user_id
            LEFT JOIN users ru ON ru.id = a.resolved_by_user_id
            LEFT JOIN teams ft ON ft.id = a.filed_by_team_id
            LEFT JOIN teams wt ON wt.id = a.requested_winner_team_id
            WHERE a.tournament_id = ?
            ORDER BY a.created_at DESC, a.id DESC
            """,
            (tournament_id,),
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["next_round_started"] = bool(d["next_round_started"])
            out.append(d)
        return out

    @staticmethod
    def _load_audits(conn: sqlite3.Connection, tournament_id: int, limit: int = 50) -> list[dict]:
        rows = conn.execute(
            """
            SELECT l.*, u.display_name AS actor_name, u.role AS actor_role, m.match_code
            FROM audit_logs l
            LEFT JOIN users u ON u.id = l.actor_user_id
            LEFT JOIN matches m ON m.id = l.match_id
            WHERE l.tournament_id = ?
            ORDER BY l.id DESC
            LIMIT ?
            """,
            (tournament_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]
