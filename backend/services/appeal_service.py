from __future__ import annotations

import sqlite3

from backend.database import Database
from backend.domain.enums import AppealStatus, MatchStatus, ResultType, TournamentStatus
from backend.domain.rules import BadmintonScoreValidator, DomainError
from backend.domain.state_machine import MatchStateMachine
from backend.services.match_service import MatchService, advance_winner_to_next_match
from backend.services.tournament_service import log_audit


class AppealService:
    def __init__(self, db: Database) -> None:
        self.db = db
        self.match_service = MatchService(db)

    def list_disputes_and_appeals(self) -> dict:
        with self.db.transaction() as conn:
            disputes = conn.execute(
                """
                SELECT m.id, m.tournament_id, t.name AS tournament_name, t.scoring_format,
                       m.match_code, m.round_name, m.status, m.scheduled_start,
                       c.name AS court_name, u.display_name AS referee_name, m.referee_id,
                       m.side_a_team_id, ta.name AS side_a_name,
                       m.side_b_team_id, tb.name AS side_b_name
                FROM matches m
                JOIN tournaments t ON t.id = m.tournament_id
                LEFT JOIN courts c ON c.id = m.court_id
                LEFT JOIN users u ON u.id = m.referee_id
                LEFT JOIN teams ta ON ta.id = m.side_a_team_id
                LEFT JOIN teams tb ON tb.id = m.side_b_team_id
                WHERE m.status IN ('disputed', 'pending_confirmation')
                ORDER BY CASE m.status WHEN 'disputed' THEN 1 ELSE 2 END, m.id ASC
                """
            ).fetchall()

            dispute_items = []
            for d in disputes:
                item = dict(d)
                subs = conn.execute(
                    """
                    SELECT s.*, u.display_name AS submitted_by_name, tm.name AS claimed_winner_name
                    FROM score_submissions s
                    JOIN users u ON u.id = s.submitted_by_user_id
                    JOIN teams tm ON tm.id = s.claimed_winner_team_id
                    WHERE s.match_id = ? AND s.is_active = 1
                    ORDER BY s.id ASC
                    """,
                    (d["id"],),
                ).fetchall()
                item["submissions"] = [dict(s) for s in subs]
                dispute_items.append(item)

            appeals = conn.execute(
                """
                SELECT a.*, t.name AS tournament_name, t.scoring_format,
                       m.match_code, m.round_name, m.status AS match_status,
                       m.side_a_team_id, ta.name AS side_a_name,
                       m.side_b_team_id, tb.name AS side_b_name,
                       m.official_score_a, m.official_score_b, m.official_game_scores,
                       m.winner_team_id, tw.name AS winner_team_name,
                       nm.match_code AS next_match_code, nm.status AS next_match_status,
                       u.display_name AS filed_by_name,
                       ru.display_name AS resolved_by_name,
                       ft.name AS filed_by_team_name
                FROM appeals a
                JOIN tournaments t ON t.id = a.tournament_id
                JOIN matches m ON m.id = a.match_id
                LEFT JOIN matches nm ON nm.id = m.next_match_id
                LEFT JOIN teams ta ON ta.id = m.side_a_team_id
                LEFT JOIN teams tb ON tb.id = m.side_b_team_id
                LEFT JOIN teams tw ON tw.id = m.winner_team_id
                JOIN users u ON u.id = a.filed_by_user_id
                LEFT JOIN users ru ON ru.id = a.resolved_by_user_id
                LEFT JOIN teams ft ON ft.id = a.filed_by_team_id
                ORDER BY CASE a.status WHEN 'open' THEN 1 ELSE 2 END, a.id DESC
                """
            ).fetchall()
            appeal_items = []
            for a in appeals:
                item = dict(a)
                item["next_round_started"] = bool(item["next_round_started"])
                appeal_items.append(item)

            audits = conn.execute(
                """
                SELECT l.*, t.name AS tournament_name, m.match_code,
                       u.display_name AS actor_name, u.role AS actor_role
                FROM audit_logs l
                LEFT JOIN tournaments t ON t.id = l.tournament_id
                LEFT JOIN matches m ON m.id = l.match_id
                LEFT JOIN users u ON u.id = l.actor_user_id
                ORDER BY l.id DESC
                LIMIT 40
                """
            ).fetchall()

            return {
                "disputes": dispute_items,
                "appeals": appeal_items,
                "audit_logs": [dict(a) for a in audits],
            }

    def file_appeal(
        self,
        match_id: int,
        actor_user: dict,
        *,
        reason: str,
        requested_score_a: int | None = None,
        requested_score_b: int | None = None,
    ) -> dict:
        if actor_user["role"] != "athlete":
            raise DomainError("只有本场参赛选手可以发起成绩申诉。", status_code=403, code="FORBIDDEN")
        if not reason.strip():
            raise DomainError("请填写具体的申诉理由与争议点。")

        with self.db.transaction() as conn:
            m = conn.execute("SELECT * FROM matches WHERE id = ?", (match_id,)).fetchone()
            if not m:
                raise DomainError("比赛场次不存在。", status_code=404, code="NOT_FOUND")
            if m["status"] != MatchStatus.COMPLETED.value:
                raise DomainError("只有已结束的场次才可以提起申诉；未结束场次的比分分歧会直接进入争议流程。")

            side = MatchService._resolve_athlete_side(conn, m, actor_user["id"])
            if not side:
                raise DomainError("您不是本场比赛的参赛选手，无权提起申诉。", status_code=403, code="FORBIDDEN")
            filed_team_id = m["side_a_team_id"] if side == "side_a" else m["side_b_team_id"]

            open_appeal = conn.execute(
                "SELECT id FROM appeals WHERE match_id = ? AND status = 'open'",
                (match_id,),
            ).fetchone()
            if open_appeal:
                raise DomainError("该场次已有一条待复核的申诉，请勿重复提交。", status_code=409)

            next_started = False
            next_match_code = None
            if m["next_match_id"]:
                nm = conn.execute(
                    "SELECT match_code, status FROM matches WHERE id = ?",
                    (m["next_match_id"],),
                ).fetchone()
                if nm:
                    next_match_code = nm["match_code"]
                    next_started = MatchStateMachine.is_started_or_beyond(nm["status"])

            requested_winner_id = None
            if requested_score_a is not None and requested_score_b is not None and requested_score_a != requested_score_b:
                requested_winner_id = m["side_a_team_id"] if requested_score_a > requested_score_b else m["side_b_team_id"]

            MatchStateMachine.ensure_transition(m["status"], MatchStatus.APPEALED)
            conn.execute(
                "UPDATE matches SET status = ?, updated_at = datetime('now') WHERE id = ?",
                (MatchStatus.APPEALED.value, match_id),
            )
            cur = conn.execute(
                """
                INSERT INTO appeals (
                    match_id, tournament_id, filed_by_user_id, filed_by_team_id,
                    reason, requested_score_a, requested_score_b, requested_winner_team_id,
                    next_round_started, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    match_id,
                    m["tournament_id"],
                    actor_user["id"],
                    filed_team_id,
                    reason.strip(),
                    requested_score_a,
                    requested_score_b,
                    requested_winner_id,
                    1 if next_started else 0,
                    AppealStatus.OPEN.value,
                ),
            )
            appeal_id = cur.lastrowid
            escalation_note = (
                f"下一轮 {next_match_code} 已开赛，转交组织者专项裁决"
                if next_started
                else "下一轮尚未开赛，可由裁判或组织者复核改判"
            )
            log_audit(
                conn,
                tournament_id=m["tournament_id"],
                match_id=match_id,
                actor_user_id=actor_user["id"],
                action_type="appeal_filed",
                summary=f"发起成绩申诉（{m['match_code']}）：{reason.strip()}（{escalation_note}）",
                detail={"appeal_id": appeal_id, "next_round_started": next_started},
            )

        return {
            "appeal_id": appeal_id,
            "next_round_started": next_started,
            "match": self.match_service.get_match_detail(match_id),
        }

    def resolve_appeal(
        self,
        appeal_id: int,
        actor_user: dict,
        *,
        decision: str,  # 'reject' | 'uphold' | 'record_ruling' | 'void_and_reset_next'
        resolution_note: str,
        revised_score_a: int | None = None,
        revised_score_b: int | None = None,
        revised_game_scores: str = "",
    ) -> dict:
        if actor_user["role"] not in ("referee", "organizer"):
            raise DomainError("只有裁判或组织者可以复核申诉。", status_code=403, code="FORBIDDEN")
        if not resolution_note.strip():
            raise DomainError("请填写复核裁决说明。")

        with self.db.transaction() as conn:
            appeal = conn.execute("SELECT * FROM appeals WHERE id = ?", (appeal_id,)).fetchone()
            if not appeal:
                raise DomainError("申诉记录不存在。", status_code=404, code="NOT_FOUND")
            if appeal["status"] != AppealStatus.OPEN.value:
                raise DomainError("该申诉已完成处理，不能重复裁决。")

            m = conn.execute("SELECT * FROM matches WHERE id = ?", (appeal["match_id"],)).fetchone()
            t = conn.execute("SELECT * FROM tournaments WHERE id = ?", (appeal["tournament_id"],)).fetchone()

            # Re-verify live next-round status at resolution time (even safer than relying only on filing time!)
            live_next_started = bool(appeal["next_round_started"])
            if m["next_match_id"]:
                nm = conn.execute("SELECT status FROM matches WHERE id = ?", (m["next_match_id"],)).fetchone()
                if nm and MatchStateMachine.is_started_or_beyond(nm["status"]):
                    live_next_started = True
                    conn.execute("UPDATE appeals SET next_round_started = 1 WHERE id = ?", (appeal_id,))

            if live_next_started and actor_user["role"] != "organizer":
                raise DomainError(
                    "下一轮比赛已经开赛，不能由裁判直接改判名单；已升级为必须由「组织者」专项裁决并保留修改记录。",
                    status_code=403,
                    code="ORGANIZER_REQUIRED",
                )

            old_winner = m["winner_team_id"]
            old_score = f"{m['official_score_a']}:{m['official_score_b']}"

            if decision == "reject":
                MatchStateMachine.ensure_transition(m["status"], MatchStatus.COMPLETED)
                conn.execute(
                    "UPDATE matches SET status = ?, updated_at = datetime('now') WHERE id = ?",
                    (MatchStatus.COMPLETED.value, m["id"]),
                )
                conn.execute(
                    """
                    UPDATE appeals
                    SET status = ?, resolution_note = ?, resolved_by_user_id = ?, resolved_at = datetime('now')
                    WHERE id = ?
                    """,
                    (AppealStatus.REJECTED.value, resolution_note.strip(), actor_user["id"], appeal_id),
                )
                log_audit(
                    conn,
                    tournament_id=m["tournament_id"],
                    match_id=m["id"],
                    actor_user_id=actor_user["id"],
                    action_type="appeal_rejected",
                    summary=f"驳回申诉（{m['match_code']}），维持原判 {old_score}：{resolution_note.strip()}",
                    detail={"appeal_id": appeal_id},
                )

            elif decision == "uphold":
                if live_next_started:
                    raise DomainError(
                        "下一轮已经开赛，直接改判选项不可用；请组织者选择「组织者裁决（保留已开赛格局并记录更正）」或「组织者重置下一轮并改判」。",
                        status_code=409,
                        code="NEXT_ROUND_STARTED",
                    )
                parsed = BadmintonScoreValidator.validate_submission(
                    t["scoring_format"], revised_score_a, revised_score_b, revised_game_scores
                )
                new_winner = m["side_a_team_id"] if parsed.winner_side == "side_a" else m["side_b_team_id"]
                MatchStateMachine.ensure_transition(m["status"], MatchStatus.COMPLETED)
                conn.execute(
                    """
                    UPDATE matches
                    SET status = ?, official_score_a = ?, official_score_b = ?,
                        official_game_scores = ?, winner_team_id = ?,
                        result_type = ?, result_note = ?, updated_at = datetime('now')
                    WHERE id = ?
                    """,
                    (
                        MatchStatus.COMPLETED.value,
                        parsed.score_a,
                        parsed.score_b,
                        parsed.game_scores,
                        new_winner,
                        ResultType.ADJUDICATED.value,
                        f"申诉复核改判：{resolution_note.strip()}",
                        m["id"],
                    ),
                )
                # Update next round slot or champion cleanly because next round hasn't started
                advance_winner_to_next_match(conn, m, new_winner)
                conn.execute(
                    """
                    UPDATE appeals
                    SET status = ?, resolution_note = ?, resolved_by_user_id = ?, resolved_at = datetime('now')
                    WHERE id = ?
                    """,
                    (AppealStatus.UPHELD.value, resolution_note.strip(), actor_user["id"], appeal_id),
                )
                log_audit(
                    conn,
                    tournament_id=m["tournament_id"],
                    match_id=m["id"],
                    actor_user_id=actor_user["id"],
                    action_type="appeal_upheld",
                    summary=(
                        f"申诉成立并更正成绩（{m['match_code']}）：{old_score} → {parsed.score_a}:{parsed.score_b}，"
                        + ("下一轮晋级名单已同步更正" if new_winner != old_winner else "晋级方不变")
                    ),
                    detail={
                        "appeal_id": appeal_id,
                        "old_winner": old_winner,
                        "new_winner": new_winner,
                        "old_score": old_score,
                        "new_score": f"{parsed.score_a}:{parsed.score_b}",
                    },
                )

            elif decision == "record_ruling":
                if actor_user["role"] != "organizer":
                    raise DomainError("该裁决项仅限组织者操作。", status_code=403, code="FORBIDDEN")
                MatchStateMachine.ensure_transition(m["status"], MatchStatus.COMPLETED)
                appended_note = f"{m['result_note']}｜组织者专项裁决：{resolution_note.strip()}".strip("｜")
                conn.execute(
                    "UPDATE matches SET status = ?, result_note = ?, updated_at = datetime('now') WHERE id = ?",
                    (MatchStatus.COMPLETED.value, appended_note, m["id"]),
                )
                conn.execute(
                    """
                    UPDATE appeals
                    SET status = ?, resolution_note = ?, resolved_by_user_id = ?, resolved_at = datetime('now')
                    WHERE id = ?
                    """,
                    (AppealStatus.ORGANIZER_RULING.value, resolution_note.strip(), actor_user["id"], appeal_id),
                )
                log_audit(
                    conn,
                    tournament_id=m["tournament_id"],
                    match_id=m["id"],
                    actor_user_id=actor_user["id"],
                    action_type="appeal_organizer_ruling",
                    summary=f"组织者专项裁决（{m['match_code']}，下一轮已开赛）：维持已开赛对阵并记入档案 — {resolution_note.strip()}",
                    detail={"appeal_id": appeal_id, "next_round_started": True},
                )

            elif decision == "void_and_reset_next":
                if actor_user["role"] != "organizer":
                    raise DomainError("重置已开赛下一轮仅限组织者执行。", status_code=403, code="FORBIDDEN")
                parsed = BadmintonScoreValidator.validate_submission(
                    t["scoring_format"], revised_score_a, revised_score_b, revised_game_scores
                )
                new_winner = m["side_a_team_id"] if parsed.winner_side == "side_a" else m["side_b_team_id"]
                MatchStateMachine.ensure_transition(m["status"], MatchStatus.COMPLETED)
                conn.execute(
                    """
                    UPDATE matches
                    SET status = ?, official_score_a = ?, official_score_b = ?,
                        official_game_scores = ?, winner_team_id = ?,
                        result_type = ?, result_note = ?, updated_at = datetime('now')
                    WHERE id = ?
                    """,
                    (
                        MatchStatus.COMPLETED.value,
                        parsed.score_a,
                        parsed.score_b,
                        parsed.game_scores,
                        new_winner,
                        ResultType.ADJUDICATED.value,
                        f"组织者裁决改判并重置受影响后续场次：{resolution_note.strip()}",
                        m["id"],
                    ),
                )
                reset_codes = self._reset_downstream_chain(conn, m["next_match_id"], m["next_slot"], new_winner, m["tournament_id"])
                conn.execute(
                    """
                    UPDATE appeals
                    SET status = ?, resolution_note = ?, resolved_by_user_id = ?, resolved_at = datetime('now')
                    WHERE id = ?
                    """,
                    (AppealStatus.UPHELD.value, resolution_note.strip(), actor_user["id"], appeal_id),
                )
                log_audit(
                    conn,
                    tournament_id=m["tournament_id"],
                    match_id=m["id"],
                    actor_user_id=actor_user["id"],
                    action_type="appeal_organizer_reset",
                    summary=(
                        f"组织者裁决改判（{m['match_code']}）：{old_score} → {parsed.score_a}:{parsed.score_b}，"
                        f"并重置受影响后续场次（{', '.join(reset_codes) or '无'}）"
                    ),
                    detail={
                        "appeal_id": appeal_id,
                        "old_winner": old_winner,
                        "new_winner": new_winner,
                        "reset_matches": reset_codes,
                    },
                )
            else:
                raise DomainError("不支持的申诉处理选项。")

        return {
            "appeal_id": appeal_id,
            "match": self.match_service.get_match_detail(m["id"]),
        }

    @staticmethod
    def _reset_downstream_chain(
        conn: sqlite3.Connection,
        next_match_id: int | None,
        next_slot: str | None,
        replacement_team_id: int,
        tournament_id: int,
    ) -> list[str]:
        if not next_match_id:
            return []
        reset_codes: list[str] = []
        current_id: int | None = next_match_id
        current_slot: str | None = next_slot
        incoming_team: int | None = replacement_team_id

        while current_id is not None:
            nm = conn.execute("SELECT * FROM matches WHERE id = ?", (current_id,)).fetchone()
            if not nm:
                break
            reset_codes.append(nm["match_code"])
            conn.execute("UPDATE score_submissions SET is_active = 0 WHERE match_id = ?", (current_id,))

            slot_col = "side_a_team_id" if current_slot == "side_a" else "side_b_team_id"
            new_side_a = incoming_team if slot_col == "side_a_team_id" else nm["side_a_team_id"]
            new_side_b = incoming_team if slot_col == "side_b_team_id" else nm["side_b_team_id"]
            new_status = (
                MatchStatus.SCHEDULED.value if (new_side_a and new_side_b) else MatchStatus.PENDING_PLAYERS.value
            )
            conn.execute(
                """
                UPDATE matches
                SET side_a_team_id = ?, side_b_team_id = ?,
                    status = ?, official_score_a = NULL, official_score_b = NULL,
                    official_game_scores = '', winner_team_id = NULL,
                    result_type = NULL, result_note = '因上一轮组织者申诉改判而重置待重赛',
                    updated_at = datetime('now')
                WHERE id = ?
                """,
                (new_side_a, new_side_b, new_status, current_id),
            )
            current_slot = nm["next_slot"]
            current_id = nm["next_match_id"]
            incoming_team = None

        conn.execute(
            "UPDATE tournaments SET champion_team_id = NULL, status = ? WHERE id = ?",
            (TournamentStatus.IN_PROGRESS.value, tournament_id),
        )
        return reset_codes
