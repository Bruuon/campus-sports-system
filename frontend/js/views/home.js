import {
  api,
  esc,
  statusPill,
  ENTRY_MODE_LABEL,
  GENDER_RULE_LABEL,
  SCORING_LABEL,
} from "../api.js";

export async function renderHome(root, ctx) {
  const data = await api.get("/api/dashboard");
  const { stats, tournaments, attention_queue: queue } = data;
  ctx.updateAlertBadge((stats.disputed_matches || 0) + (stats.open_appeals || 0));

  const mainTournament = tournaments.find((t) => t.status === "in_progress") || tournaments[0];

  const tournamentCards = tournaments
    .map((t) => {
      const awaitingDraw = t.status === "registration" && t.registration_closed;
      const pct =
        t.status === "registration"
          ? Math.round((t.confirmed_teams_count / t.max_teams) * 100)
          : t.total_matches
          ? Math.round((t.completed_matches / t.total_matches) * 100)
          : 0;
      const progressText =
        t.status === "registration"
          ? `已确认报名 ${t.confirmed_teams_count} / ${t.max_teams} 席${!awaitingDraw && t.pending_teams_count ? `（${t.pending_teams_count} 队待搭档确认）` : ""}`
          : `赛程进度 ${t.completed_matches} / ${t.total_matches} 场${t.disputed_matches ? ` · ${t.disputed_matches} 场争议待裁` : ""}`;

      return `
        <article class="tournament-card">
          <div>
            <div class="card-header" style="margin-bottom:8px;">
              <h3 class="card-title">${esc(t.name)}</h3>
              ${statusPill(awaitingDraw ? "ready_for_draw" : t.status)}
            </div>
            <div class="tournament-meta">
              <span class="meta-chip">${esc(t.sport)}</span>
              <span class="meta-chip">${esc(ENTRY_MODE_LABEL[t.entry_mode])}</span>
              <span class="meta-chip">${esc(GENDER_RULE_LABEL[t.gender_rule])}</span>
              <span class="meta-chip">${esc(SCORING_LABEL[t.scoring_format])}</span>
            </div>
            <p class="secondary" style="font-size:13px; margin:10px 0 0;">${esc(t.description)}</p>
          </div>

          <div>
            <div style="display:flex; justify-content:space-between; font-size:12px;" class="muted tabular">
              <span>${esc(progressText)}</span>
              <span>${pct}%</span>
            </div>
            <div class="progress-track"><div class="progress-fill" style="width:${pct}%"></div></div>
            <div style="display:flex; gap:8px; margin-top:14px;">
              ${
                !t.registration_closed
                  ? `<button class="btn btn-primary btn-sm" data-goto-tournament="${t.id}" data-view="tournaments">前往报名 / 组队</button>`
                  : `<button class="btn btn-dark btn-sm" data-goto-tournament="${t.id}" data-view="bracket">查看对阵图</button>`
              }
              <button class="btn btn-secondary btn-sm" data-goto-tournament="${t.id}" data-view="tournaments">赛事详情</button>
            </div>
          </div>
        </article>
      `;
    })
    .join("");

  const queueHtml = queue.length
    ? queue
        .map((q) => {
          const cls =
            q.status === "disputed"
              ? "is-disputed"
              : q.status === "appealed"
              ? "is-appealed"
              : q.status === "pending_confirmation"
              ? "is-pending"
              : "";
          return `
            <div class="queue-item ${cls}" data-open-match="${q.id}">
              <div>
                <div style="font-weight:700; font-size:13.5px;">
                  <span class="tabular">${esc(q.match_code)}</span> · ${esc(q.side_a_name || "待定")} vs ${esc(q.side_b_name || "待定")}
                </div>
                <div class="muted" style="font-size:12px; margin-top:2px;">
                  ${esc(q.tournament_name)} · ${esc(q.court_name || "待排场地")} · 裁判 ${esc(q.referee_name || "待定")}
                </div>
              </div>
              <div style="display:flex; align-items:center; gap:8px;">
                ${statusPill(q.status)}
                <span class="muted" style="font-size:12px;">处理 →</span>
              </div>
            </div>
          `;
        })
        .join("")
    : `<div class="alert alert-success" style="margin:0;">当前没有积压的争议或待确认比赛。</div>`;

  root.innerHTML = `
    <section class="hero-court">
      <svg class="hero-court-lines" viewBox="0 0 1440 420" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
        <!-- Architectural Badminton Court Linework -->
        <g stroke="rgba(200,241,53,0.14)" stroke-width="1.5" fill="none">
          <rect x="64" y="34" width="1312" height="352" />
          <line x1="120" y1="34" x2="120" y2="386" />
          <line x1="1320" y1="34" x2="1320" y2="386" />
          <line x1="64" y1="74" x2="1376" y2="74" />
          <line x1="64" y1="346" x2="1376" y2="346" />
          <line x1="720" y1="34" x2="720" y2="386" stroke-dasharray="6 6" stroke="rgba(200,241,53,0.32)" />
          <line x1="530" y1="34" x2="530" y2="386" />
          <line x1="910" y1="34" x2="910" y2="386" />
          <line x1="64" y1="210" x2="530" y2="210" />
          <line x1="910" y1="210" x2="1376" y2="210" />
        </g>
        <!-- Kinetic Shuttlecock Arc -->
        <path d="M 880 310 Q 1080 55 1350 145" fill="none" stroke="rgba(200,241,53,0.42)" stroke-width="2" stroke-dasharray="5 7"/>
        <circle cx="1350" cy="145" r="5" fill="#C8F135"/>
      </svg>

      <div class="hero-inner">
        <div>
          <div class="hero-kicker">
            <span class="hero-pulse-dot"></span>
            <span>2026 春季校园羽毛球赛务中心</span>
          </div>
          <h1 class="hero-title">
            从报名组队到冠军诞生，<br /><em>每一球</em>都有迹可循
          </h1>
          <p class="hero-lead">
            面向组织者、参赛选手、裁判与校园观众的羽毛球赛事运行平台。打通单打报名与双打组队、资格与重复报名核验、抽签对阵、场地裁判排班防冲突、双端比分确认、争议裁决与申诉复核。
          </p>
          <div class="hero-actions">
            <button class="btn btn-volt" id="hero-open-bracket" type="button">查看实时对阵图 →</button>
            <button class="btn btn-court-outline" data-nav-go="tournaments" type="button">赛事报名 / 双打组队</button>
            <button class="btn btn-court-outline" data-nav-go="scheduling" type="button">场地与裁判排班</button>
            <button class="btn btn-court-outline" data-nav-go="disputes" type="button">争议与申诉台</button>
          </div>
        </div>

        <aside class="hero-scoreboard" aria-label="实时赛务指标">
          <div class="hero-scoreboard-head">
            <span>LIVE MATCH BOARD</span>
            <strong>实时赛务概览</strong>
          </div>
          <div class="hero-kpi-grid">
            <div class="hero-kpi">
              <div class="kpi-value tabular">${stats.active_tournaments} <span style="font-size:14px; font-weight:500; opacity:.7">/ ${stats.total_tournaments}</span></div>
              <div class="kpi-label">进行中 / 全部赛事</div>
            </div>
            <div class="hero-kpi">
              <div class="kpi-value accent-volt tabular">${stats.completed_matches} <span style="font-size:14px; font-weight:500; opacity:.7">/ ${stats.total_matches}</span></div>
              <div class="kpi-label">已完赛场次</div>
            </div>
            <div class="hero-kpi">
              <div class="kpi-value accent-warn tabular">${stats.disputed_matches + stats.open_appeals}</div>
              <div class="kpi-label">待裁决争议与申诉</div>
            </div>
            <div class="hero-kpi">
              <div class="kpi-value tabular">${stats.pending_confirm_matches}</div>
              <div class="kpi-label">待对方确认比分</div>
            </div>
          </div>
        </aside>
      </div>
    </section>

    <div class="page-shell">
      <div class="section-header" style="margin-top:4px;">
        <h2>当前校园赛事</h2>
        <a href="#tournaments" class="link-more">管理全部赛事与报名 →</a>
      </div>
      <div class="grid-3">${tournamentCards}</div>

      <div class="grid-main-aside" style="margin-top:26px;">
        <div>
          <div class="section-header" style="margin-top:0;">
            <h2>当前需关注场次（点击直接查看或处理）</h2>
            <a href="#disputes" class="link-more">进入争议与申诉中心 →</a>
          </div>
          <div class="queue-list">${queueHtml}</div>
        </div>

        <div>
          <div class="section-header" style="margin-top:0;">
            <h2>赛制扩展架构说明</h2>
          </div>
          <div class="card">
            <p style="margin-top:0; font-size:13px;" class="secondary">
              系统将<strong>赛制排程规则</strong>与<strong>成绩确认及裁决流程</strong>解耦设计。以下为当前赛制支持状态：
            </p>
            <div style="display:flex; flex-direction:column; gap:8px;">
              ${data.formats
                .map(
                  (f) => `
                <div style="padding:9px 11px; border:1px solid var(--border); border-radius:8px; background:${f.is_implemented ? "#eff9f3" : "var(--surface-subtle)"};">
                  <div style="display:flex; justify-content:space-between; align-items:center; gap:8px;">
                    <strong style="font-size:13px;">${esc(f.display_name)}</strong>
                    <span class="status-pill ${f.is_implemented ? "st-confirmed" : "st-pending_players"}">${f.is_implemented ? "已实现" : "预留接口·未开放"}</span>
                  </div>
                  <div class="muted" style="font-size:12px; margin-top:3px;">${esc(f.description)}</div>
                </div>
              `
                )
                .join("")}
            </div>
          </div>
        </div>
      </div>

      <div class="section-header">
        <h2>按角色快速体验完整业务流程</h2>
      </div>
      <div class="role-guide-grid">
        <div class="role-guide-card">
          <div>
            <span class="role-pill role-organizer">组织者</span>
            <h3 style="margin-top:8px;">林致远（赛事主管）</h3>
            <p>创建新赛事、抽签生成对阵表、安排场地与裁判并检测冲突、裁决下一轮已开赛的申诉。</p>
          </div>
          <button class="btn btn-secondary btn-sm" data-quick-login="org001">切换为组织者</button>
        </div>
        <div class="role-guide-card">
          <div>
            <span class="role-pill role-referee">裁判</span>
            <h3 style="margin-top:8px;">周雅宁（QF2 当值裁判）</h3>
            <p>核实 QF2「甲报 21:19 vs 乙报 19:21」经典争议、登记弃权与复核未开赛轮次申诉。</p>
          </div>
          <button class="btn btn-secondary btn-sm" data-quick-login="ref002">切换为裁判周雅宁</button>
        </div>
        <div class="role-guide-card">
          <div>
            <span class="role-pill role-athlete">参赛选手</span>
            <h3 style="margin-top:8px;">温书宁（待确认混双邀请）</h3>
            <p>体验接受/拒绝混双搭档邀请、单打报名资格核验、双端提交比分与赛后申诉。</p>
          </div>
          <button class="btn btn-secondary btn-sm" data-quick-login="stu14">切换为选手温书宁</button>
        </div>
        <div class="role-guide-card">
          <div>
            <span class="role-pill role-spectator">观众模式</span>
            <h3 style="margin-top:8px;">全校师生公开浏览</h3>
            <p>无需登录即可浏览对阵图、追踪冠军晋级路线、查看每场场地时间与裁决记录。</p>
          </div>
          <button class="btn btn-secondary btn-sm" id="home-spectator-btn">进入观众只读浏览</button>
        </div>
      </div>
    </div>
  `;

  root.querySelector("#hero-open-bracket")?.addEventListener("click", () => {
    if (mainTournament) ctx.selectedTournamentId = mainTournament.id;
    ctx.navigate("bracket");
  });

  root.querySelectorAll("[data-nav-go]").forEach((btn) => {
    btn.addEventListener("click", () => ctx.navigate(btn.dataset.navGo));
  });

  root.querySelectorAll("[data-goto-tournament]").forEach((btn) => {
    btn.addEventListener("click", () => {
      ctx.selectedTournamentId = Number(btn.dataset.gotoTournament);
      ctx.navigate(btn.dataset.view);
    });
  });

  root.querySelectorAll("[data-open-match]").forEach((el) => {
    el.addEventListener("click", () => ctx.openMatchDrawer(Number(el.dataset.openMatch)));
  });

  root.querySelectorAll("[data-quick-login]").forEach((btn) => {
    btn.addEventListener("click", () => ctx.loginAs(btn.dataset.quickLogin));
  });

  root.querySelector("#home-spectator-btn")?.addEventListener("click", () => {
    ctx.logout();
  });
}
