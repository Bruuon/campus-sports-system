from __future__ import annotations

from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.database import DEFAULT_DB_PATH, Database
from backend.domain.registration_time import default_deadline
from backend.domain.rules import DomainError
from backend.seed import seed_demo_data
from backend.services.appeal_service import AppealService
from backend.services.auth_service import AuthService
from backend.services.match_service import MatchService
from backend.services.registration_service import RegistrationService
from backend.services.scheduling_service import SchedulingService
from backend.services.tournament_service import TournamentService

FRONTEND_DIR = Path(__file__).resolve().parents[1] / "frontend"


# -------------------- Request Schemas --------------------
class LoginRequest(BaseModel):
    username: str
    password: str = "demo123"


class CreateTournamentRequest(BaseModel):
    name: str
    sport: str = "羽毛球"
    entry_mode: str = "doubles"
    format_type: str = "single_elimination"
    scoring_format: str = "single_game_21"
    max_teams: int = 8
    gender_rule: str = "any"
    allowed_colleges: list[str] = Field(default_factory=list)
    registration_deadline: str = Field(default_factory=default_deadline)
    description: str = ""


class SinglesRegisterRequest(BaseModel):
    team_name: str | None = None


class DoublesCreateRequest(BaseModel):
    partner_user_id: int
    team_name: str


class PartnerRespondRequest(BaseModel):
    accept: bool


class DrawRequest(BaseModel):
    random_seed: int | None = None


class ScheduleRequest(BaseModel):
    court_id: int | None = None
    referee_id: int | None = None
    scheduled_start: str
    duration_minutes: int = 40


class SubmitScoreRequest(BaseModel):
    score_a: int | None = None
    score_b: int | None = None
    game_scores: str = ""
    note: str = ""


class AdjudicateRequest(BaseModel):
    score_a: int | None = None
    score_b: int | None = None
    game_scores: str = ""
    ruling_note: str


class ForfeitRequest(BaseModel):
    forfeiting_side: str | None = None
    reason: str


class FileAppealRequest(BaseModel):
    reason: str
    requested_score_a: int | None = None
    requested_score_b: int | None = None


class ResolveAppealRequest(BaseModel):
    decision: str  # reject | uphold | record_ruling | void_and_reset_next
    resolution_note: str
    revised_score_a: int | None = None
    revised_score_b: int | None = None
    revised_game_scores: str = ""


