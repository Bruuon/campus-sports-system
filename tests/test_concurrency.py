from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from backend.database import Database
from backend.domain.rules import DomainError
from backend.seed import seed_demo_data
from backend.services.match_service import MatchService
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
