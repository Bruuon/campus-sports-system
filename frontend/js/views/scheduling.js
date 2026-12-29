import { api, esc, statusPill } from "../api.js";

export async function renderScheduling(root, ctx) {
  const data = await api.get("/api/scheduling");
  const { matches, active_conflicts: activeConflicts, courts, referees } = data;
  const isOrganizer = ctx.user?.role === "organizer";

  if (!ctx.selectedScheduleMatchId || !matches.some((m) => m.id === ctx.selectedScheduleMatchId)) {
    ctx.selectedScheduleMatchId = matches[0]?.id || null;
  }
  const activeMatch = matches.find((m) => m.id === ctx.selectedScheduleMatchId) || null;

  const conflictBanner = activeConflicts.length
    ? `
      <div class="alert alert-danger">
        <strong>发现 ${activeConflicts.length} 处时间排班冲突：</strong>
        <ul style="margin:6px 0 0; padding-left:18px;">
          ${activeConflicts.map((c) => `<li>${esc(c.tournament_name)} ${esc(c.match_code)} · ${esc(c.message)}</li>`).join("")}
        </ul>
      </div>
    `
    : `<div class="alert alert-success">当前所有已排期场次均符合轮次顺序及场地、裁判、选手时间要求。保存排班前系统会自动检测全库冲突。</div>`;

  const rowsHtml = matches.length
    ? matches
        .map((m) => {
          const hasConflict = m.conflicts && m.conflicts.length > 0;
          const isSelected = m.id === ctx.selectedScheduleMatchId;
          return `
            <tr class="${hasConflict ? "row-conflict" : ""}" style="${isSelected ? "background:#eff7f2;" : ""}">
              <td class="tabular"><strong>${esc(m.match_code)}</strong><div class="muted" style="font-size:11.5px;">${esc(m.tournament_name)}</div></td>
              <td>${esc(m.side_a_name || "待定")} <span class="muted">vs</span> ${esc(m.side_b_name || "待定")}</td>
              <td class="tabular">${esc(m.scheduled_start || "待安排")} <span class="muted">(${m.duration_minutes}分)</span></td>
              <td>${esc(m.court_name || "未分配")}</td>
              <td>${esc(m.referee_name || "未指派")}</td>
              <td>${statusPill(m.status)}</td>
              <td>
                <div style="display:flex; gap:6px;">
                  <button class="btn btn-secondary btn-sm" data-pick-sched="${m.id}">${isOrganizer ? "排班" : "查看"}</button>
                  <button class="btn btn-ghost btn-sm" data-open-match="${m.id}">详情</button>
                </div>
              </td>
            </tr>
          `;
        })
        .join("")
    : `<tr><td colspan="7" class="muted">暂无已生成对阵的比赛场次。</td></tr>`;

  const editorHtml = activeMatch
    ? `
      <div class="card">
        <div class="card-header">
          <div>
            <h3 class="card-title">调整场次排班：${esc(activeMatch.match_code)}</h3>
            <div class="muted" style="font-size:12.5px; margin-top:2px;">
              ${esc(activeMatch.tournament_name)} · ${esc(activeMatch.side_a_name || "待定")} vs ${esc(activeMatch.side_b_name || "待定")}
            </div>
          </div>
          ${statusPill(activeMatch.status)}
        </div>

        ${
          !isOrganizer
            ? `<div class="alert alert-info">当前为只读查看模式；修改场地、裁判或开赛时间请切换为<strong>组织者</strong>身份。</div>`
            : ""
        }

        <form id="schedule-edit-form">
          <label class="field">
            <span>比赛场地</span>
            <select name="court_id" ${!isOrganizer ? "disabled" : ""}>
              <option value="">— 暂不指定 —</option>
              ${courts
                .map(
                  (c) =>
                    `<option value="${c.id}" ${activeMatch.court_id === c.id ? "selected" : ""}>${esc(c.name)}（${esc(c.venue)}）</option>`
                )
                .join("")}
            </select>
          </label>

          <label class="field">
            <span>执裁裁判</span>
            <select name="referee_id" ${!isOrganizer ? "disabled" : ""}>
              <option value="">— 暂不指派 —</option>
              ${referees
                .map(
                  (r) =>
                    `<option value="${r.id}" ${activeMatch.referee_id === r.id ? "selected" : ""}>${esc(r.display_name)}（${esc(r.college)}）</option>`
                )
                .join("")}
            </select>
          </label>

          <div class="form-grid-2">
            <label class="field">
              <span>开赛时间（YYYY-MM-DD HH:MM）</span>
              <input name="scheduled_start" value="${esc(activeMatch.scheduled_start || "")}" required ${!isOrganizer ? "disabled" : ""} />
            </label>
            <label class="field">
              <span>预计时长（分钟）</span>
              <input type="number" name="duration_minutes" min="15" max="180" value="${activeMatch.duration_minutes || 40}" required ${!isOrganizer ? "disabled" : ""} />
            </label>
          </div>

          <div id="schedule-check-result"></div>

          ${
            isOrganizer
              ? `
            <div style="display:flex; gap:8px; flex-wrap:wrap; margin-top:6px;">
              <button type="button" class="btn btn-secondary" id="precheck-conflict-btn">实时检测冲突</button>
              <button type="submit" class="btn btn-primary">保存排班</button>
            </div>
          `
              : ""
          }
        </form>

        <hr class="divider" />
        <div class="muted" style="font-size:12.5px;">
          <strong>快速演示冲突提醒：</strong>尝试把 <code>QF3</code> 的时间改为 <code>2026-04-20 14:00</code> 并分配给 <code>东区体育馆 1号场</code> 或裁判 <code>陈明哲</code>，点击「实时检测冲突」或「保存排班」即可看到系统拦截并指出具体冲突场次。
        </div>
      </div>
    `
    : "";

  root.innerHTML = `
    <div class="page-shell">
      <div class="page-header">
        <div>
          <h1>场地与裁判排班中心</h1>
          <p>统一管理全部赛事的场地、裁判与时间窗，检查前后轮时间顺序和场地、裁判、选手的时间冲突。</p>
        </div>
      </div>

      ${conflictBanner}

      <div class="grid-main-aside">
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">赛程与资源分配总表</h3>
            <span class="muted tabular" style="font-size:12.5px;">共 ${matches.length} 场</span>
          </div>
          <div class="table-wrap">
            <table class="data-table">
              <thead>
                <tr>
                  <th>场次</th>
                  <th>对阵</th>
                  <th>时间</th>
                  <th>场地</th>
                  <th>裁判</th>
                  <th>状态</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>${rowsHtml}</tbody>
            </table>
          </div>
        </div>

        <div>${editorHtml}</div>
      </div>
    </div>
  `;

  root.querySelectorAll("[data-pick-sched]").forEach((btn) => {
    btn.addEventListener("click", () => {
      ctx.selectedScheduleMatchId = Number(btn.dataset.pickSched);
      ctx.rerender();
    });
  });

  root.querySelectorAll("[data-open-match]").forEach((btn) => {
    btn.addEventListener("click", () => ctx.openMatchDrawer(Number(btn.dataset.openMatch)));
  });

  const getSchedulePayload = () => {
    const form = root.querySelector("#schedule-edit-form");
    const fd = new FormData(form);
    return {
      court_id: fd.get("court_id") ? Number(fd.get("court_id")) : null,
      referee_id: fd.get("referee_id") ? Number(fd.get("referee_id")) : null,
      scheduled_start: fd.get("scheduled_start"),
      duration_minutes: Number(fd.get("duration_minutes")),
    };
  };

  const renderCheckResult = (conflicts) => {
    const box = root.querySelector("#schedule-check-result");
    if (!box) return;
    if (!conflicts.length) {
      box.innerHTML = `<div class="alert alert-success">冲突检测通过：轮次、场地、裁判及参赛选手的时间安排均符合要求。</div>`;
    } else {
      box.innerHTML = `
        <div class="alert alert-danger">
          <strong>检测到 ${conflicts.length} 处排班冲突（已拦截）：</strong>
          <ul style="margin:6px 0 0; padding-left:18px;">
            ${conflicts.map((c) => `<li>${esc(c.message)}</li>`).join("")}
          </ul>
        </div>
      `;
    }
  };

  root.querySelector("#precheck-conflict-btn")?.addEventListener("click", async () => {
    try {
      const res = await api.post(`/api/matches/${activeMatch.id}/schedule/check`, getSchedulePayload());
      renderCheckResult(res.conflicts || []);
    } catch (err) {
      ctx.toast(err.message, "error");
    }
  });

  root.querySelector("#schedule-edit-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api.put(`/api/matches/${activeMatch.id}/schedule`, getSchedulePayload());
      ctx.toast(`场次 ${activeMatch.match_code} 排班已更新！`);
      ctx.rerender();
    } catch (err) {
      if (err.details?.conflicts) {
        renderCheckResult(err.details.conflicts);
      }
      ctx.toast(err.message, "error");
    }
  });
}
