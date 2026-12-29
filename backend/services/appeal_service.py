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
                       m.match_code, m.round_name, m.status AS match_status, m.result_type,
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
                item["next_round_started"] = (
                    MatchStateMachine.is_started_or_beyond(a["next_match_status"])
                    if a["status"] == AppealStatus.OPEN.value else bool(a["next_round_started"])
                )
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

    @staticmethod
    def _load_match(conn: sqlite3.Connection, match_id: int) -> sqlite3.Row:
        match = conn.execute(
            """
            SELECT m.*, t.scoring_format, nm.match_code AS next_match_code, nm.status AS next_match_status
            FROM matches m
            JOIN tournaments t ON t.id = m.tournament_id
            LEFT JOIN matches nm ON nm.id = m.next_match_id
            WHERE m.id = ?
            """,
            (match_id,),
        ).fetchone()
        if not match:
            raise DomainError("比赛场次不存在。", status_code=404, code="NOT_FOUND")
        return match

    @staticmethod
    def _require_played_result(match: sqlite3.Row) -> None:
        if match["result_type"] == ResultType.BYE.value:
            raise DomainError("轮空场次自动晋级，无法提出比分申诉。", code="BYE_NOT_APPEALABLE")
        teams = (match["side_a_team_id"], match["side_b_team_id"])
        if None in teams or match["winner_team_id"] not in teams:
            raise DomainError("场次缺少有效赛果。", status_code=409, code="INVALID_RESULT")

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

        with self.db.transaction(write=True) as conn:
            m = self._load_match(conn, match_id)
            if m["status"] == MatchStatus.APPEALED.value:
                raise DomainError("该场次已有待复核的申诉。", status_code=409, code="DUPLICATE_APPEAL")
            if m["status"] != MatchStatus.COMPLETED.value:
                raise DomainError("只有已结束的场次才可以提起申诉；未结束场次的比分分歧会直接进入争议流程。")
            self._require_played_result(m)

            side = MatchService._resolve_athlete_side(conn, m, actor_user["id"])
            if not side:
                raise DomainError("您不是本场比赛的参赛选手，无权提起申诉。", status_code=403, code="FORBIDDEN")
            filed_team_id = m["side_a_team_id"] if side == "side_a" else m["side_b_team_id"]

            next_started = MatchStateMachine.is_started_or_beyond(m["next_match_status"])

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
                f"下一轮 {m['next_match_code']} 已开赛，转交组织者专项裁决"
                if next_started
                else "可由裁判或组织者复核改判"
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
        resolution_note = resolution_note.strip()
        if not resolution_note:
            raise DomainError("请填写复核裁决说明。")

        with self.db.transaction(write=True) as conn:
            appeal = conn.execute("SELECT * FROM appeals WHERE id = ?", (appeal_id,)).fetchone()
            if not appeal:
                raise DomainError("申诉记录不存在。", status_code=404, code="NOT_FOUND")
            if appeal["status"] != AppealStatus.OPEN.value:
                raise DomainError("该申诉已完成处理。", status_code=409, code="APPEAL_CLOSED")

            m = self._load_match(conn, appeal["match_id"])
            if m["status"] != MatchStatus.APPEALED.value:
                raise DomainError("本场比赛的原申诉已失效。", status_code=409, code="STALE_APPEAL")
            MatchStateMachine.ensure_transition(m["status"], MatchStatus.COMPLETED)
            next_started = MatchStateMachine.is_started_or_beyond(m["next_match_status"])
            special = decision in ("record_ruling", "void_and_reset_next")
            if (next_started or special) and actor_user["role"] != "organizer":
                raise DomainError(
                    "该申诉处理方式需要组织者专项裁决。",
                    status_code=403,
                    code="ORGANIZER_REQUIRED",
                )
            if not next_started and special:
                raise DomainError("专项裁决仅适用于下一轮已开赛的场次。", status_code=409, code="NO_STARTED_ROUND")

            old_winner = m["winner_team_id"]
            old_score = (
                "W/O" if m["result_type"] == ResultType.FORFEIT.value
                else f"{m['official_score_a']}:{m['official_score_b']}"
            )
            detail = {"appeal_id": appeal_id, "next_round_started": next_started}

            if decision in ("reject", "record_ruling"):
                note = m["result_note"]
                if decision == "reject":
                    status = AppealStatus.REJECTED
                    action = "appeal_rejected"
                    summary = f"驳回申诉（{m['match_code']}），维持原判 {old_score}：{resolution_note}"
                else:
                    status = AppealStatus.ORGANIZER_RULING
                    action = "appeal_organizer_ruling"
                    note = f"{note}｜组织者专项裁决：{resolution_note}".strip("｜")
                    summary = f"组织者专项裁决（{m['match_code']}），维持原赛果并记入档案：{resolution_note}"
                conn.execute(
                    "UPDATE matches SET status = ?, result_note = ?, updated_at = datetime('now') WHERE id = ?",
                    (MatchStatus.COMPLETED.value, note, m["id"]),
                )

            elif decision in ("uphold", "void_and_reset_next"):
                self._require_played_result(m)
                parsed = BadmintonScoreValidator.validate_submission(
                    m["scoring_format"], revised_score_a, revised_score_b, revised_game_scores
                )
                new_winner = m["side_a_team_id"] if parsed.winner_side == "side_a" else m["side_b_team_id"]
                reset = decision == "void_and_reset_next"
                if reset and new_winner == old_winner:
                    raise DomainError("胜方未变，请选择仅更正比分。", status_code=409, code="WINNER_UNCHANGED")
                if next_started and new_winner != old_winner and not reset:
                    raise DomainError(
                        "下一轮已经开赛，变更胜方需由组织者选择改判并重置后续场次。",
                        status_code=409,
                        code="NEXT_ROUND_STARTED",
                    )

                status = AppealStatus.UPHELD
                action = "appeal_organizer_reset" if reset else "appeal_upheld"
                ruling = "组织者改判并重置后续场次" if reset else "申诉复核改判"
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
                        f"{ruling}：{resolution_note}",
                        m["id"],
                    ),
                )

                new_score = f"{parsed.score_a}:{parsed.score_b}"
                detail.update(
                    old_winner=old_winner, new_winner=new_winner,
                    old_score=old_score, new_score=new_score,
                    old_game_scores=m["official_game_scores"], new_game_scores=parsed.game_scores,
                )
                if reset:
                    reset_codes = self._reset_downstream_chain(conn, m, new_winner, actor_user["id"], appeal_id)
                    detail["reset_matches"] = reset_codes
                    effect = f"已重置 {', '.join(reset_codes)}"
                elif new_winner != old_winner:
                    advance_winner_to_next_match(conn, m, new_winner)
                    effect = "已同步更正下一轮席位" if m["next_match_id"] else "已更新冠军"
                else:
                    effect = "胜方不变"
                summary = f"{ruling}（{m['match_code']}）：{old_score} → {new_score}，{effect}。{resolution_note}"
            else:
                raise DomainError("不支持的申诉处理选项。")

            conn.execute(
                """
                UPDATE appeals SET status = ?, resolution_note = ?, resolved_by_user_id = ?,
                    resolved_at = datetime('now'), next_round_started = ?
                WHERE id = ?
                """,
                (status.value, resolution_note, actor_user["id"], next_started, appeal_id),
            )
            log_audit(
                conn,
                tournament_id=m["tournament_id"],
                match_id=m["id"],
                actor_user_id=actor_user["id"],
                action_type=action,
                summary=summary,
                detail=detail,
            )

        return {
            "appeal_id": appeal_id,
            "match": self.match_service.get_match_detail(m["id"]),
        }

    @staticmethod
    def _reset_downstream_chain(
        conn: sqlite3.Connection,
        source: sqlite3.Row,
        replacement_team_id: int,
        actor_user_id: int,
        appeal_id: int,
    ) -> list[str]:
        reset_codes: list[str] = []
        current_id = source["next_match_id"]
        current_slot = source["next_slot"]
        incoming_team: int | None = replacement_team_id

        while current_id is not None:
            nm = AppealService._load_match(conn, current_id)
            reset_codes.append(nm["match_code"])
            conn.execute("UPDATE score_submissions SET is_active = 0 WHERE match_id = ?", (current_id,))

            pending = conn.execute(
                "SELECT id FROM appeals WHERE match_id = ? AND status = 'open'", (current_id,)
            ).fetchone()
            if pending:
                note = f"上游场次 {source['match_code']} 申诉 #{appeal_id} 改判，{nm['match_code']} 重赛，原申诉失效。"
                conn.execute(
                    """
                    UPDATE appeals SET status = ?, resolution_note = ?, resolved_by_user_id = ?,
                        resolved_at = datetime('now'), next_round_started = ?
                    WHERE id = ?
                    """,
                    (AppealStatus.ORGANIZER_RULING.value, note, actor_user_id,
                     MatchStateMachine.is_started_or_beyond(nm["next_match_status"]), pending["id"]),
                )
                log_audit(
                    conn,
                    tournament_id=source["tournament_id"],
                    match_id=current_id,
                    actor_user_id=actor_user_id,
                    action_type="appeal_invalidated",
                    summary=note,
                    detail={"appeal_id": pending["id"], "source_appeal_id": appeal_id},
                )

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
            (TournamentStatus.IN_PROGRESS.value, source["tournament_id"]),
        )
        return reset_codes
