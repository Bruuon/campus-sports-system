from __future__ import annotations

from backend.database import Database
from backend.domain.enums import (
    EntryMode,
    FormatType,
    GenderRule,
    ScoringFormat,
)
from backend.domain.registration_time import default_deadline
from backend.services.auth_service import hash_password
from backend.services.match_service import MatchService
from backend.services.registration_service import RegistrationService
from backend.services.scheduling_service import SchedulingService
from backend.services.tournament_service import TournamentService


DEMO_PASSWORD = "demo123"


def seed_demo_data(db: Database, force_reset: bool = False) -> None:
    if force_reset and db.db_path.exists():
        db.db_path.unlink()
    db.init_schema()

    with db.transaction(write=True) as conn:
        existing_users = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()["cnt"]
        if existing_users > 0:
            return

        pwd = hash_password(DEMO_PASSWORD)
        users = [
            # Organizer
            ("org001", "林致远", "organizer", "T0001", "校体育委员会", "M"),
            # Referees
            ("ref001", "陈明哲", "referee", "R0001", "体育教学部", "M"),
            ("ref002", "周雅宁", "referee", "R0002", "羽协裁判组", "F"),
            ("ref003", "吴海涛", "referee", "R0003", "羽协裁判组", "M"),
            # Athletes (18 realistic campus players)
            ("stu01", "张宇航", "athlete", "20240101", "计算机学院", "M"),
            ("stu02", "李浩然", "athlete", "20240102", "计算机学院", "M"),
            ("stu03", "王思远", "athlete", "20240103", "软件学院", "M"),
            ("stu04", "赵子墨", "athlete", "20240104", "软件学院", "M"),
            ("stu05", "陆晨曦", "athlete", "20240105", "电子工程学院", "F"),
            ("stu06", "苏清禾", "athlete", "20240106", "电子工程学院", "F"),
            ("stu07", "顾明泽", "athlete", "20240107", "经济管理学院", "M"),
            ("stu08", "许景行", "athlete", "20240108", "经济管理学院", "M"),
            ("stu09", "林若初", "athlete", "20240109", "外国语学院", "F"),
            ("stu10", "沈知微", "athlete", "20240110", "外国语学院", "F"),
            ("stu11", "周奕辰", "athlete", "20240111", "计算机学院", "M"),
            ("stu12", "唐书瑶", "athlete", "20240112", "计算机学院", "F"),
            ("stu13", "何嘉树", "athlete", "20240113", "软件学院", "M"),
            ("stu14", "温书宁", "athlete", "20240114", "软件学院", "F"),
            ("stu15", "江临川", "athlete", "20240115", "自动化学院", "M"),
            ("stu16", "宋星河", "athlete", "20240116", "自动化学院", "M"),
            ("stu17", "白露微", "athlete", "20240117", "经济管理学院", "F"),
            ("stu18", "夏栀晴", "athlete", "20240118", "电子工程学院", "F"),
            # Spectator demo account
            ("guest01", "校园观众", "spectator", None, "全校师生", None),
        ]
        conn.executemany(
            """
            INSERT INTO users (username, display_name, role, student_id, college, gender, password_hash)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [(u[0], u[1], u[2], u[3], u[4], u[5], pwd) for u in users],
        )

        courts = [
            ("东区体育馆 1号场", "东区综合体育馆二层", "主赛事塑胶场地（带电子计分牌）"),
            ("东区体育馆 2号场", "东区综合体育馆二层", "标准塑胶羽球场地"),
            ("东区体育馆 3号场", "东区综合体育馆二层", "标准塑胶羽球场地"),
            ("东区体育馆 4号场", "东区综合体育馆二层", "标准塑胶羽球场地"),
        ]
        conn.executemany(
            "INSERT INTO courts (name, venue, surface_note) VALUES (?, ?, ?)",
            courts,
        )

    # Fetch user IDs for service-driven seeding (guarantees 100% domain invariant consistency!)
    with db.transaction() as conn:
        u_map = {r["username"]: r["id"] for r in conn.execute("SELECT id, username FROM users").fetchall()}
        c_map = {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM courts").fetchall()}

    t_svc = TournamentService(db)
    r_svc = RegistrationService(db)
    s_svc = SchedulingService(db)
    m_svc = MatchService(db)

    org_id = u_map["org001"]
    ref1 = {"id": u_map["ref001"], "role": "referee"}
    ref2 = {"id": u_map["ref002"], "role": "referee"}

    # ------------------------------------------------------------------
    # Tournament 1: 8-Team Badminton Doubles Open (In Progress, 7 Matches)
    # Showcases: Completed match, Famous 21:19 vs 21:19 Disputed match,
    #            Pending Confirmation match, Completed QF4 + Semi-final schedule
    # ------------------------------------------------------------------
    t1 = t_svc.create_tournament(
        org_id,
        name="2026 春季校园羽毛球双打公开赛",
        sport="羽毛球",
        entry_mode=EntryMode.DOUBLES.value,
        format_type=FormatType.SINGLE_ELIMINATION.value,
        scoring_format=ScoringFormat.SINGLE_GAME_21.value,
        max_teams=8,
        gender_rule=GenderRule.ANY.value,
        allowed_colleges=[],
        registration_deadline=default_deadline(),
        description="全校 8 支双打队单败淘汰赛（一局 21 分制），共 7 场决出校园冠军。涵盖完整抽签对阵、比分双端核对、争议裁决与晋级追踪。",
    )
    t1_id = t1["id"]

    doubles_pairs = [
        ("stu01", "stu02", "计科疾风队"),
        ("stu03", "stu04", "软院凌云队"),
        ("stu05", "stu06", "电信青羽队"),
        ("stu07", "stu08", "经管破浪队"),
        ("stu09", "stu10", "外院星驰队"),
        ("stu11", "stu12", "计科混锋队"),
        ("stu13", "stu14", "软院飞羽队"),
        ("stu15", "stu16", "自动长虹队"),
    ]
    for cap, par, name in doubles_pairs:
        r_svc.create_doubles_team(t1_id, u_map[cap], u_map[par], name, auto_confirm=True)

    # Deterministic seed so bracket slots are crisp and reproducible
    t1_drawn = t_svc.run_draw(t1_id, org_id, random_seed=42)
    # 公开赛使用固定历史赛程，报名与抽签完成后记录历史截止日期。
    with db.transaction(write=True) as conn:
        conn.execute("UPDATE tournaments SET registration_deadline = '2026-04-18 18:00' WHERE id = ?", (t1_id,))
    matches_by_code = {m["match_code"]: m for m in t1_drawn["matches"]}

    # Assign courts, referees & time slots cleanly
    schedule_plan = [
        ("QF1", "东区体育馆 1号场", "ref001", "2026-04-20 14:00", 40),
        ("QF2", "东区体育馆 2号场", "ref002", "2026-04-20 14:00", 40),
        ("QF3", "东区体育馆 3号场", "ref003", "2026-04-20 14:50", 40),
        ("QF4", "东区体育馆 4号场", "ref001", "2026-04-20 14:50", 40),
        ("SF1", "东区体育馆 1号场", "ref001", "2026-04-20 16:00", 45),
        ("SF2", "东区体育馆 2号场", "ref002", "2026-04-20 16:00", 45),
        ("F", "东区体育馆 1号场", "ref001", "2026-04-20 17:15", 50),
    ]
    for code, court_name, ref_u, start_str, dur in schedule_plan:
        s_svc.assign_schedule(
            matches_by_code[code]["id"],
            org_id,
            court_id=c_map[court_name],
            referee_id=u_map[ref_u],
            scheduled_start=start_str,
            duration_minutes=dur,
        )

    # Helper to find captain user_id of side A / side B
    def side_captain(match_obj: dict, side: str) -> dict:
        team = match_obj["side_a_team"] if side == "side_a" else match_obj["side_b_team"]
        return {"id": team["members"][0]["user_id"], "role": "athlete"}

    # QF1: Completed cleanly (21:16), winner advances to SF1 side A
    qf1 = matches_by_code["QF1"]
    m_svc.start_match(qf1["id"], ref1)
    m_svc.submit_score(qf1["id"], side_captain(qf1, "side_a"), score_a=21, score_b=16, note="甲方确认 21:16")
    m_svc.submit_score(qf1["id"], side_captain(qf1, "side_b"), score_a=21, score_b=16, note="乙方确认一致")

    # QF2: DISPUTED! Classic scenario: Side A reports 21:19 (A wins), Side B reports 19:21 (B claims 21:19 win!)
    qf2 = matches_by_code["QF2"]
    m_svc.start_match(qf2["id"], ref2)
    m_svc.submit_score(qf2["id"], side_captain(qf2, "side_a"), score_a=21, score_b=19, note="我方（甲方）21 比 19 险胜，最后一球压底线")
    m_svc.submit_score(qf2["id"], side_captain(qf2, "side_b"), score_a=19, score_b=21, note="最后一球出界，应为我方（乙方）21 比 19 获胜")

    # QF3: PENDING CONFIRMATION (Side A submitted 21:15, awaiting Side B)
    qf3 = matches_by_code["QF3"]
    m_svc.start_match(qf3["id"], {"id": u_map["ref003"], "role": "referee"})
    m_svc.submit_score(qf3["id"], side_captain(qf3, "side_a"), score_a=21, score_b=15, note="赛后即时录入，请对手确认")

    # QF4: Completed (18:21, Side B wins and advances to SF2 side B), ready for appeal testing too
    qf4 = matches_by_code["QF4"]
    m_svc.start_match(qf4["id"], ref1)
    m_svc.submit_score(qf4["id"], side_captain(qf4, "side_a"), score_a=18, score_b=21)
    m_svc.submit_score(qf4["id"], side_captain(qf4, "side_b"), score_a=18, score_b=21)

    # ------------------------------------------------------------------
    # Tournament 2: Women's Singles (Registration Open — 3/8 slots)
    # Showcases: Singles registration, Gender check, Duplicate check, Draw!
    # ------------------------------------------------------------------
    t2 = t_svc.create_tournament(
        org_id,
        name="校园羽毛球女子单打锦标赛",
        sport="羽毛球",
        entry_mode=EntryMode.SINGLES.value,
        format_type=FormatType.SINGLE_ELIMINATION.value,
        scoring_format=ScoringFormat.BEST_OF_3_21.value,
        max_teams=8,
        gender_rule=GenderRule.WOMEN.value,
        allowed_colleges=[],
        registration_deadline=default_deadline(),
        description="面向全校女生的单打淘汰赛（三局两胜 21 分制），支持个人直接报名与资格自动校验，满 2 人即可抽签。",
    )
    r_svc.register_singles(t2["id"], u_map["stu05"])
    r_svc.register_singles(t2["id"], u_map["stu09"])
    r_svc.register_singles(t2["id"], u_map["stu17"])

    # ------------------------------------------------------------------
    # Tournament 3: Mixed Doubles Challenge (Registration Open — Teaming)
    # Showcases: Mixed doubles (1M+1F), Partner Invite & Confirmation!
    # ------------------------------------------------------------------
    t3 = t_svc.create_tournament(
        org_id,
        name="学院杯混合双打挑战赛",
        sport="羽毛球",
        entry_mode=EntryMode.DOUBLES.value,
        format_type=FormatType.SINGLE_ELIMINATION.value,
        scoring_format=ScoringFormat.SINGLE_GAME_21.value,
        max_teams=4,
        gender_rule=GenderRule.MIXED.value,
        allowed_colleges=["计算机学院", "软件学院", "电子工程学院"],
        registration_deadline=default_deadline(days=14),
        description="限定计算机、软件、电子三院参与的混合双打邀请赛（须 1 男 1 女组队并由搭档确认），4 队单败淘汰。",
    )
    r_svc.create_doubles_team(t3["id"], u_map["stu11"], u_map["stu12"], "计科双星", auto_confirm=True)
    # One pending partner invitation ready to accept/decline when logged in as stu14 (温书宁)
    r_svc.create_doubles_team(t3["id"], u_map["stu13"], u_map["stu14"], "软院风羽", auto_confirm=False)
