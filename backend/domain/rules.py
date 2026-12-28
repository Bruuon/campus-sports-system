from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Iterable

from backend.domain.enums import EntryMode, GenderRule, ScoringFormat


class DomainError(ValueError):
    """Business rule violation with HTTP status mapping."""

    def __init__(self, message: str, status_code: int = 400, code: str = "RULE_VIOLATION", details: dict | None = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code
        self.details = details or {}


@dataclass(frozen=True)
class AthleteProfile:
    id: int
    display_name: str
    student_id: str | None
    college: str
    gender: str | None


@dataclass(frozen=True)
class ParsedScore:
    score_a: int
    score_b: int
    game_scores: str
    winner_side: str  # 'side_a' or 'side_b'


class BadmintonScoreValidator:
    """Validates official badminton scoring (21-point system, deuce up to 30)."""

    @staticmethod
    def validate_single_game(a: int, b: int) -> str:
        if a < 0 or b < 0:
            raise DomainError("单局比分不能为负数。")
        if a == b:
            raise DomainError("羽毛球比赛不允许平局，请填写分出胜负的比分。")
        high, low = (a, b) if a > b else (b, a)
        if high < 21:
            raise DomainError("羽毛球 21 分制单局获胜方至少需要达到 21 分。")
        if high > 30:
            raise DomainError("羽毛球 21 分制单局最高分为 30 分。")
        if high == 21:
            if high - low < 2:
                raise DomainError("20 平后需要领先 2 分才能获胜（例如 22:20）。")
        elif 22 <= high <= 29:
            if high - low != 2:
                raise DomainError("加分阶段（22 分至 29 分）获胜分差必须恰好为 2 分。")
        elif high == 30:
            if low not in (28, 29):
                raise DomainError("30 分封顶局的负方比分应为 28 或 29 分。")
        return "side_a" if a > b else "side_b"

    @classmethod
    def validate_submission(
        cls,
        scoring_format: ScoringFormat | str,
        score_a: int | None,
        score_b: int | None,
        game_scores: str = "",
    ) -> ParsedScore:
        fmt = ScoringFormat(scoring_format)
        raw_games = game_scores.strip()

        if fmt == ScoringFormat.SINGLE_GAME_21:
            if score_a is None or score_b is None:
                raise DomainError("一局 21 分制必须填写甲方与乙方比分。")
            winner_side = cls.validate_single_game(score_a, score_b)
            canonical = f"{score_a}-{score_b}"
            return ParsedScore(score_a=score_a, score_b=score_b, game_scores=canonical, winner_side=winner_side)

        # BEST_OF_3_21
        if raw_games:
            parts = [p.strip() for p in raw_games.replace("，", ",").replace(";", ",").split(",") if p.strip()]
            if len(parts) not in (2, 3):
                raise DomainError("三局两胜制需填写 2 局或 3 局的每局比分，例如：21-18, 19-21, 21-16。")
            wins_a = 0
            wins_b = 0
            normalized_parts: list[str] = []
            for idx, part in enumerate(parts):
                sep = "-" if "-" in part else ":"
                if sep not in part:
                    raise DomainError(f"第 {idx + 1} 局比分格式无效：{part}，请使用如 21-18 的格式。")
                left, right = part.split(sep, 1)
                try:
                    ga, gb = int(left.strip()), int(right.strip())
                except ValueError as exc:
                    raise DomainError(f"第 {idx + 1} 局比分必须为整数。") from exc
                g_win = cls.validate_single_game(ga, gb)
                if g_win == "side_a":
                    wins_a += 1
                else:
                    wins_b += 1
                normalized_parts.append(f"{ga}-{gb}")
                if idx == 1 and (wins_a == 2 or wins_b == 2) and len(parts) == 3:
                    raise DomainError("前两局已分出 2:0 胜负，不应再出现第三局。")
            if max(wins_a, wins_b) != 2:
                raise DomainError("三局两胜制必须有一方先胜 2 局。")
            winner_side = "side_a" if wins_a > wins_b else "side_b"
            return ParsedScore(
                score_a=wins_a,
                score_b=wins_b,
                game_scores=", ".join(normalized_parts),
                winner_side=winner_side,
            )

        # Fallback if caller provided sets won directly (e.g., 2:0 or 2:1)
        if score_a is None or score_b is None:
            raise DomainError("请填写每局比分（如 21-18, 21-16）或总局分（如 2:1）。")
        if not ((score_a == 2 and score_b in (0, 1)) or (score_b == 2 and score_a in (0, 1))):
            raise DomainError("三局两胜制的总局分只能为 2:0、2:1、0:2 或 1:2。")
        winner_side = "side_a" if score_a > score_b else "side_b"
        return ParsedScore(score_a=score_a, score_b=score_b, game_scores="", winner_side=winner_side)


class EntryRuleStrategy(ABC):
    """Extensible strategy for singles vs doubles registration eligibility."""

    mode: EntryMode

    @abstractmethod
    def validate_members(
        self,
        athletes: list[AthleteProfile],
        gender_rule: GenderRule,
        allowed_colleges: list[str],
    ) -> None:
        ...

    @staticmethod
    def _check_colleges(athletes: Iterable[AthleteProfile], allowed_colleges: list[str]) -> None:
        if not allowed_colleges:
            return
        allowed_set = {c.strip() for c in allowed_colleges if c.strip()}
        for athlete in athletes:
            if athlete.college not in allowed_set:
                raise DomainError(
                    f"选手 {athlete.display_name}（{athlete.college or '未填写学院'}）不符合本赛事限定的学院范围（{'、'.join(allowed_set)}）。",
                    code="ELIGIBILITY_COLLEGE",
                )


class SinglesEntryRule(EntryRuleStrategy):
    mode = EntryMode.SINGLES

    def validate_members(
        self,
        athletes: list[AthleteProfile],
        gender_rule: GenderRule,
        allowed_colleges: list[str],
    ) -> None:
        if len(athletes) != 1:
            raise DomainError("单打项目每支参赛单位仅限 1 名选手。")
        self._check_colleges(athletes, allowed_colleges)
        athlete = athletes[0]
        if gender_rule == GenderRule.MEN and athlete.gender != "M":
            raise DomainError(f"选手 {athlete.display_name} 不符合男子单打性别要求。", code="ELIGIBILITY_GENDER")
        if gender_rule == GenderRule.WOMEN and athlete.gender != "F":
            raise DomainError(f"选手 {athlete.display_name} 不符合女子单打性别要求。", code="ELIGIBILITY_GENDER")
        if gender_rule == GenderRule.MIXED:
            raise DomainError("单打项目不支持混合性别规则。", code="INVALID_RULE")


class DoublesEntryRule(EntryRuleStrategy):
    mode = EntryMode.DOUBLES

    def validate_members(
        self,
        athletes: list[AthleteProfile],
        gender_rule: GenderRule,
        allowed_colleges: list[str],
    ) -> None:
        if len(athletes) != 2:
            raise DomainError("双打队伍必须由 2 名不同选手组成。")
        if athletes[0].id == athletes[1].id:
            raise DomainError("双打搭档不能选择本人，请选择另一位参赛选手。", code="SELF_PAIRING")
        self._check_colleges(athletes, allowed_colleges)
        genders = [a.gender for a in athletes]
        if gender_rule == GenderRule.MEN and any(g != "M" for g in genders):
            raise DomainError("男子双打要求两名队员均为男生。", code="ELIGIBILITY_GENDER")
        if gender_rule == GenderRule.WOMEN and any(g != "F" for g in genders):
            raise DomainError("女子双打要求两名队员均为女生。", code="ELIGIBILITY_GENDER")
        if gender_rule == GenderRule.MIXED and sorted(g or "" for g in genders) != ["F", "M"]:
            raise DomainError("混合双打要求由 1 名男生与 1 名女生搭档组成。", code="ELIGIBILITY_GENDER")


ENTRY_RULE_REGISTRY: dict[EntryMode, EntryRuleStrategy] = {
    EntryMode.SINGLES: SinglesEntryRule(),
    EntryMode.DOUBLES: DoublesEntryRule(),
}


def get_entry_rule(entry_mode: EntryMode | str) -> EntryRuleStrategy:
    return ENTRY_RULE_REGISTRY[EntryMode(entry_mode)]