def create_app(db_path: Path | str = DEFAULT_DB_PATH, seed_on_startup: bool = True) -> FastAPI:
    db = Database(db_path)
    if seed_on_startup:
        seed_demo_data(db)
    else:
        db.init_schema()

    auth_svc = AuthService(db)
    tournament_svc = TournamentService(db)
    registration_svc = RegistrationService(db)
    scheduling_svc = SchedulingService(db)
    match_svc = MatchService(db)
    appeal_svc = AppealService(db)

    app = FastAPI(title="校园体育赛事管理系统（羽毛球版）", version="1.0.0")
    app.state.db = db

    @app.exception_handler(DomainError)
    async def domain_error_handler(_request: Request, exc: DomainError):
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.message, "code": exc.code, "details": exc.details},
        )

    def get_optional_user(authorization: Annotated[str | None, Header()] = None) -> dict | None:
        if not authorization:
            return None
        token = authorization.replace("Bearer ", "").strip()
        return auth_svc.get_user_by_token(token)

    def require_user(user: dict | None = Depends(get_optional_user)) -> dict:
        if not user:
            raise HTTPException(status_code=401, detail="请先选择身份登录账号后再执行该操作。")
        return user

    def require_roles(*roles: str):
        def _checker(user: dict = Depends(require_user)) -> dict:
            if user["role"] not in roles:
                role_names = {"organizer": "组织者", "referee": "裁判", "athlete": "参赛选手", "spectator": "观众"}
                expected = "或".join(role_names.get(r, r) for r in roles)
                raise HTTPException(status_code=403, detail=f"权限不足：该操作仅限{expected}执行。")
            return user

        return _checker

    # -------------------- Auth & Users --------------------
    @app.get("/api/health")
    def health():
        return {"status": "ok", "db": str(db.db_path)}

    @app.get("/api/auth/accounts")
    def list_demo_accounts(role: str | None = None):
        return {"users": auth_svc.list_users(role)}

    @app.post("/api/auth/login")
    def login(payload: LoginRequest):
        return auth_svc.login(payload.username, payload.password)

    @app.post("/api/auth/logout")
    def logout(authorization: Annotated[str | None, Header()] = None):
        if authorization:
            auth_svc.logout(authorization.replace("Bearer ", "").strip())
        return {"ok": True}

    @app.get("/api/auth/me")
    def me(user: dict | None = Depends(get_optional_user)):
        return {"user": user}

    # -------------------- Dashboard & Tournaments --------------------
    @app.get("/api/dashboard")
    def dashboard():
        return tournament_svc.get_dashboard_overview()

    @app.get("/api/formats")
    def list_formats():
        return {"formats": tournament_svc.list_format_catalog(), "default_registration_deadline": default_deadline()}

    @app.get("/api/tournaments")
    def list_tournaments():
        return {"tournaments": tournament_svc.list_tournaments()}

    @app.post("/api/tournaments")
    def create_tournament(
        payload: CreateTournamentRequest,
        user: dict = Depends(require_roles("organizer")),
    ):
        return tournament_svc.create_tournament(
            user["id"],
            name=payload.name,
            sport=payload.sport,
            entry_mode=payload.entry_mode,
            format_type=payload.format_type,
            scoring_format=payload.scoring_format,
            max_teams=payload.max_teams,
            gender_rule=payload.gender_rule,
            allowed_colleges=payload.allowed_colleges,
            registration_deadline=payload.registration_deadline,
            description=payload.description,
        )

    @app.get("/api/tournaments/{tournament_id}")
    def get_tournament(tournament_id: int):
        return tournament_svc.get_tournament_detail(tournament_id)

    @app.post("/api/tournaments/{tournament_id}/draw")
    def draw_tournament(
        tournament_id: int,
        payload: DrawRequest | None = None,
        user: dict = Depends(require_roles("organizer")),
    ):
        seed = payload.random_seed if payload else None
        return tournament_svc.run_draw(tournament_id, user["id"], random_seed=seed)

    # -------------------- Registration & Teaming --------------------
    @app.post("/api/tournaments/{tournament_id}/register/singles")
    def register_singles(
        tournament_id: int,
        payload: SinglesRegisterRequest | None = None,
        user: dict = Depends(require_roles("athlete")),
    ):
        return registration_svc.register_singles(
            tournament_id, user["id"], team_name=payload.team_name if payload else None
        )

    @app.post("/api/tournaments/{tournament_id}/register/doubles")
    def register_doubles(
        tournament_id: int,
        payload: DoublesCreateRequest,
        user: dict = Depends(require_roles("athlete")),
    ):
        return registration_svc.create_doubles_team(
            tournament_id,
            captain_user_id=user["id"],
            partner_user_id=payload.partner_user_id,
            team_name=payload.team_name,
            auto_confirm=False,
        )

    @app.post("/api/teams/{team_id}/respond")
    def respond_invite(
        team_id: int,
        payload: PartnerRespondRequest,
        user: dict = Depends(require_roles("athlete")),
    ):
        return registration_svc.respond_partner_invite(team_id, user["id"], payload.accept)

    @app.post("/api/teams/{team_id}/withdraw")
    def withdraw_team(
        team_id: int,
        user: dict = Depends(require_roles("athlete", "organizer")),
    ):
        return registration_svc.withdraw_team(team_id, user)

    # -------------------- Scheduling & Conflicts --------------------
    @app.get("/api/scheduling")
    def scheduling_board(tournament_id: int | None = None):
        return scheduling_svc.list_schedule_board(tournament_id)

    @app.post("/api/matches/{match_id}/schedule/check")
    def check_schedule_conflicts(
        match_id: int,
        payload: ScheduleRequest,
        _user: dict = Depends(require_roles("organizer")),
    ):
        conflicts = scheduling_svc.check_conflicts(
            match_id,
            court_id=payload.court_id,
            referee_id=payload.referee_id,
            scheduled_start=payload.scheduled_start,
            duration_minutes=payload.duration_minutes,
        )
        return {"has_conflicts": len(conflicts) > 0, "conflicts": conflicts}

    @app.put("/api/matches/{match_id}/schedule")
    def assign_schedule(
        match_id: int,
        payload: ScheduleRequest,
        user: dict = Depends(require_roles("organizer")),
    ):
        return scheduling_svc.assign_schedule(
            match_id,
            user["id"],
            court_id=payload.court_id,
            referee_id=payload.referee_id,
            scheduled_start=payload.scheduled_start,
            duration_minutes=payload.duration_minutes,
        )

    # -------------------- Match Execution, Scoring, Disputes, Forfeit --------------------
    @app.get("/api/matches/{match_id}")
    def get_match(match_id: int):
        return match_svc.get_match_detail(match_id)

    @app.post("/api/matches/{match_id}/start")
    def start_match(
        match_id: int,
        user: dict = Depends(require_roles("referee", "organizer")),
    ):
        return match_svc.start_match(match_id, user)

    @app.post("/api/matches/{match_id}/scores")
    def submit_score(
        match_id: int,
        payload: SubmitScoreRequest,
        user: dict = Depends(require_roles("athlete")),
    ):
        return match_svc.submit_score(
            match_id,
            user,
            score_a=payload.score_a,
            score_b=payload.score_b,
            game_scores=payload.game_scores,
            note=payload.note,
        )

    @app.post("/api/matches/{match_id}/adjudicate")
    def adjudicate_match(
        match_id: int,
        payload: AdjudicateRequest,
        user: dict = Depends(require_roles("referee", "organizer")),
    ):
        return match_svc.adjudicate_dispute(
            match_id,
            user,
            score_a=payload.score_a,
            score_b=payload.score_b,
            game_scores=payload.game_scores,
            ruling_note=payload.ruling_note,
        )

    @app.post("/api/matches/{match_id}/forfeit")
    def forfeit_match(
        match_id: int,
        payload: ForfeitRequest,
        user: dict = Depends(require_roles("athlete", "referee", "organizer")),
    ):
        return match_svc.record_forfeit(
            match_id,
            user,
            forfeiting_side=payload.forfeiting_side,
            reason=payload.reason,
        )

    # -------------------- Appeals & Audit --------------------
    @app.get("/api/disputes-appeals")
    def disputes_and_appeals():
        return appeal_svc.list_disputes_and_appeals()

    @app.post("/api/matches/{match_id}/appeals")
    def file_appeal(
        match_id: int,
        payload: FileAppealRequest,
        user: dict = Depends(require_roles("athlete")),
    ):
        return appeal_svc.file_appeal(
            match_id,
            user,
            reason=payload.reason,
            requested_score_a=payload.requested_score_a,
            requested_score_b=payload.requested_score_b,
        )

    @app.post("/api/appeals/{appeal_id}/resolve")
    def resolve_appeal(
        appeal_id: int,
        payload: ResolveAppealRequest,
        user: dict = Depends(require_roles("referee", "organizer")),
    ):
        return appeal_svc.resolve_appeal(
            appeal_id,
            user,
            decision=payload.decision,
            resolution_note=payload.resolution_note,
            revised_score_a=payload.revised_score_a,
            revised_score_b=payload.revised_score_b,
            revised_game_scores=payload.revised_game_scores,
        )

    @app.post("/api/admin/reset-demo")
    def reset_demo(user: dict = Depends(require_roles("organizer"))):
        seed_demo_data(db, force_reset=True)
        return {"ok": True, "message": "已重置为初始校园羽毛球演示数据。"}

    # -------------------- Static Frontend --------------------
    if FRONTEND_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

        @app.get("/")
        def serve_index():
            return FileResponse(str(FRONTEND_DIR / "index.html"))

    return app


app = create_app()
