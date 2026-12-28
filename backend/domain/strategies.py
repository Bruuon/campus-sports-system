from __future__ import annotations

import math
import random
from abc import ABC, abstractmethod
from dataclasses import dataclass

from backend.domain.enums import FormatType
from backend.domain.rules import DomainError


@dataclass(frozen=True)
class BracketSlotPlan:
    round_number: int
    round_name: str
    match_order: int
    match_code: str
    side_a_team_id: int | None
    side_b_team_id: int | None
    next_round_number: int | None
    next_match_order: int | None
    next_slot: str | None  # 'side_a' or 'side_b'


class TournamentFormatStrategy(ABC):
    """Abstract strategy so future formats (Round Robin, Double Elimination) plug in without rewriting score confirmation."""

    format_type: FormatType
    display_name: str
    description: str
    is_implemented: bool = False

    @abstractmethod
    def generate_matches(
        self,
        team_ids: list[int],
        max_teams: int,
        random_seed: int | None = None,
    ) -> list[BracketSlotPlan]:
        ...


class SingleEliminationStrategy(TournamentFormatStrategy):
    format_type = FormatType.SINGLE_ELIMINATION
    display_name = "单败淘汰赛"
    description = "标准淘汰对阵树，胜者晋级下一轮直至决出冠军，支持 4/8/16 签位及不足额轮空处理。"
    is_implemented = True

    @staticmethod
    def _round_name(remaining_slots: int) -> str:
        mapping = {
            2: "决赛",
            4: "半决赛",
            8: "四分之一决赛",
            16: "八分之一决赛",
        }
        return mapping.get(remaining_slots, f"{remaining_slots}强赛")

    @staticmethod
    def _round_prefix(remaining_slots: int) -> str:
        mapping = {
            2: "F",
            4: "SF",
            8: "QF",
            16: "R16",
        }
        return mapping.get(remaining_slots, f"R{remaining_slots}")

    def generate_matches(
        self,
        team_ids: list[int],
        max_teams: int,
        random_seed: int | None = None,
    ) -> list[BracketSlotPlan]:
        if len(team_ids) < 2:
            raise DomainError("至少需要 2 支已确认队伍才能抽签生成对阵表。")
        if len(team_ids) > max_teams:
            raise DomainError(f"已确认队伍数（{len(team_ids)}）超过赛事签位上限（{max_teams}）。")

        # Choose smallest power-of-2 bracket >= len(team_ids), capped by max_teams
        bracket_size = 4
        while bracket_size < len(team_ids):
            bracket_size *= 2
        if bracket_size > max_teams:
            bracket_size = max_teams

        shuffled = list(team_ids)
        rng = random.Random(random_seed)
        rng.shuffle(shuffled)

        # Pad with None (byes) distributed across slots so top seeds get first-round byes cleanly
        slots: list[int | None] = [None] * bracket_size
        # Place teams in standard pairing spread: first fill side A of every match, then side B
        num_r1_matches = bracket_size // 2
        idx = 0
        for m in range(num_r1_matches):
            if idx < len(shuffled):
                slots[m * 2] = shuffled[idx]
                idx += 1
        for m in range(num_r1_matches):
            if idx < len(shuffled):
                slots[m * 2 + 1] = shuffled[idx]
                idx += 1

        total_rounds = int(math.log2(bracket_size))
        plans: list[BracketSlotPlan] = []

        for round_num in range(1, total_rounds + 1):
            remaining_slots = bracket_size // (2 ** (round_num - 1))
            num_matches = remaining_slots // 2
            r_name = self._round_name(remaining_slots)
            prefix = self._round_prefix(remaining_slots)

            for m_order in range(1, num_matches + 1):
                code = f"{prefix}{m_order}" if num_matches > 1 else prefix
                if round_num == 1:
                    side_a = slots[(m_order - 1) * 2]
                    side_b = slots[(m_order - 1) * 2 + 1]
                else:
                    side_a = None
                    side_b = None

                if round_num < total_rounds:
                    next_round = round_num + 1
                    next_order = (m_order + 1) // 2
                    next_slot = "side_a" if m_order % 2 == 1 else "side_b"
                else:
                    next_round = None
                    next_order = None
                    next_slot = None

                plans.append(
                    BracketSlotPlan(
                        round_number=round_num,
                        round_name=r_name,
                        match_order=m_order,
                        match_code=code,
                        side_a_team_id=side_a,
                        side_b_team_id=side_b,
                        next_round_number=next_round,
                        next_match_order=next_order,
                        next_slot=next_slot,
                    )
                )

        return plans


class RoundRobinStrategy(TournamentFormatStrategy):
    format_type = FormatType.ROUND_ROBIN
    display_name = "单循环积分赛（扩展预留）"
    description = "所有队伍两两交手并按胜场与净胜分排名。已预留赛制策略接口，后续版本接入，当前第一版暂未开放。"
    is_implemented = False

    def generate_matches(
        self,
        team_ids: list[int],
        max_teams: int,
        random_seed: int | None = None,
    ) -> list[BracketSlotPlan]:
        raise DomainError("单循环积分赛已预留扩展接口，当前版本仅开放单败淘汰赛。", status_code=501, code="FORMAT_NOT_IMPLEMENTED")


class DoubleEliminationStrategy(TournamentFormatStrategy):
    format_type = FormatType.DOUBLE_ELIMINATION
    display_name = "双败淘汰赛（扩展预留）"
    description = "包含胜者组与败者组的双败赛制。已预留赛制策略接口，后续版本接入，当前第一版暂未开放。"
    is_implemented = False

    def generate_matches(
        self,
        team_ids: list[int],
        max_teams: int,
        random_seed: int | None = None,
    ) -> list[BracketSlotPlan]:
        raise DomainError("双败淘汰赛已预留扩展接口，当前版本仅开放单败淘汰赛。", status_code=501, code="FORMAT_NOT_IMPLEMENTED")


FORMAT_REGISTRY: dict[FormatType, TournamentFormatStrategy] = {
    FormatType.SINGLE_ELIMINATION: SingleEliminationStrategy(),
    FormatType.ROUND_ROBIN: RoundRobinStrategy(),
    FormatType.DOUBLE_ELIMINATION: DoubleEliminationStrategy(),
}


def get_format_strategy(format_type: FormatType | str) -> TournamentFormatStrategy:
    return FORMAT_REGISTRY[FormatType(format_type)]
