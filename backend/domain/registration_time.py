from datetime import datetime, timedelta, timezone

from backend.domain.rules import DomainError


BEIJING = timezone(timedelta(hours=8))
DEADLINE_FORMAT = "%Y-%m-%d %H:%M"


def default_deadline(days: int = 7) -> str:
    return (datetime.now(BEIJING) + timedelta(days=days)).strftime(DEADLINE_FORMAT)


def _parse_deadline(value: str) -> datetime:
    return datetime.strptime(value.strip().replace("T", " "), DEADLINE_FORMAT).replace(tzinfo=BEIJING)


def normalize_deadline(value: str) -> str:
    try:
        deadline = _parse_deadline(value)
    except ValueError as exc:
        raise DomainError(
            "报名截止时间请填写北京时间，格式为 YYYY-MM-DD HH:MM。",
            code="INVALID_REGISTRATION_DEADLINE",
        ) from exc
    return deadline.strftime(DEADLINE_FORMAT)


def registration_closed(deadline: str) -> bool:
    try:
        cutoff = _parse_deadline(deadline)
    except ValueError:
        # 旧库可能保存了格式无效的时间，保留赛事浏览并关闭报名。
        return True
    return datetime.now(BEIJING) >= cutoff
