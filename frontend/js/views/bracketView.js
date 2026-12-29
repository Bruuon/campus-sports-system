import { api, esc, statusPill, ENTRY_MODE_LABEL, SCORING_LABEL } from "../api.js";
import { renderBracket } from "../bracket.js";

export async function renderBracketView(root, ctx) {
  const { tournaments } = await api.get("/api/tournaments");
  if (!ctx.selectedTournamentId || !tournaments.some((t) => t.id === ctx.selectedTournamentId)) {
    const withMatches = tournaments.find((t) => t.total_matches > 0);
    ctx.selectedTournamentId = (withMatches || tournaments[0])?.id || null;
  }

  const detail = ctx.selectedTournamentId
    ? await api.get(`/api/tournaments/${ctx.selectedTournamentId}`)
    : null;

  const optionsHtml = tournaments
    .map(
      (t) =>
        `<option value="${t.id}" ${t.id === ctx.selectedTournamentId ? "selected" : ""}>${esc(t.name)}（${t.completed_matches}/${t.total_matches}场）</option>`
    )
    .join("");

  const confirmedTeams = (detail?.teams || []).filter((t) => t.status === "confirmed");
  const trackOptions = confirmedTeams
    .map(
      (t) =>
        `<option value="${t.id}" ${ctx.highlightTeamId === t.id ? "selected" : ""}>${esc(t.name)}</option>`
    )
    .join("");

  const championBannerHtml = detail?.champion_team_id
    ? `
      <div class="champion-banner">
        <div>
          <div style="font-size:12px; opacity:.8; letter-spacing:.06em;">TOURNAMENT CHAMPION · 冠军晋级路线已高亮</div>
          <strong>🏆 ${esc(detail.champion_team_name)}</strong>
          <span style="margin-left:10px; font-size:13px; opacity:.88;">夺得「${esc(detail.name)}」冠军</span>
        </div>
        <button class="btn btn-volt btn-sm" id="focus-champ-btn" type="button">高亮冠军晋级路线</button>
      </div>
    `
    : "";

  const isOrganizer = ctx.user?.role === "organizer";

  root.innerHTML = `
    <div class="page-shell">
      <div class="page-header">
        <div>
          <h1>淘汰赛对阵图与晋级追踪</h1>
          <p>点击任意比赛卡片即可查看双方提报记录、执行开赛、提交/确认比分、登记弃权、裁决争议或发起申诉。</p>
        </div>
        <div style="display:flex; gap:10px; align-items:center; flex-wrap:wrap;">
          <select id="bracket-tournament-select" style="padding:8px 12px; border:1px solid var(--border-strong); border-radius:6px; background:#fff; font-family:inherit; font-size:13.5px;">
            ${optionsHtml}
          </select>
          ${
            detail && detail.status === "registration" && isOrganizer
              ? `<button class="btn btn-dark" id="bracket-draw-btn" ${detail.confirmed_teams_count < 2 ? "disabled" : ""}>抽签生成对阵表</button>`
              : ""
          }
        </div>
      </div>

      ${championBannerHtml}

      ${
        detail
          ? `
        <div class="bracket-toolbar">
          <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
            ${statusPill(detail.status === "registration" && detail.registration_closed ? "ready_for_draw" : detail.status)}
            <span class="meta-chip">${esc(ENTRY_MODE_LABEL[detail.entry_mode])}</span>
            <span class="meta-chip">${esc(SCORING_LABEL[detail.scoring_format])}</span>
            <span class="muted" style="font-size:12.5px;">争议未裁决前，下一轮对应席位保持「待定」</span>
          </div>

          <div style="display:flex; align-items:center; gap:8px;">
            <label style="font-size:12.5px; color:var(--ink-secondary); font-weight:600;">高亮队伍路线：</label>
            <select id="highlight-team-select" style="padding:6px 10px; border:1px solid var(--border-strong); border-radius:6px; background:#fff; font-family:inherit; font-size:13px;">
              <option value="">${detail.champion_team_id ? "默认高亮冠军路线" : "不高亮特定队伍"}</option>
              ${trackOptions}
            </select>
          </div>
        </div>

        <div class="bracket-canvas-wrap" id="bracket-stage-container"></div>

        <div class="card" style="margin-top:20px;">
          <div class="card-header">
            <h3 class="card-title">本赛事关键变更与裁决日志</h3>
            <span class="muted" style="font-size:12px;">最近 ${detail.audit_logs.length} 条持久化留痕</span>
          </div>
          <div class="table-wrap">
            <table class="data-table">
              <thead>
                <tr>
                  <th>时间</th>
                  <th>场次</th>
                  <th>操作人</th>
                  <th>记录内容</th>
                </tr>
              </thead>
              <tbody>
                ${
                  detail.audit_logs.slice(0, 10).map(
                    (l) => `
                  <tr>
                    <td class="tabular muted" style="white-space:nowrap;">${esc(l.created_at)}</td>
                    <td class="tabular"><strong>${esc(l.match_code || "赛事级")}</strong></td>
                    <td>${esc(l.actor_name || "系统")}</td>
                    <td>${esc(l.summary)}</td>
                  </tr>
                `
                  ).join("") || `<tr><td colspan="4" class="muted">暂无记录</td></tr>`
                }
              </tbody>
            </table>
          </div>
        </div>
      `
          : ""
      }
    </div>
  `;

  if (detail) {
    const container = root.querySelector("#bracket-stage-container");
    renderBracket(container, detail, {
      highlightTeamId: ctx.highlightTeamId,
      onSelectMatch: (matchId) => ctx.openMatchDrawer(matchId),
    });
  }

  root.querySelector("#bracket-tournament-select")?.addEventListener("change", (e) => {
    ctx.selectedTournamentId = Number(e.target.value);
    ctx.highlightTeamId = null;
    ctx.rerender();
  });

  root.querySelector("#highlight-team-select")?.addEventListener("change", (e) => {
    ctx.highlightTeamId = e.target.value ? Number(e.target.value) : null;
    ctx.rerender();
  });

  root.querySelector("#focus-champ-btn")?.addEventListener("click", () => {
    ctx.highlightTeamId = detail.champion_team_id;
    ctx.rerender();
  });

  root.querySelector("#bracket-draw-btn")?.addEventListener("click", async () => {
    try {
      await api.post(`/api/tournaments/${detail.id}/draw`, {});
      ctx.toast("抽签完成，对阵图已生成！");
      ctx.rerender();
    } catch (err) {
      ctx.toast(err.message, "error");
    }
  });
}
