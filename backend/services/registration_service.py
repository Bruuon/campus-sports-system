from __future__ import annotations

import sqlite3

from backend.database import Database
from backend.domain.enums import EntryMode, GenderRule, RegistrationStatus, TournamentStatus
from backend.domain.registration_time import registration_closed
from backend.domain.rules import AthleteProfile, DomainError, get_entry_rule
from backend.services.tournament_service import log_audit


class RegistrationService:
    def __init__(self, db: Database) -> None:
        self.db = db

    def register_singles(self, tournament_id: int, athlete_user_id: int, team_name: str | None = None) -> dict:
        with self.db.transaction(write=True) as conn:
            t = self._require_open_tournament(conn, tournament_id, expected_mode=EntryMode.SINGLES)
            athlete = self._load_athlete(conn, athlete_user_id)

            self._ensure_capacity(conn, tournament_id, t["max_teams"])
            self._ensure_no_duplicate_athlete(conn, tournament_id, [athlete])

            rule = get_entry_rule(EntryMode.SINGLES)
            allowed_colleges = [c for c in t["allowed_colleges"].split(",") if c.strip()]
            rule.validate_members([athlete], GenderRule(t["gender_rule"]), allowed_colleges)

            final_name = (team_name or "").strip() or f"{athlete.display_name}（{athlete.college}）"
            self._ensure_unique_team_name(conn, tournament_id, final_name)

            cur = conn.execute(
                """
                INSERT INTO teams (tournament_id, name, entry_mode, status, created_by)
                VALUES (?, ?, ?, ?, ?)
                """,
                (tournament_id, final_name, EntryMode.SINGLES.value, RegistrationStatus.CONFIRMED.value, athlete.id),
            )
            team_id = cur.lastrowid
            conn.execute(
                """
                INSERT INTO team_members (team_id, tournament_id, user_id, member_role, confirmed)
                VALUES (?, ?, ?, 'captain', 1)
                """,
                (team_id, tournament_id, athlete.id),
            )
            log_audit(
                conn,
                tournament_id=tournament_id,
                match_id=None,
                actor_user_id=athlete.id,
                action_type="singles_registered",
                summary=f"单打报名成功：{athlete.display_name}（{final_name}）",
                detail={"team_id": team_id, "athlete_id": athlete.id},
            )
            return self._get_team(conn, team_id)

    def create_doubles_team(
        self,
        tournament_id: int,
        captain_user_id: int,
        partner_user_id: int,
        team_name: str,
        auto_confirm: bool = False,
    ) -> dict:
        clean_name = team_name.strip()
        if not clean_name:
            raise DomainError("双打队伍名称不能为空。")

        with self.db.transaction(write=True) as conn:
            t = self._require_open_tournament(conn, tournament_id, expected_mode=EntryMode.DOUBLES)
            captain = self._load_athlete(conn, captain_user_id)
            partner = self._load_athlete(conn, partner_user_id)

            self._ensure_capacity(conn, tournament_id, t["max_teams"])
            self._ensure_no_duplicate_athlete(conn, tournament_id, [captain, partner])

            rule = get_entry_rule(EntryMode.DOUBLES)
            allowed_colleges = [c for c in t["allowed_colleges"].split(",") if c.strip()]
            rule.validate_members([captain, partner], GenderRule(t["gender_rule"]), allowed_colleges)
            self._ensure_unique_team_name(conn, tournament_id, clean_name)

            status = RegistrationStatus.CONFIRMED.value if auto_confirm else RegistrationStatus.PENDING_PARTNER.value
            cur = conn.execute(
                """
                INSERT INTO teams (tournament_id, name, entry_mode, status, created_by)
                VALUES (?, ?, ?, ?, ?)
                """,
                (tournament_id, clean_name, EntryMode.DOUBLES.value, status, captain.id),
            )
            team_id = cur.lastrowid
            conn.execute(
                """
                INSERT INTO team_members (team_id, tournament_id, user_id, member_role, confirmed)
                VALUES (?, ?, ?, 'captain', 1)
                """,
                (team_id, tournament_id, captain.id),
            )
            conn.execute(
                """
                INSERT INTO team_members (team_id, tournament_id, user_id, member_role, confirmed)
                VALUES (?, ?, ?, 'partner', ?)
                """,
                (team_id, tournament_id, partner.id, 1 if auto_confirm else 0),
            )
            log_audit(
                conn,
                tournament_id=tournament_id,
                match_id=None,
                actor_user_id=captain.id,
                action_type="doubles_team_created",
                summary=(
                    f"创建双打队伍「{clean_name}」（{captain.display_name} / {partner.display_name}），"
                    + ("已直接确认" if auto_confirm else "等待搭档确认")
                ),
                detail={"team_id": team_id, "captain_id": captain.id, "partner_id": partner.id},
            )
            return self._get_team(conn, team_id)

    def respond_partner_invite(self, team_id: int, actor_user_id: int, accept: bool) -> dict:
        with self.db.transaction(write=True) as conn:
            team = conn.execute("SELECT * FROM teams WHERE id = ?", (team_id,)).fetchone()
            if not team:
                raise DomainError("队伍不存在。", status_code=404, code="NOT_FOUND")
            if team["status"] != RegistrationStatus.PENDING_PARTNER.value:
                raise DomainError("该队伍当前不处于「等待搭档确认」状态。")

            member = conn.execute(
                "SELECT * FROM team_members WHERE team_id = ? AND user_id = ? AND member_role = 'partner'",
                (team_id, actor_user_id),
            ).fetchone()
            if not member:
                raise DomainError("只有被邀请的搭档本人可以确认或拒绝该组队邀请。", status_code=403, code="FORBIDDEN")

            if accept:
                t = self._require_open_tournament(conn, team["tournament_id"], expected_mode=EntryMode.DOUBLES)
                self._ensure_capacity(conn, team["tournament_id"], t["max_teams"], exclude_team_id=team_id)
                conn.execute(
                    "UPDATE team_members SET confirmed = 1 WHERE team_id = ? AND user_id = ?",
                    (team_id, actor_user_id),
                )
                conn.execute(
                    "UPDATE teams SET status = ? WHERE id = ?",
                    (RegistrationStatus.CONFIRMED.value, team_id),
                )
                summary = f"搭档已确认加入双打队伍「{team['name']}」，报名生效"
                action = "doubles_invite_accepted"
            else:
                conn.execute(
                    "UPDATE teams SET status = ? WHERE id = ?",
                    (RegistrationStatus.WITHDRAWN.value, team_id),
                )
                summary = f"搭档已拒绝加入双打队伍「{team['name']}」，组队申请撤回"
                action = "doubles_invite_declined"

            log_audit(
                conn,
                tournament_id=team["tournament_id"],
                match_id=None,
                actor_user_id=actor_user_id,
                action_type=action,
                summary=summary,
                detail={"team_id": team_id, "team_name": team["name"], "accept": accept},
            )
            return self._get_team(conn, team_id)

    def withdraw_team(self, team_id: int, actor_user: dict) -> dict:
        with self.db.transaction(write=True) as conn:
            team = conn.execute("SELECT * FROM teams WHERE id = ?", (team_id,)).fetchone()
            if not team:
                raise DomainError("队伍不存在。", status_code=404, code="NOT_FOUND")
            t = conn.execute("SELECT * FROM tournaments WHERE id = ?", (team["tournament_id"],)).fetchone()
            if t["status"] not in (TournamentStatus.REGISTRATION.value, TournamentStatus.READY_FOR_DRAW.value):
                raise DomainError("赛事已抽签开赛，赛中退赛请在具体场次中执行「弃权」操作。")

            is_member = conn.execute(
                "SELECT 1 FROM team_members WHERE team_id = ? AND user_id = ?",
                (team_id, actor_user["id"]),
            ).fetchone()
            if actor_user["role"] != "organizer" and not is_member:
                raise DomainError("只有本队成员或组织者可以撤回报名。", status_code=403, code="FORBIDDEN")
            if team["status"] == RegistrationStatus.WITHDRAWN.value:
                raise DomainError("该报名已撤回。", status_code=409, code="ALREADY_WITHDRAWN")

            conn.execute(
                "UPDATE teams SET status = ? WHERE id = ?",
                (RegistrationStatus.WITHDRAWN.value, team_id),
            )
            log_audit(
                conn,
                tournament_id=team["tournament_id"],
                match_id=None,
                actor_user_id=actor_user["id"],
                action_type="team_withdrawn",
                summary=f"队伍「{team['name']}」已撤回报名",
                detail={"team_id": team_id, "team_name": team["name"]},
            )
            return self._get_team(conn, team_id)

    @staticmethod
    def _require_open_tournament(
        conn: sqlite3.Connection, tournament_id: int, expected_mode: EntryMode
    ) -> sqlite3.Row:
        t = conn.execute("SELECT * FROM tournaments WHERE id = ?", (tournament_id,)).fetchone()
        if not t:
            raise DomainError("赛事不存在。", status_code=404, code="NOT_FOUND")
        if t["status"] != TournamentStatus.REGISTRATION.value:
            raise DomainError("该赛事当前已停止报名。", code="REGISTRATION_CLOSED")
        if registration_closed(t["registration_deadline"]):
            raise DomainError("该赛事报名已截止。", code="REGISTRATION_CLOSED")
        if t["entry_mode"] != expected_mode.value:
            raise DomainError(
                f"该项目为{'单打' if t['entry_mode'] == 'singles' else '双打'}项目，报名方式不匹配。",
                code="ENTRY_MODE_MISMATCH",
            )
        return t

    @staticmethod
    def _load_athlete(conn: sqlite3.Connection, user_id: int) -> AthleteProfile:
        row = conn.execute(
            "SELECT id, display_name, role, student_id, college, gender FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        if not row:
            raise DomainError("指定的选手账号不存在。", status_code=404, code="USER_NOT_FOUND")
        if row["role"] != "athlete":
            raise DomainError(f"用户 {row['display_name']} 不是参赛选手角色，不能报名参赛。", code="ROLE_NOT_ATHLETE")
        return AthleteProfile(
            id=row["id"],
            display_name=row["display_name"],
            student_id=row["student_id"],
            college=row["college"],
            gender=row["gender"],
        )

    @staticmethod
    def _ensure_capacity(
        conn: sqlite3.Connection, tournament_id: int, max_teams: int, exclude_team_id: int | None = None
    ) -> None:
        if exclude_team_id:
            cnt = conn.execute(
                "SELECT COUNT(*) AS cnt FROM teams WHERE tournament_id = ? AND status = 'confirmed' AND id != ?",
                (tournament_id, exclude_team_id),
            ).fetchone()["cnt"]
        else:
            cnt = conn.execute(
                "SELECT COUNT(*) AS cnt FROM teams WHERE tournament_id = ? AND status = 'confirmed'",
                (tournament_id,),
            ).fetchone()["cnt"]
        if cnt >= max_teams:
            raise DomainError(f"本赛事已报满（上限 {max_teams} 支队伍/名额）。", code="TOURNAMENT_FULL")

    @staticmethod
    def _ensure_no_duplicate_athlete(
        conn: sqlite3.Connection, tournament_id: int, athletes: list[AthleteProfile]
    ) -> None:
        for athlete in athletes:
            dup = conn.execute(
                """
                SELECT t.id, t.name, t.status
                FROM team_members tm
                JOIN teams t ON t.id = tm.team_id
                WHERE tm.tournament_id = ? AND tm.user_id = ?
                  AND t.status IN ('confirmed', 'pending_partner')
                """,
                (tournament_id, athlete.id),
            ).fetchone()
            if dup:
                raise DomainError(
                    f"重复报名提醒：选手 {athlete.display_name} 在本赛事中已属于队伍「{dup['name']}」（状态：{'已确认' if dup['status'] == 'confirmed' else '待搭档确认'}），不能重复报名。",
                    status_code=409,
                    code="DUPLICATE_REGISTRATION",
                )

    @staticmethod
    def _ensure_unique_team_name(conn: sqlite3.Connection, tournament_id: int, name: str) -> None:
        existing = conn.execute(
            "SELECT id, status FROM teams WHERE tournament_id = ? AND name = ?",
            (tournament_id, name),
        ).fetchone()
        if not existing:
            return
        if existing["status"] != RegistrationStatus.WITHDRAWN.value:
            raise DomainError(f"本赛事已存在名为「{name}」的队伍，请换一个队名。", status_code=409, code="DUPLICATE_TEAM_NAME")

        # 留存撤回记录及成员关系，原队名可用于新的报名。
        archived_name = f"{name}（已撤回 #{existing['id']}）"
        while conn.execute(
            "SELECT 1 FROM teams WHERE tournament_id = ? AND name = ?", (tournament_id, archived_name)
        ).fetchone():
            archived_name += "*"
        conn.execute("UPDATE teams SET name = ? WHERE id = ?", (archived_name, existing["id"]))

    @staticmethod
    def _get_team(conn: sqlite3.Connection, team_id: int) -> dict:
        t = conn.execute("SELECT * FROM teams WHERE id = ?", (team_id,)).fetchone()
        members = conn.execute(
            """
            SELECT tm.user_id, tm.member_role, tm.confirmed,
                   u.display_name, u.student_id, u.college, u.gender, u.username
            FROM team_members tm
            JOIN users u ON u.id = tm.user_id
            WHERE tm.team_id = ?
            ORDER BY CASE tm.member_role WHEN 'captain' THEN 1 ELSE 2 END
            """,
            (team_id,),
        ).fetchall()
        return {
            "id": t["id"],
            "tournament_id": t["tournament_id"],
            "name": t["name"],
            "entry_mode": t["entry_mode"],
            "status": t["status"],
            "created_by": t["created_by"],
            "members": [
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
                for m in members
            ],
        }
