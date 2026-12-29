from __future__ import annotations

from backend.domain.enums import MatchStatus
from backend.domain.rules import DomainError


class MatchStateMachine:
    """Explicit state machine governing the lifecycle of a single Match object."""

    ALLOWED_TRANSITIONS: dict[MatchStatus, set[MatchStatus]] = {
        MatchStatus.PENDING_PLAYERS: {MatchStatus.SCHEDULED, MatchStatus.COMPLETED},
        MatchStatus.SCHEDULED: {
            MatchStatus.IN_PROGRESS,
            MatchStatus.PENDING_CONFIRMATION,
            MatchStatus.COMPLETED,  # walkover / forfeit before start
        },
        MatchStatus.IN_PROGRESS: {
            MatchStatus.PENDING_CONFIRMATION,
            MatchStatus.COMPLETED,  # forfeit or direct referee finalization
        },
        MatchStatus.PENDING_CONFIRMATION: {
            MatchStatus.COMPLETED,  # both sides agree
            MatchStatus.DISPUTED,  # sides disagree
        },
        MatchStatus.DISPUTED: {
            MatchStatus.COMPLETED,  # referee adjudicates
        },
        MatchStatus.COMPLETED: {
            MatchStatus.APPEALED,  # post-match appeal filed
        },
        MatchStatus.APPEALED: {
            MatchStatus.COMPLETED,  # appeal resolved (upheld, rejected, or organizer ruling)
        },
    }

    STATUS_LABELS: dict[MatchStatus, str] = {
        MatchStatus.PENDING_PLAYERS: "待定对手",
        MatchStatus.SCHEDULED: "待开始",
        MatchStatus.IN_PROGRESS: "进行中",
        MatchStatus.PENDING_CONFIRMATION: "待确认",
        MatchStatus.DISPUTED: "争议中",
        MatchStatus.COMPLETED: "已结束",
        MatchStatus.APPEALED: "申诉复核中",
    }

    @classmethod
    def ensure_transition(cls, current: MatchStatus | str, target: MatchStatus | str) -> None:
        cur = MatchStatus(current)
        tgt = MatchStatus(target)
        if tgt not in cls.ALLOWED_TRANSITIONS[cur]:
            raise DomainError(
                f"比赛当前处于「{cls.STATUS_LABELS[cur]}」状态，不能直接变更为「{cls.STATUS_LABELS[tgt]}」。",
                code="INVALID_STATE_TRANSITION",
            )

    @classmethod
    def is_started_or_beyond(cls, status: MatchStatus | str | None) -> bool:
        if status is None:
            return False
        st = MatchStatus(status)
        return st in {
            MatchStatus.IN_PROGRESS,
            MatchStatus.PENDING_CONFIRMATION,
            MatchStatus.DISPUTED,
            MatchStatus.COMPLETED,
            MatchStatus.APPEALED,
        }
