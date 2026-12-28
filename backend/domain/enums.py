from __future__ import annotations

from enum import Enum


class UserRole(str, Enum):
    ORGANIZER = "organizer"
    REFEREE = "referee"
    ATHLETE = "athlete"
    SPECTATOR = "spectator"


class Gender(str, Enum):
    MALE = "M"
    FEMALE = "F"


class GenderRule(str, Enum):
    ANY = "any"
    MEN = "men"
    WOMEN = "women"
    MIXED = "mixed"


class EntryMode(str, Enum):
    SINGLES = "singles"
    DOUBLES = "doubles"


class FormatType(str, Enum):
    SINGLE_ELIMINATION = "single_elimination"
    ROUND_ROBIN = "round_robin"  # Planned extension
    DOUBLE_ELIMINATION = "double_elimination"  # Planned extension


class ScoringFormat(str, Enum):
    SINGLE_GAME_21 = "single_game_21"
    BEST_OF_3_21 = "best_of_3_21"


class TournamentStatus(str, Enum):
    REGISTRATION = "registration"
    READY_FOR_DRAW = "ready_for_draw"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"


class RegistrationStatus(str, Enum):
    PENDING_PARTNER = "pending_partner"
    CONFIRMED = "confirmed"
    WITHDRAWN = "withdrawn"
    REJECTED = "rejected"


class MatchStatus(str, Enum):
    PENDING_PLAYERS = "pending_players"
    SCHEDULED = "scheduled"
    IN_PROGRESS = "in_progress"
    PENDING_CONFIRMATION = "pending_confirmation"
    DISPUTED = "disputed"
    COMPLETED = "completed"
    APPEALED = "appealed"


class ResultType(str, Enum):
    NORMAL = "normal"
    FORFEIT = "forfeit"
    ADJUDICATED = "adjudicated"
    BYE = "bye"


class AppealStatus(str, Enum):
    OPEN = "open"
    UPHELD = "upheld"
    REJECTED = "rejected"
    ORGANIZER_RULING = "organizer_ruling"
