from datetime import datetime, timezone

import pytest

from backend.database import Database
from backend.domain import registration_time
from backend.domain.rules import DomainError
from backend.seed import seed_demo_data
from backend.services.registration_service import RegistrationService
from backend.services.tournament_service import TournamentService


@pytest.fixture
def registrations(tmp_path):
    db = Database(tmp_path / "registration.db")
    seed_demo_data(db)
    with db.transaction() as conn:
        users = dict(conn.execute("SELECT username, id FROM users"))
    return RegistrationService(db), TournamentService(db), users


def test_deadline_uses_beijing_time_and_closes_at_cutoff(monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2030, 4, 1, 16, 5, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr(registration_time, "datetime", Clock)
    assert registration_time.default_deadline() == "2030-04-09 00:05"
    assert registration_time.registration_closed("2030-04-02 00:05")
    assert not registration_time.registration_closed("2030-04-02 00:06")
    assert registration_time.normalize_deadline("2030-04-02T00:05") == "2030-04-02 00:05"
    with pytest.raises(DomainError):
        registration_time.normalize_deadline("2030-02-30 18:00")


def test_deadline_blocks_entries_and_acceptance_but_allows_withdrawal(registrations):
    service, tournaments, users = registrations
    with pytest.raises(DomainError) as err:
        tournaments.create_tournament(users["org001"], name="截止时间无效", registration_deadline="2000-01-01 00:00")
    assert err.value.code == "INVALID_REGISTRATION_DEADLINE"

    singles = service.register_singles(2, users["stu06"])
    invite = service.create_doubles_team(3, users["stu01"], users["stu05"], "晨羽")
    with service.db.transaction(write=True) as conn:
        conn.execute("UPDATE tournaments SET registration_deadline = ? WHERE status = 'registration'",
                     (registration_time.default_deadline(days=0),))

    for action in (
        lambda: service.register_singles(2, users["stu10"]),
        lambda: service.create_doubles_team(3, users["stu02"], users["stu18"], "朝阳"),
        lambda: service.respond_partner_invite(invite["id"], users["stu05"], True),
    ):
        with pytest.raises(DomainError) as err:
            action()
        assert err.value.code == "REGISTRATION_CLOSED"

    assert service.respond_partner_invite(invite["id"], users["stu05"], False)["status"] == "withdrawn"
    actor = {"role": "athlete", "id": users["stu06"]}
    assert service.withdraw_team(singles["id"], actor)["status"] == "withdrawn"
    assert tournaments.get_tournament_detail(2)["registration_closed"]
    assert tournaments.run_draw(2, users["org001"])["matches"]


def test_withdrawn_name_is_reusable_but_active_name_is_unique(registrations):
    service, tournaments, users = registrations
    original = service.register_singles(2, users["stu06"])
    service.withdraw_team(original["id"], {"role": "athlete", "id": users["stu06"]})
    retry = service.register_singles(2, users["stu06"])
    assert retry["name"] == original["name"]
    teams = {t["id"]: t for t in tournaments.get_tournament_detail(2)["teams"]}
    assert teams[original["id"]]["status"] == "withdrawn"
    assert teams[retry["id"]]["status"] == "confirmed"
    with pytest.raises(DomainError) as err:
        service.register_singles(2, users["stu10"], team_name=retry["name"])
    assert err.value.code == "DUPLICATE_TEAM_NAME"


def test_draw_closes_pending_invitations(registrations):
    service, tournaments, users = registrations
    service.create_doubles_team(3, users["stu01"], users["stu05"], "双羽", auto_confirm=True)
    drawn = tournaments.run_draw(3, users["org001"])
    assert drawn["pending_teams_count"] == 0
    invite = next(t for t in drawn["teams"] if t["name"] == "软院风羽")
    assert invite["status"] == "withdrawn"
    with pytest.raises(DomainError):
        service.respond_partner_invite(invite["id"], users["stu14"], True)
