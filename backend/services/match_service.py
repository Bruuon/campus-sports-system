from __future__ import annotations

import sqlite3

from backend.database import Database
from backend.domain.enums import MatchStatus, ResultType, TournamentStatus
from backend.domain.rules import BadmintonScoreValidator, DomainError
from backend.domain.state_machine import MatchStateMachine
from backend.services.scheduling_service import SchedulingService
from backend.services.tournament_service import TournamentService, log_audit


def advance_winner_to_next_match(
    conn: sqlite3.Connection,
    match_row: sqlite3.Row,
    winner_team_id: int,
) -> None:
    if winner_team_id is None or winner_team_id not in (match_row["side_a_team_id"], match_row["side_b_team_id"]):
        raise DomainError("胜方必须是本场参赛队伍。", code="INVALID_WINNER")
    next_mid = match_row["next_match_id"]
    next_slot = match_row["next_slot"]

    if next_mid is None:
        # Final match completed -> crown champion
        conn.execute(
            "UPDATE tournaments SET champion_team_id = ?, status = ? WHERE id = ?",
            (winner_team_id, TournamentStatus.COMPLETED.value, match_row["tournament_id"]),
        )
        return

    slot_col = "side_a_team_id" if next_slot == "side_a" else "side_b_team_id"
    conn.execute(
        f"UPDATE matches SET {slot_col} = ?, updated_at = datetime('now') WHERE id = ?",
        (winner_team_id, next_mid),
    )
    nm = conn.execute(
        "SELECT id, side_a_team_id, side_b_team_id, status FROM matches WHERE id = ?",
        (next_mid,),
    ).fetchone()
    if nm and nm["side_a_team_id"] and nm["side_b_team_id"] and nm["status"] == MatchStatus.PENDING_PLAYERS.value:
        conn.execute(
            "UPDATE matches SET status = ?, updated_at = datetime('now') WHERE id = ?",
            (MatchStatus.SCHEDULED.value, next_mid),
        )


