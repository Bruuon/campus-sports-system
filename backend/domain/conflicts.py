from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass(frozen=True)
class ScheduledMatchSnapshot:
    match_id: int
    tournament_id: int
    tournament_name: str
    match_code: str
    court_id: int | None
    court_name: str | None
    referee_id: int | None
    referee_name: str | None
    scheduled_start: str
    duration_minutes: int
    athlete_ids: tuple[int, ...]
    athlete_names: dict[int, str]


@dataclass(frozen=True)
class ScheduleConflict:
    conflict_type: str  # 'court' | 'referee' | 'athlete' | 'round_order'
    severity: str  # 'error'
    resource_label: str
    conflicting_match_id: int
    conflicting_match_code: str
    conflicting_tournament_name: str
    conflicting_time_window: str
    message: str

    def to_dict(self) -> dict:
        return {
            "conflict_type": self.conflict_type,
            "severity": self.severity,
            "resource_label": self.resource_label,
            "conflicting_match_id": self.conflicting_match_id,
            "conflicting_match_code": self.conflicting_match_code,
            "conflicting_tournament_name": self.conflicting_tournament_name,
            "conflicting_time_window": self.conflicting_time_window,
            "message": self.message,
        }


def parse_iso_datetime(value: str) -> datetime:
    cleaned = value.strip().replace(" ", "T")
    if len(cleaned) == 16:
        cleaned += ":00"
    return datetime.fromisoformat(cleaned)


def intervals_overlap(start_a: datetime, end_a: datetime, start_b: datetime, end_b: datetime) -> bool:
    return start_a < end_b and start_b < end_a


def precedes(first: int, second: int, next_matches: dict[int, int]) -> bool:
    """Walk a single-elimination path, including rounds without a time slot."""
    seen = set()
    while first in next_matches and first not in seen:
        seen.add(first)
        first = next_matches[first]
        if first == second:
            return True
    return False


class ConflictDetector:
    """Checks bracket order and overlapping reservations."""

    @staticmethod
    def detect(
        target_match_id: int,
        court_id: int | None,
        referee_id: int | None,
        scheduled_start: str,
        duration_minutes: int,
        target_athlete_ids: set[int],
        existing_matches: list[ScheduledMatchSnapshot],
        next_matches: dict[int, int] | None = None,
    ) -> list[ScheduleConflict]:
        start_a = parse_iso_datetime(scheduled_start)
        end_a = start_a + timedelta(minutes=duration_minutes)
        conflicts: list[ScheduleConflict] = []

        for other in existing_matches:
            if other.match_id == target_match_id:
                continue
            if not other.scheduled_start:
                continue
            start_b = parse_iso_datetime(other.scheduled_start)
            end_b = start_b + timedelta(minutes=other.duration_minutes)
            window_str = f"{start_b.strftime('%m-%d %H:%M')}–{end_b.strftime('%H:%M')}"
            if next_matches:
                too_early = start_a < end_b and precedes(other.match_id, target_match_id, next_matches)
                too_late = start_b < end_a and precedes(target_match_id, other.match_id, next_matches)
                if too_early or too_late:
                    limit = f"须在 {other.match_code} 结束后开赛" if too_early else f"须在 {other.match_code} 开赛前结束"
                    conflicts.append(ScheduleConflict(
                        conflict_type="round_order",
                        severity="error",
                        resource_label="轮次顺序",
                        conflicting_match_id=other.match_id,
                        conflicting_match_code=other.match_code,
                        conflicting_tournament_name=other.tournament_name,
                        conflicting_time_window=window_str,
                        message=f"轮次冲突：本场{limit}（{other.tournament_name}，{window_str}）。",
                    ))
            if not intervals_overlap(start_a, end_a, start_b, end_b):
                continue

            if court_id is not None and other.court_id == court_id:
                conflicts.append(
                    ScheduleConflict(
                        conflict_type="court",
                        severity="error",
                        resource_label=other.court_name or f"场地#{court_id}",
                        conflicting_match_id=other.match_id,
                        conflicting_match_code=other.match_code,
                        conflicting_tournament_name=other.tournament_name,
                        conflicting_time_window=window_str,
                        message=(
                            f"场地冲突：{other.court_name or f'场地#{court_id}'} 在 {window_str} "
                            f"已安排「{other.tournament_name} {other.match_code}」。"
                        ),
                    )
                )

            if referee_id is not None and other.referee_id == referee_id:
                conflicts.append(
                    ScheduleConflict(
                        conflict_type="referee",
                        severity="error",
                        resource_label=other.referee_name or f"裁判#{referee_id}",
                        conflicting_match_id=other.match_id,
                        conflicting_match_code=other.match_code,
                        conflicting_tournament_name=other.tournament_name,
                        conflicting_time_window=window_str,
                        message=(
                            f"裁判冲突：裁判 {other.referee_name or f'#{referee_id}'} 在 {window_str} "
                            f"已执裁「{other.tournament_name} {other.match_code}」。"
                        ),
                    )
                )

            overlap_athletes = target_athlete_ids.intersection(other.athlete_ids)
            for aid in sorted(overlap_athletes):
                aname = other.athlete_names.get(aid, f"选手#{aid}")
                conflicts.append(
                    ScheduleConflict(
                        conflict_type="athlete",
                        severity="error",
                        resource_label=aname,
                        conflicting_match_id=other.match_id,
                        conflicting_match_code=other.match_code,
                        conflicting_tournament_name=other.tournament_name,
                        conflicting_time_window=window_str,
                        message=(
                            f"选手时间冲突：{aname} 在 {window_str} "
                            f"需参加「{other.tournament_name} {other.match_code}」。"
                        ),
                    )
                )

        return conflicts
