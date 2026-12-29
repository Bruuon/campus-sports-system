from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from backend.database import Database
from backend.domain.rules import DomainError
from backend.seed import seed_demo_data
from backend.services.appeal_service import AppealService
from backend.services.match_service import MatchService
from backend.services.registration_service import RegistrationService
from backend.services.scheduling_service import SchedulingService
from backend.services.tournament_service import TournamentService


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "race.db")
    seed_demo_data(database)
    return database


def race(operation):
    gate = Barrier(2)

    def run(index):
        gate.wait(timeout=5)
        try:
            operation(index)
        except DomainError as exc:
            return exc.code
        return "ok"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(run, (0, 1)))
    assert results.count("ok") == 1
    return next(result for result in results if result != "ok")


def test_doubles_teammates_can_submit_only_once(db):
    matches = MatchService(db)
    qf = next(m for m in TournamentService(db).get_tournament_detail(1)["matches"] if m["match_code"] == "QF3")
    teammates = qf["side_b_team"]["members"]

    def submit(i):
        user = {"id": teammates[i]["user_id"], "role": "athlete"}
        a, b = [(21, 15), (15, 21)][i]
        matches.submit_score(qf["id"], user, score_a=a, score_b=b)

    assert race(submit) in ("DUPLICATE_SUBMISSION", "INVALID_STATE")
    result = matches.get_match_detail(qf["id"])
    semi = matches.get_match_detail(qf["next_match_id"])
    assert sorted(s["submitted_side"] for s in result["submissions"]) == ["side_a", "side_b"]
    submitted = next(s for s in result["submissions"] if s["submitted_side"] == "side_b")
    if submitted["score_a"] == 21:
        assert result["status"] == "completed"
        assert semi["side_a_team_id"] == result["winner_team_id"] == qf["side_a_team_id"]
    else:
        assert result["status"] == "disputed"
        assert result["winner_team_id"] is None and semi["side_a_team_id"] is None
        assert semi["status"] == "pending_players"


def test_last_registration_slot_has_one_owner(db):
    entries = RegistrationService(db)
    tournaments = TournamentService(db)
    with db.transaction() as conn:
        users = dict(conn.execute("SELECT username, id FROM users"))
    event = tournaments.create_tournament(users["org001"], name="单打测试", entry_mode="singles", max_teams=4)
    for name in ("stu01", "stu02", "stu03"):
        entries.register_singles(event["id"], users[name])
    candidates = [users["stu04"], users["stu05"]]
    assert race(lambda i: entries.register_singles(event["id"], candidates[i])) == "TOURNAMENT_FULL"
    assert tournaments.get_tournament_detail(event["id"])["confirmed_teams_count"] == 4


def test_same_match_has_one_open_appeal(db):
    appeals = AppealService(db)
    qf = next(m for m in TournamentService(db).get_tournament_detail(1)["matches"] if m["match_code"] == "QF1")

    def submit(i):
        player = qf["side_b_team"]["members"][i]
        appeals.file_appeal(qf["id"], {"id": player["user_id"], "role": "athlete"}, reason="请复核计分")

    assert race(submit) == "DUPLICATE_APPEAL"
    assert len(appeals.list_disputes_and_appeals()["appeals"]) == 1


def test_only_one_match_can_reserve_same_court_and_referee(db):
    schedule = SchedulingService(db)
    games = {m["match_code"]: m for m in schedule.list_schedule_board()["matches"]}
    slot = dict(court_id=games["SF1"]["court_id"], referee_id=games["SF1"]["referee_id"],
                scheduled_start="2026-04-20 15:45", duration_minutes=40)

    def reserve(i):
        schedule.assign_schedule(games[("SF1", "SF2")[i]]["id"], 1, **slot)

    assert race(reserve) == "SCHEDULE_CONFLICT"
    assert not schedule.list_schedule_board()["active_conflicts"]
