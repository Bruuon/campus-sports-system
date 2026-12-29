import pytest

from backend.database import Database
from backend.domain.rules import DomainError
from backend.seed import seed_demo_data
from backend.services.appeal_service import AppealService
from backend.services.match_service import MatchService
from backend.services.tournament_service import TournamentService


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "appeals.db")
    seed_demo_data(database)
    return database


def player(team):
    return {"id": team["members"][0]["user_id"], "role": "athlete"}


@pytest.fixture
def doubles(db):
    tournament = TournamentService(db).get_tournament_detail(1)
    organizer = {"id": tournament["organizer_id"], "role": "organizer"}
    games = {m["match_code"]: m for m in tournament["matches"]}
    MatchService(db).adjudicate_dispute(
        games["QF2"]["id"], organizer, score_a=21, score_b=19, ruling_note="核对记录"
    )
    return organizer, games


def test_live_escalation_and_score_only_correction(db, doubles):
    organizer, games = doubles
    appeals, matches = AppealService(db), MatchService(db)
    qf = games["QF1"]
    referee = {"id": qf["referee_id"], "role": "referee"}
    filed = appeals.file_appeal(qf["id"], player(qf["side_b_team"]), reason="乙方实际得17分")
    assert filed["next_round_started"] is False
    appeal_id = filed["appeal_id"]
    semi = matches.start_match(games["SF1"]["id"], organizer)

    with pytest.raises(DomainError) as error:
        appeals.resolve_appeal(appeal_id, referee, decision="reject", resolution_note="尝试驳回")
    assert error.value.code == "ORGANIZER_REQUIRED"
    assert appeals.list_disputes_and_appeals()["appeals"][0]["next_round_started"] is True
    assert matches.get_match_detail(qf["id"])["appeals"][0]["next_round_started"] is True

    for decision, a, b, code in [
        ("uphold", 19, 21, "NEXT_ROUND_STARTED"),
        ("void_and_reset_next", 21, 17, "WINNER_UNCHANGED"),
    ]:
        with pytest.raises(DomainError) as error:
            appeals.resolve_appeal(
                appeal_id, organizer, decision=decision, resolution_note="复查",
                revised_score_a=a, revised_score_b=b,
            )
        assert error.value.code == code

    corrected = appeals.resolve_appeal(
        appeal_id, organizer, decision="uphold", resolution_note="核对记分表",
        revised_score_a=21, revised_score_b=17,
    )["match"]
    assert corrected["official_score_b"] == 17
    assert corrected["winner_team_id"] == qf["winner_team_id"]
    assert matches.get_match_detail(semi["id"]) == semi


def test_reset_invalidates_open_appeal_and_submissions(db, doubles):
    organizer, games = doubles
    appeals, matches = AppealService(db), MatchService(db)
    semi = matches.start_match(games["SF1"]["id"], organizer)
    for side in ("side_a_team", "side_b_team"):
        matches.submit_score(semi["id"], player(semi[side]), score_a=21, score_b=17)
    old_appeal = appeals.file_appeal(semi["id"], player(semi["side_b_team"]), reason="半决赛复核")
    qf = games["QF1"]
    upstream = appeals.file_appeal(qf["id"], player(qf["side_b_team"]), reason="四分之一决赛复核")
    appeals.resolve_appeal(
        upstream["appeal_id"], organizer, decision="void_and_reset_next", resolution_note="胜方录反",
        revised_score_a=16, revised_score_b=21,
    )
    with pytest.raises(DomainError) as error:
        appeals.resolve_appeal(old_appeal["appeal_id"], organizer, decision="reject", resolution_note="过期操作")
    assert error.value.code == "APPEAL_CLOSED"
    reset = matches.get_match_detail(semi["id"])
    assert reset["side_a_team_id"] == qf["side_b_team_id"]
    assert reset["status"] == "scheduled" and reset["winner_team_id"] is None
    assert reset["submissions"] == []
    assert reset["appeals"][0]["status"] == "organizer_ruling"
    assert reset["appeals"][0]["resolved_by_user_id"] == organizer["id"]
    assert "失效" in reset["appeals"][0]["resolution_note"]
    assert any(
        a["match_id"] == semi["id"] and a["action_type"] == "appeal_invalidated"
        for a in appeals.list_disputes_and_appeals()["audit_logs"]
    )


def test_bye_excluded_and_final_correction_updates_champion(db):
    tournaments, appeals, matches = TournamentService(db), AppealService(db), MatchService(db)
    singles = tournaments.get_tournament_detail(2)
    organizer = {"id": singles["organizer_id"], "role": "organizer"}
    games = tournaments.run_draw(singles["id"], organizer["id"], random_seed=11)["matches"]
    bye = next(m for m in games if m["result_type"] == "bye")
    with pytest.raises(DomainError) as error:
        appeals.file_appeal(bye["id"], player(bye["side_a_team"]), reason="轮空复核")
    assert error.value.code == "BYE_NOT_APPEALABLE"

    semi = next(m for m in games if m["status"] == "scheduled")
    matches.record_forfeit(semi["id"], organizer, forfeiting_side="side_b", reason="伤退")
    final = matches.record_forfeit(bye["next_match_id"], organizer, forfeiting_side="side_b", reason="缺席")
    appeal = appeals.file_appeal(final["id"], player(final["side_b_team"]), reason="弃权登记有误")
    with pytest.raises(DomainError) as error:
        appeals.resolve_appeal(
            appeal["appeal_id"], organizer, decision="void_and_reset_next", resolution_note="尝试重置",
            revised_game_scores="19-21, 18-21",
        )
    assert error.value.code == "NO_STARTED_ROUND"
    corrected = appeals.resolve_appeal(
        appeal["appeal_id"], organizer, decision="uphold", resolution_note="核实正式记录",
        revised_game_scores="19-21, 18-21",
    )["match"]
    assert corrected["official_game_scores"] == "19-21, 18-21"
    assert tournaments.get_tournament_detail(singles["id"])["champion_team_id"] == final["side_b_team_id"]
