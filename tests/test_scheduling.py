import pytest

from backend.database import Database
from backend.domain.rules import DomainError
from backend.seed import seed_demo_data
from backend.services.match_service import MatchService
from backend.services.scheduling_service import SchedulingService
from backend.services.registration_service import RegistrationService
from backend.services.tournament_service import TournamentService


@pytest.fixture
def schedule(tmp_path):
    db = Database(tmp_path / "schedule.db")
    seed_demo_data(db)
    games = {m["match_code"]: m for m in TournamentService(db).get_tournament_detail(1)["matches"]}
    return SchedulingService(db), games


def test_round_order_in_both_directions_and_adjacent_intervals(schedule):
    service, games = schedule
    slot = dict(court_id=None, referee_id=None, scheduled_start="2026-04-20 13:00", duration_minutes=40)
    semi = games["SF1"]["id"]
    conflicts = service.check_conflicts(semi, **slot)
    assert {c["conflicting_match_code"] for c in conflicts if c["conflict_type"] == "round_order"} == {"QF1", "QF2"}
    with pytest.raises(DomainError) as exc:
        service.assign_schedule(semi, 1, **slot)
    assert exc.value.code == "SCHEDULE_CONFLICT"

    slot["scheduled_start"] = "2026-04-20 14:40"
    service.assign_schedule(semi, 1, **slot)
    slot["scheduled_start"] = "2026-04-20 14:01"
    assert any(c["conflict_type"] == "round_order" for c in service.check_conflicts(games["QF2"]["id"], **slot))

    # Only ancestors on the same path matter, even when the middle round has no time slot.
    with service.db.transaction(write=True) as conn:
        conn.execute("UPDATE matches SET scheduled_start = NULL WHERE id = ?", (semi,))
    slot["scheduled_start"] = "2026-04-20 18:00"
    assert [c["conflicting_match_code"] for c in service.check_conflicts(games["QF2"]["id"], **slot)] == ["F"]


def test_newly_promoted_player_conflict_blocks_start_until_rescheduled(schedule):
    service, games = schedule
    tournament = TournamentService(service.db)
    matches = MatchService(service.db)
    org = {"role": "organizer", "id": 1}
    qf = games["QF2"]
    user = qf["side_a_team"]["members"][0]["user_id"]
    singles = tournament.create_tournament(1, name="单打冲突检查", entry_mode="singles")
    entries = RegistrationService(service.db)
    for athlete in (user, games["QF1"]["side_b_team"]["members"][0]["user_id"]):
        entries.register_singles(singles["id"], athlete)
    drawn = tournament.run_draw(singles["id"], 1)
    final = next(m for m in drawn["matches"] if m["match_code"] == "F")
    service.assign_schedule(final["id"], 1, court_id=None, referee_id=None, scheduled_start="2026-04-20 16:00")
    matches.adjudicate_dispute(qf["id"], org, score_a=21, score_b=17, ruling_note="核对记录")
    semi = games["SF1"]["id"]
    assert matches.get_match_detail(semi)["side_b_team_id"] == qf["side_a_team_id"]
    assert service.list_schedule_board()["active_conflicts"][0]["conflict_type"] == "athlete"
    with pytest.raises(DomainError) as exc:
        matches.start_match(semi, org)
    assert exc.value.code == "SCHEDULE_CONFLICT"
    assert matches.get_match_detail(semi)["status"] == "scheduled"
    service.assign_schedule(final["id"], 1, court_id=None, referee_id=None, scheduled_start="2026-04-20 19:00")
    assert matches.start_match(semi, org)["status"] == "in_progress"
