from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.main import create_app


def auth_headers(client: TestClient, username: str, password: str = "demo123") -> dict[str, str]:
    res = client.post("/api/auth/login", json={"username": username, "password": password})
    assert res.status_code == 200, res.text
    token = res.json()["token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    db_file = tmp_path / "test_sports.db"
    app = create_app(db_path=db_file, seed_on_startup=True)
    return TestClient(app)


def test_rbac_and_extensible_format_guard(client: TestClient):
    # Spectator cannot create tournament
    r = client.post("/api/tournaments", json={"name": "未授权赛事"})
    assert r.status_code == 401

    # Athlete cannot create tournament
    ath = auth_headers(client, "stu01")
    r = client.post("/api/tournaments", json={"name": "选手建赛"}, headers=ath)
    assert r.status_code == 403

    # Organizer blocked cleanly on unimplemented Round Robin format (honest boundary)
    org = auth_headers(client, "org001")
    r = client.post(
        "/api/tournaments",
        json={"name": "循环赛测试", "format_type": "round_robin", "entry_mode": "singles", "max_teams": 4},
        headers=org,
    )
    assert r.status_code == 501
    assert r.json()["code"] == "FORMAT_NOT_IMPLEMENTED"


def test_singles_eligibility_and_duplicate_check(client: TestClient):
    # Tournament 2 in seed is Women's Singles (registration open, stu05/stu09/stu17 already registered)
    tournaments = client.get("/api/tournaments").json()["tournaments"]
    ws = next(t for t in tournaments if "女子单打" in t["name"])

    # Male athlete blocked
    male_hdr = auth_headers(client, "stu01")
    r = client.post(f"/api/tournaments/{ws['id']}/register/singles", json={}, headers=male_hdr)
    assert r.status_code == 400
    assert r.json()["code"] == "ELIGIBILITY_GENDER"

    # Female athlete registers successfully
    female_hdr = auth_headers(client, "stu06")
    r = client.post(f"/api/tournaments/{ws['id']}/register/singles", json={}, headers=female_hdr)
    assert r.status_code == 200
    assert r.json()["status"] == "confirmed"

    # Same female athlete cannot register twice
    r2 = client.post(f"/api/tournaments/{ws['id']}/register/singles", json={}, headers=female_hdr)
    assert r2.status_code == 409
    assert r2.json()["code"] == "DUPLICATE_REGISTRATION"


def test_doubles_teaming_mixed_college_and_partner_confirmation(client: TestClient):
    tournaments = client.get("/api/tournaments").json()["tournaments"]
    mixed = next(t for t in tournaments if "混合双打" in t["name"])
    accounts = {u["username"]: u for u in client.get("/api/auth/accounts?role=athlete").json()["users"]}

    # College restriction: stu07 (经济管理学院) is excluded from 计算机/软件/电子 mixed tournament
    stu07_hdr = auth_headers(client, "stu07")
    r = client.post(
        f"/api/tournaments/{mixed['id']}/register/doubles",
        json={"partner_user_id": accounts["stu05"]["id"], "team_name": "跨院测试"},
        headers=stu07_hdr,
    )
    assert r.status_code == 400
    assert r.json()["code"] == "ELIGIBILITY_COLLEGE"

    # Mixed gender check: stu01 (M, 计算机) + stu02 (M, 计算机) blocked
    stu01_hdr = auth_headers(client, "stu01")
    r = client.post(
        f"/api/tournaments/{mixed['id']}/register/doubles",
        json={"partner_user_id": accounts["stu02"]["id"], "team_name": "男双混入"},
        headers=stu01_hdr,
    )
    assert r.status_code == 400
    assert r.json()["code"] == "ELIGIBILITY_GENDER"

    # Self-pairing blocked
    r = client.post(
        f"/api/tournaments/{mixed['id']}/register/doubles",
        json={"partner_user_id": accounts["stu01"]["id"], "team_name": "自配队"},
        headers=stu01_hdr,
    )
    assert r.status_code == 400
    assert r.json()["code"] == "SELF_PAIRING"

    # Valid mixed pair: stu01 (M, 计算机) + stu05 (F, 电子) -> pending_partner
    r = client.post(
        f"/api/tournaments/{mixed['id']}/register/doubles",
        json={"partner_user_id": accounts["stu05"]["id"], "team_name": "计电联队"},
        headers=stu01_hdr,
    )
    assert r.status_code == 200
    team_id = r.json()["id"]
    assert r.json()["status"] == "pending_partner"

    # Duplicate check while pending_partner: stu05 cannot be invited to another team
    stu03_hdr = auth_headers(client, "stu03")
    r_dup = client.post(
        f"/api/tournaments/{mixed['id']}/register/doubles",
        json={"partner_user_id": accounts["stu05"]["id"], "team_name": "抢搭档队"},
        headers=stu03_hdr,
    )
    assert r_dup.status_code == 409
    assert r_dup.json()["code"] == "DUPLICATE_REGISTRATION"

    # Unrelated user cannot confirm invite
    r_forbid = client.post(f"/api/teams/{team_id}/respond", json={"accept": True}, headers=stu03_hdr)
    assert r_forbid.status_code == 403

    # Invited partner stu05 accepts -> confirmed!
    stu05_hdr = auth_headers(client, "stu05")
    r_ok = client.post(f"/api/teams/{team_id}/respond", json={"accept": True}, headers=stu05_hdr)
    assert r_ok.status_code == 200
    assert r_ok.json()["status"] == "confirmed"


def test_scheduling_court_referee_and_athlete_conflicts(client: TestClient):
    org = auth_headers(client, "org001")
    board = client.get("/api/scheduling").json()
    qf1 = next(m for m in board["matches"] if m["match_code"] == "QF1")
    qf3 = next(m for m in board["matches"] if m["match_code"] == "QF3")

    # QF1 is at 2026-04-20 14:00 (40 min) on court 1 with referee ref001.
    # Scheduling QF3 at 14:20 on the SAME court and SAME referee triggers BOTH conflicts!
    r = client.put(
        f"/api/matches/{qf3['id']}/schedule",
        json={
            "court_id": qf1["court_id"],
            "referee_id": qf1["referee_id"],
            "scheduled_start": "2026-04-20 14:20",
            "duration_minutes": 40,
        },
        headers=org,
    )
    assert r.status_code == 409
    types = {c["conflict_type"] for c in r.json()["details"]["conflicts"]}
    assert "court" in types
    assert "referee" in types

    # Cross-tournament athlete overlap check:
    # Draw Women's Singles (contains stu05, who is ALSO playing in Doubles Open QF!)
    tournaments = client.get("/api/tournaments").json()["tournaments"]
    ws = next(t for t in tournaments if "女子单打" in t["name"])
    ws_drawn = client.post(f"/api/tournaments/{ws['id']}/draw", json={"random_seed": 7}, headers=org).json()

    # Find the doubles match containing stu05 and the singles match containing stu05
    doubles_detail = client.get(f"/api/tournaments/{qf1['tournament_id']}").json()
    d_match = next(
        m
        for m in doubles_detail["matches"]
        if any(
            mem["username"] == "stu05"
            for side in (m["side_a_team"], m["side_b_team"])
            if side
            for mem in side["members"]
        )
    )
    s_match = next(
        m
        for m in ws_drawn["matches"]
        if any(
            mem["username"] == "stu05"
            for side in (m["side_a_team"], m["side_b_team"])
            if side
            for mem in side["members"]
        )
    )

    # Pick a free court & referee, but overlapping time with stu05's doubles match!
    r_ath = client.post(
        f"/api/matches/{s_match['id']}/schedule/check",
        json={
            "court_id": None,
            "referee_id": None,
            "scheduled_start": d_match["scheduled_start"],
            "duration_minutes": 30,
        },
        headers=org,
    )
    assert r_ath.status_code == 200
    assert r_ath.json()["has_conflicts"] is True
    assert any(c["conflict_type"] == "athlete" for c in r_ath.json()["conflicts"])


def test_dispute_21_19_adjudication_and_advancement(client: TestClient):
    tournaments = client.get("/api/tournaments").json()["tournaments"]
    doubles = next(t for t in tournaments if "双打公开赛" in t["name"])
    detail = client.get(f"/api/tournaments/{doubles['id']}").json()

    qf2 = next(m for m in detail["matches"] if m["match_code"] == "QF2")
    sf1 = next(m for m in detail["matches"] if m["match_code"] == "SF1")

    # Seeded QF2 is disputed (21:19 vs 19:21), both records preserved, SF1 side_b still TBD!
    assert qf2["status"] == "disputed"
    assert len(qf2["submissions"]) == 2
    assert sf1["side_b_team_id"] is None

    # Wrong referee (ref001) blocked from adjudicating QF2 assigned to ref002
    ref1 = auth_headers(client, "ref001")
    r_wrong = client.post(
        f"/api/matches/{qf2['id']}/adjudicate",
        json={"score_a": 21, "score_b": 19, "ruling_note": "越权裁决"},
        headers=ref1,
    )
    assert r_wrong.status_code == 403

    # Assigned referee ref002 adjudicates -> QF2 completed & Side A advances into SF1 side_b -> SF1 becomes scheduled!
    ref2 = auth_headers(client, "ref002")
    r_adj = client.post(
        f"/api/matches/{qf2['id']}/adjudicate",
        json={"score_a": 21, "score_b": 19, "ruling_note": "核对司线与记分牌，甲方 21:19 胜"},
        headers=ref2,
    )
    assert r_adj.status_code == 200
    assert r_adj.json()["status"] == "completed"
    assert r_adj.json()["winner_team_id"] == qf2["side_a_team_id"]

    sf1_after = client.get(f"/api/matches/{sf1['id']}").json()
    assert sf1_after["side_b_team_id"] == qf2["side_a_team_id"]
    assert sf1_after["status"] == "scheduled"


def test_forfeit_and_both_appeal_branches_and_champion_path(tmp_path: Path):
    db_file = tmp_path / "full_lifecycle.db"
    app = create_app(db_path=db_file, seed_on_startup=True)
    client = TestClient(app)

    org = auth_headers(client, "org001")
    ref1 = auth_headers(client, "ref001")
    ref2 = auth_headers(client, "ref002")

    tournaments = client.get("/api/tournaments").json()["tournaments"]
    doubles = next(t for t in tournaments if "双打公开赛" in t["name"])
    detail = client.get(f"/api/tournaments/{doubles['id']}").json()
    by_code = {m["match_code"]: m for m in detail["matches"]}

    # 1. Appeal Branch A (next round NOT started): QF4 is completed (Side B won), SF2 is pending_players (not started)
    qf4 = by_code["QF4"]
    qf4_side_a_user = qf4["side_a_team"]["members"][0]["username"]
    r_app = client.post(
        f"/api/matches/{qf4['id']}/appeals",
        json={"reason": "记分牌误记第 18 分，应为甲方 21:19 胜"},
        headers=auth_headers(client, qf4_side_a_user),
    )
    assert r_app.status_code == 200
    assert r_app.json()["next_round_started"] is False
    appeal1_id = r_app.json()["appeal_id"]

    # Referee upholds appeal -> updates QF4 winner to Side A AND replaces SF2 side_b automatically!
    r_res = client.post(
        f"/api/appeals/{appeal1_id}/resolve",
        json={"decision": "uphold", "revised_score_a": 21, "revised_score_b": 19, "resolution_note": "复查录像确认改判"},
        headers=ref1,
    )
    assert r_res.status_code == 200
    sf2_after = client.get(f"/api/matches/{by_code['SF2']['id']}").json()
    assert sf2_after["side_b_team_id"] == qf4["side_a_team_id"]

    # 2. Forfeit on QF3: Side B athlete forfeits -> Side A advances to SF2 side_a -> SF2 becomes scheduled
    qf3 = by_code["QF3"]
    wrong_ref = client.post(
        f"/api/matches/{qf3['id']}/forfeit",
        json={"forfeiting_side": "side_b", "reason": "非当值裁判登记"},
        headers=ref1,
    )
    assert wrong_ref.status_code == 403
    qf3_side_b_user = qf3["side_b_team"]["members"][0]["username"]
    r_forf = client.post(
        f"/api/matches/{qf3['id']}/forfeit",
        json={"reason": "热身拉伤主动弃权"},
        headers=auth_headers(client, qf3_side_b_user),
    )
    assert r_forf.status_code == 200
    assert r_forf.json()["result_type"] == "forfeit"
    assert r_forf.json()["official_score_a"] is None and r_forf.json()["official_score_b"] is None
    assert r_forf.json()["official_game_scores"] == "W/O"
    assert r_forf.json()["winner_team_id"] == qf3["side_a_team_id"]

    # 3. Appeal Branch B (next round ALREADY started):
    # Adjudicate QF2 so SF1 becomes scheduled, then START SF1!
    qf2 = by_code["QF2"]
    client.post(
        f"/api/matches/{qf2['id']}/adjudicate",
        json={"score_a": 21, "score_b": 19, "ruling_note": "确认甲方胜"},
        headers=ref2,
    )
    sf1_id = by_code["SF1"]["id"]
    assert client.post(f"/api/matches/{sf1_id}/start", json={}, headers=ref1).status_code == 200

    # Now file appeal on QF1 whose next match SF1 is ALREADY in_progress!
    qf1 = by_code["QF1"]
    qf1_side_b_user = qf1["side_b_team"]["members"][0]["username"]
    r_app2 = client.post(
        f"/api/matches/{qf1['id']}/appeals",
        json={"reason": "赛后发现记分争议"},
        headers=auth_headers(client, qf1_side_b_user),
    )
    assert r_app2.status_code == 200
    assert r_app2.json()["next_round_started"] is True
    appeal2_id = r_app2.json()["appeal_id"]

    # Referee blocked from resolving when next round has started!
    r_ref_blocked = client.post(
        f"/api/appeals/{appeal2_id}/resolve",
        json={"decision": "reject", "resolution_note": "裁判尝试驳回"},
        headers=ref1,
    )
    assert r_ref_blocked.status_code == 403
    assert r_ref_blocked.json()["code"] == "ORGANIZER_REQUIRED"

    # Organizer resolves via record_ruling (keeps started SF1 intact & persists audit log)
    r_org_ok = client.post(
        f"/api/appeals/{appeal2_id}/resolve",
        json={"decision": "record_ruling", "resolution_note": "半决赛已开赛，维持当前晋级格局并记录核查意见"},
        headers=org,
    )
    assert r_org_ok.status_code == 200

    # 4. Complete SF1, SF2, and Final -> Champion crowned & path tracked
    def complete_via_both_sides(mid: int, sa: int, sb: int):
        m = client.get(f"/api/matches/{mid}").json()
        ua = m["side_a_team"]["members"][0]["username"]
        ub = m["side_b_team"]["members"][0]["username"]
        assert client.post(f"/api/matches/{mid}/scores", json={"score_a": sa, "score_b": sb}, headers=auth_headers(client, ua)).status_code == 200
        res = client.post(f"/api/matches/{mid}/scores", json={"score_a": sa, "score_b": sb}, headers=auth_headers(client, ub))
        assert res.status_code == 200
        assert res.json()["status"] == "completed"

    complete_via_both_sides(sf1_id, 21, 17)
    sf2_id = by_code["SF2"]["id"]
    client.post(f"/api/matches/{sf2_id}/start", json={}, headers=ref2)
    complete_via_both_sides(sf2_id, 18, 21)

    final_id = by_code["F"]["id"]
    client.post(f"/api/matches/{final_id}/start", json={}, headers=ref1)
    complete_via_both_sides(final_id, 21, 18)

    final_detail = client.get(f"/api/tournaments/{doubles['id']}").json()
    assert final_detail["status"] == "completed"
    assert final_detail["champion_team_id"] is not None
    assert len(final_detail["champion_path_match_ids"]) == 3

    # 5. Persistence check: spin up a brand new app instance pointing at the same SQLite DB
    app_reloaded = create_app(db_path=db_file, seed_on_startup=False)
    client2 = TestClient(app_reloaded)
    reloaded_detail = client2.get(f"/api/tournaments/{doubles['id']}").json()
    assert reloaded_detail["status"] == "completed"
    assert reloaded_detail["champion_team_id"] == final_detail["champion_team_id"]


def test_badminton_score_validation_and_bye_draw_and_organizer_reset(client: TestClient):
    from backend.domain.rules import BadmintonScoreValidator, DomainError

    # Valid single game & deuce
    assert BadmintonScoreValidator.validate_submission("single_game_21", 21, 19).winner_side == "side_a"
    assert BadmintonScoreValidator.validate_submission("single_game_21", 29, 30).winner_side == "side_b"

    # Illegal badminton scores
    for bad_a, bad_b in [(20, 19), (21, 21), (22, 21), (30, 27), (31, 29)]:
        with pytest.raises(DomainError):
            BadmintonScoreValidator.validate_submission("single_game_21", bad_a, bad_b)

    # Valid & illegal Best-of-3
    bo3 = BadmintonScoreValidator.validate_submission("best_of_3_21", None, None, "21-18, 19-21, 21-16")
    assert (bo3.score_a, bo3.score_b, bo3.winner_side) == (2, 1, "side_a")
    with pytest.raises(DomainError):
        BadmintonScoreValidator.validate_submission("best_of_3_21", None, None, "21-15, 21-14, 21-10")

    # 3 confirmed athletes in Women's Singles -> Draw into 4-slot bracket -> 1 first-round bye auto-advances to Final!
    org = auth_headers(client, "org001")
    tournaments = client.get("/api/tournaments").json()["tournaments"]
    ws = next(t for t in tournaments if "女子单打" in t["name"])
    drawn = client.post(f"/api/tournaments/{ws['id']}/draw", json={"random_seed": 11}, headers=org).json()
    assert len(drawn["matches"]) == 3
    bye_matches = [m for m in drawn["matches"] if m["result_type"] == "bye"]
    assert len(bye_matches) == 1
    final_m = next(m for m in drawn["matches"] if m["match_code"] == "F")
    assert final_m["side_a_team_id"] == bye_matches[0]["winner_team_id"] or final_m["side_b_team_id"] == bye_matches[0]["winner_team_id"]

    # Organizer appeal decision: void_and_reset_next when next round already started
    doubles = next(t for t in tournaments if "双打公开赛" in t["name"])
    d_detail = client.get(f"/api/tournaments/{doubles['id']}").json()
    by_code = {m["match_code"]: m for m in d_detail["matches"]}
    ref1 = auth_headers(client, "ref001")
    ref2 = auth_headers(client, "ref002")

    # Adjudicate QF2 so SF1 can start
    client.post(
        f"/api/matches/{by_code['QF2']['id']}/adjudicate",
        json={"score_a": 21, "score_b": 19, "ruling_note": "先定甲方胜"},
        headers=ref2,
    )
    assert client.post(f"/api/matches/{by_code['SF1']['id']}/start", json={}, headers=ref1).status_code == 200

    # Appeal QF1 while SF1 is in_progress -> Organizer chooses void_and_reset_next flipping winner to Side B
    qf1 = by_code["QF1"]
    app_res = client.post(
        f"/api/matches/{qf1['id']}/appeals",
        json={"reason": "计分员错记关键两分，申请复核重赛"},
        headers=auth_headers(client, qf1["side_b_team"]["members"][0]["username"]),
    )
    assert app_res.status_code == 200
    assert app_res.json()["next_round_started"] is True

    reset_res = client.post(
        f"/api/appeals/{app_res.json()['appeal_id']}/resolve",
        json={
            "decision": "void_and_reset_next",
            "revised_score_a": 19,
            "revised_score_b": 21,
            "resolution_note": "录像确证计分失误，组织者决定改判并重置半决赛 SF1",
        },
        headers=org,
    )
    assert reset_res.status_code == 200
    sf1_reset = client.get(f"/api/matches/{by_code['SF1']['id']}").json()
    assert sf1_reset["side_a_team_id"] == qf1["side_b_team_id"]
    assert sf1_reset["status"] == "scheduled"


def test_match_start_and_best_of_three_dispute(client: TestClient):
    org = auth_headers(client, "org001")
    drawn = client.post("/api/tournaments/2/draw", json={"random_seed": 11}, headers=org).json()
    semi = next(m for m in drawn["matches"] if m["status"] == "scheduled")
    a = auth_headers(client, semi["side_a_team"]["members"][0]["username"])
    b = auth_headers(client, semi["side_b_team"]["members"][0]["username"])
    url = f"/api/matches/{semi['id']}"
    score = {"game_scores": "21-17, 21-19"}

    early = client.post(f"{url}/scores", json=score, headers=a)
    assert early.json()["code"] == "INVALID_STATE"
    assert client.get(url).json()["submissions"] == []
    assert client.post(f"{url}/start", headers=org).status_code == 200
    totals = {"score_a": 2, "score_b": 0}
    assert client.post(f"{url}/scores", json=totals, headers=a).status_code == 400
    assert client.post(f"{url}/scores", json=score, headers=a).status_code == 200
    other = {"game_scores": "21-17, 21-18"}
    disputed = client.post(f"{url}/scores", json=other, headers=b).json()
    assert disputed["status"] == "disputed"
    assert [s["game_scores"] for s in disputed["submissions"]] == [score["game_scores"], other["game_scores"]]
    assert client.get(f"/api/matches/{semi['next_match_id']}").json()["status"] == "pending_players"

    for payload, status in [(totals, 400), (other, 200)]:
        result = client.post(f"{url}/adjudicate", json={**payload, "ruling_note": "核对逐局记录"}, headers=org)
        assert result.status_code == status
    assert result.json()["official_game_scores"] == other["game_scores"]
    assert result.json()["winner_team_id"] == semi["side_a_team_id"]