class MatchService:
    def __init__(self, db: Database) -> None:
        self.db = db
        self.tournament_service = TournamentService(db)

    def get_match_detail(self, match_id: int) -> dict:
        with self.db.transaction() as conn:
            row = conn.execute("SELECT tournament_id FROM matches WHERE id = ?", (match_id,)).fetchone()
            if not row:
                raise DomainError("比赛场次不存在。", status_code=404, code="NOT_FOUND")
            tournament_id = row["tournament_id"]
        detail = self.tournament_service.get_tournament_detail(tournament_id)
        for m in detail["matches"]:
            if m["id"] == match_id:
                m["tournament_name"] = detail["name"]
                m["scoring_format"] = detail["scoring_format"]
                m["entry_mode"] = detail["entry_mode"]
                return m
        raise DomainError("比赛场次不存在。", status_code=404, code="NOT_FOUND")

    def start_match(self, match_id: int, actor_user: dict) -> dict:
        with self.db.transaction(write=True) as conn:
            m = self._load_match(conn, match_id)
            self._check_referee(m, actor_user)
            if actor_user["role"] not in ("organizer", "referee"):
                raise DomainError("只有裁判或组织者可以将比赛标记为进行中。", status_code=403, code="FORBIDDEN")
            if not m["side_a_team_id"] or not m["side_b_team_id"]:
                raise DomainError("双方参赛队伍尚未全部确定，暂时无法开赛。")

            MatchStateMachine.ensure_transition(m["status"], MatchStatus.IN_PROGRESS)
            if m["scheduled_start"]:
                SchedulingService.ensure_available(
                    conn, m, m["court_id"], m["referee_id"], m["scheduled_start"], m["duration_minutes"]
                )
            conn.execute(
                "UPDATE matches SET status = ?, updated_at = datetime('now') WHERE id = ?",
                (MatchStatus.IN_PROGRESS.value, match_id),
            )
            log_audit(
                conn,
                tournament_id=m["tournament_id"],
                match_id=match_id,
                actor_user_id=actor_user["id"],
                action_type="match_started",
                summary=f"场次 {m['match_code']} 正式开赛（状态：进行中）",
            )
        return self.get_match_detail(match_id)

    def submit_score(
        self,
        match_id: int,
        actor_user: dict,
        *,
        score_a: int | None,
        score_b: int | None,
        game_scores: str = "",
        note: str = "",
    ) -> dict:
        if actor_user["role"] != "athlete":
            raise DomainError("比分提报入口仅供本场参赛选手使用；裁判裁决请使用裁决入口。", status_code=403, code="FORBIDDEN")

        with self.db.transaction(write=True) as conn:
            m = self._load_match(conn, match_id)
            t = conn.execute("SELECT * FROM tournaments WHERE id = ?", (m["tournament_id"],)).fetchone()
            if m["status"] not in (
                MatchStatus.IN_PROGRESS.value,
                MatchStatus.PENDING_CONFIRMATION.value,
            ):
                raise DomainError(
                    f"当前比赛状态为「{MatchStateMachine.STATUS_LABELS[MatchStatus(m['status'])]}」，不可提交比分。",
                    code="INVALID_STATE",
                )

            side = self._resolve_athlete_side(conn, m, actor_user["id"])
            if side is None:
                raise DomainError("您不是本场比赛的参赛选手，无法提交比分。", status_code=403, code="FORBIDDEN")

            # Prevent same side submitting twice while waiting
            existing_same_side = conn.execute(
                "SELECT id FROM score_submissions WHERE match_id = ? AND submitted_side = ? AND is_active = 1",
                (match_id, side),
            ).fetchone()
            if existing_same_side:
                raise DomainError("您所在一方已提交过比分，请等待对方确认或由裁判处理争议。", status_code=409, code="DUPLICATE_SUBMISSION")

            parsed = BadmintonScoreValidator.validate_submission(
                t["scoring_format"], score_a, score_b, game_scores
            )
            claimed_winner_id = m["side_a_team_id"] if parsed.winner_side == "side_a" else m["side_b_team_id"]

            conn.execute(
                """
                INSERT INTO score_submissions (
                    match_id, submitted_by_user_id, submitted_side,
                    score_a, score_b, game_scores, claimed_winner_team_id, note, is_active
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)
                """,
                (
                    match_id,
                    actor_user["id"],
                    side,
                    parsed.score_a,
                    parsed.score_b,
                    parsed.game_scores,
                    claimed_winner_id,
                    note.strip(),
                ),
            )

            other_side = "side_b" if side == "side_a" else "side_a"
            other_sub = conn.execute(
                "SELECT * FROM score_submissions WHERE match_id = ? AND submitted_side = ? AND is_active = 1",
                (match_id, other_side),
            ).fetchone()

            side_label = "甲方" if side == "side_a" else "乙方"
            score_display = f"{parsed.score_a}:{parsed.score_b}" + (f"（{parsed.game_scores}）" if parsed.game_scores and parsed.game_scores != f"{parsed.score_a}-{parsed.score_b}" else "")

            if not other_sub:
                # First submission -> pending_confirmation, next round remains TBD
                MatchStateMachine.ensure_transition(m["status"], MatchStatus.PENDING_CONFIRMATION)
                conn.execute(
                    "UPDATE matches SET status = ?, updated_at = datetime('now') WHERE id = ?",
                    (MatchStatus.PENDING_CONFIRMATION.value, match_id),
                )
                log_audit(
                    conn,
                    tournament_id=m["tournament_id"],
                    match_id=match_id,
                    actor_user_id=actor_user["id"],
                    action_type="score_submitted",
                    summary=f"{side_label}提交比分（按甲:乙顺序）：{score_display}，等待对方确认（下一轮席位保持待定）",
                    detail={"side": side, "score_a": parsed.score_a, "score_b": parsed.score_b, "game_scores": parsed.game_scores},
                )
            else:
                # Both sides submitted -> compare strictly on unified (score_a, score_b, game_scores, claimed_winner)
                is_consistent = (
                    other_sub["score_a"] == parsed.score_a
                    and other_sub["score_b"] == parsed.score_b
                    and other_sub["claimed_winner_team_id"] == claimed_winner_id
                    and (other_sub["game_scores"] or "") == (parsed.game_scores or "")
                )
                if is_consistent:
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
                            claimed_winner_id,
                            ResultType.NORMAL.value,
                            "双方提交比分完全一致，系统自动确认并更新晋级名单",
                            match_id,
                        ),
                    )
                    advance_winner_to_next_match(conn, m, claimed_winner_id)
                    log_audit(
                        conn,
                        tournament_id=m["tournament_id"],
                        match_id=match_id,
                        actor_user_id=actor_user["id"],
                        action_type="score_confirmed",
                        summary=f"双方比分核对一致（甲:乙 {score_display}），成绩正式确认并自动晋级",
                        detail={"score_a": parsed.score_a, "score_b": parsed.score_b, "winner_team_id": claimed_winner_id},
                    )
                else:
                    MatchStateMachine.ensure_transition(m["status"], MatchStatus.DISPUTED)
                    conn.execute(
                        "UPDATE matches SET status = ?, updated_at = datetime('now') WHERE id = ?",
                        (MatchStatus.DISPUTED.value, match_id),
                    )
                    log_audit(
                        conn,
                        tournament_id=m["tournament_id"],
                        match_id=match_id,
                        actor_user_id=actor_user["id"],
                        action_type="score_disputed",
                        summary=(
                            f"比分核对不一致！保留双方记录（{other_sub['score_a']}:{other_sub['score_b']} vs "
                            f"{parsed.score_a}:{parsed.score_b}），进入「争议中」待裁判核实，下一轮席位保持待定"
                        ),
                        detail={
                            "first_submission": {"side": other_sub["submitted_side"], "score_a": other_sub["score_a"], "score_b": other_sub["score_b"]},
                            "second_submission": {"side": side, "score_a": parsed.score_a, "score_b": parsed.score_b},
                        },
                    )
        return self.get_match_detail(match_id)

    def adjudicate_dispute(
        self,
        match_id: int,
        actor_user: dict,
        *,
        score_a: int | None,
        score_b: int | None,
        game_scores: str = "",
        ruling_note: str,
    ) -> dict:
        if actor_user["role"] not in ("referee", "organizer"):
            raise DomainError("只有裁判或组织者可以裁决比分争议。", status_code=403, code="FORBIDDEN")
        if not ruling_note.strip():
            raise DomainError("裁决比分争议必须填写核实与裁决说明。")

        with self.db.transaction(write=True) as conn:
            m = self._load_match(conn, match_id)
            self._check_referee(m, actor_user)
            if m["status"] != MatchStatus.DISPUTED.value:
                raise DomainError("只有处于「争议中」的场次才能执行争议裁决。", code="INVALID_STATE")

            t = conn.execute("SELECT * FROM tournaments WHERE id = ?", (m["tournament_id"],)).fetchone()
            parsed = BadmintonScoreValidator.validate_submission(
                t["scoring_format"], score_a, score_b, game_scores
            )
            winner_id = m["side_a_team_id"] if parsed.winner_side == "side_a" else m["side_b_team_id"]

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
                    winner_id,
                    ResultType.ADJUDICATED.value,
                    ruling_note.strip(),
                    match_id,
                ),
            )
            advance_winner_to_next_match(conn, m, winner_id)
            log_audit(
                conn,
                tournament_id=m["tournament_id"],
                match_id=match_id,
                actor_user_id=actor_user["id"],
                action_type="dispute_adjudicated",
                summary=f"争议裁决完成（{m['match_code']}）：正式比分 {parsed.score_a}:{parsed.score_b}，说明：{ruling_note.strip()}",
                detail={
                    "score_a": parsed.score_a, "score_b": parsed.score_b, "game_scores": parsed.game_scores,
                    "winner_team_id": winner_id, "ruling_note": ruling_note.strip(),
                },
            )
        return self.get_match_detail(match_id)

    def record_forfeit(
        self,
        match_id: int,
        actor_user: dict,
        *,
        forfeiting_side: str | None = None,
        reason: str,
    ) -> dict:
        if not reason.strip():
            raise DomainError("请填写弃权原因（如伤病退赛、迟到超限等）。")

        with self.db.transaction(write=True) as conn:
            m = self._load_match(conn, match_id)
            if m["status"] not in (
                MatchStatus.SCHEDULED.value,
                MatchStatus.IN_PROGRESS.value,
                MatchStatus.PENDING_CONFIRMATION.value,
            ):
                raise DomainError("当前场次状态不支持登记弃权。", code="INVALID_STATE")
            if not m["side_a_team_id"] or not m["side_b_team_id"]:
                raise DomainError("双方选手尚未全部就位，无法登记弃权。")

            if actor_user["role"] == "athlete":
                my_side = self._resolve_athlete_side(conn, m, actor_user["id"])
                if not my_side:
                    raise DomainError("您不是本场参赛选手，无法提交弃权。", status_code=403, code="FORBIDDEN")
                if forfeiting_side and forfeiting_side != my_side:
                    raise DomainError("参赛选手只能为己方申报弃权，不能替对手弃权。", status_code=403, code="FORBIDDEN")
                actual_forfeit_side = my_side
            elif actor_user["role"] in ("referee", "organizer"):
                self._check_referee(m, actor_user)
                if forfeiting_side not in ("side_a", "side_b"):
                    raise DomainError("裁判或组织者登记弃权时，必须明确指定弃权方（side_a 或 side_b）。")
                actual_forfeit_side = forfeiting_side
            else:
                raise DomainError("您没有权限登记弃权。", status_code=403, code="FORBIDDEN")

            winner_id = m["side_b_team_id"] if actual_forfeit_side == "side_a" else m["side_a_team_id"]
            forfeit_label = "甲方" if actual_forfeit_side == "side_a" else "乙方"

            MatchStateMachine.ensure_transition(m["status"], MatchStatus.COMPLETED)
            conn.execute(
                """
                UPDATE matches
                SET status = ?, official_score_a = NULL, official_score_b = NULL,
                    official_game_scores = 'W/O', winner_team_id = ?,
                    result_type = ?, result_note = ?, updated_at = datetime('now')
                WHERE id = ?
                """,
                (
                    MatchStatus.COMPLETED.value,
                    winner_id,
                    ResultType.FORFEIT.value,
                    f"{forfeit_label}弃权：{reason.strip()}",
                    match_id,
                ),
            )
            advance_winner_to_next_match(conn, m, winner_id)
            log_audit(
                conn,
                tournament_id=m["tournament_id"],
                match_id=match_id,
                actor_user_id=actor_user["id"],
                action_type="match_forfeited",
                summary=f"场次 {m['match_code']} 登记{forfeit_label}弃权，对手自动晋级（原因：{reason.strip()}）",
                detail={"forfeiting_side": actual_forfeit_side, "winner_team_id": winner_id, "reason": reason.strip()},
            )
        return self.get_match_detail(match_id)

    @staticmethod
    def _check_referee(match: sqlite3.Row, user: dict) -> None:
        if user["role"] == "referee" and match["referee_id"] not in (None, user["id"]):
            raise DomainError("本场已指派其他裁判，请由当值裁判或组织者操作。", status_code=403, code="FORBIDDEN")

    @staticmethod
    def _load_match(conn: sqlite3.Connection, match_id: int) -> sqlite3.Row:
        row = conn.execute("SELECT * FROM matches WHERE id = ?", (match_id,)).fetchone()
        if not row:
            raise DomainError("比赛场次不存在。", status_code=404, code="NOT_FOUND")
        return row

    @staticmethod
    def _resolve_athlete_side(conn: sqlite3.Connection, match_row: sqlite3.Row, user_id: int) -> str | None:
        if match_row["side_a_team_id"]:
            in_a = conn.execute(
                "SELECT 1 FROM team_members WHERE team_id = ? AND user_id = ?",
                (match_row["side_a_team_id"], user_id),
            ).fetchone()
            if in_a:
                return "side_a"
        if match_row["side_b_team_id"]:
            in_b = conn.execute(
                "SELECT 1 FROM team_members WHERE team_id = ? AND user_id = ?",
                (match_row["side_b_team_id"], user_id),
            ).fetchone()
            if in_b:
                return "side_b"
        return None
