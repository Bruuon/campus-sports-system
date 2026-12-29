import {
  api,
  esc,
  statusPill,
  ENTRY_MODE_LABEL,
  GENDER_RULE_LABEL,
  SCORING_LABEL,
} from "../api.js";

const COLLEGES = ["计算机学院", "软件学院", "电子工程学院", "经济管理学院", "外国语学院", "自动化学院"];

export async function renderTournaments(root, ctx) {
  const [{ tournaments }, { formats, default_registration_deadline }, { users: athletes }] = await Promise.all([
    api.get("/api/tournaments"),
    api.get("/api/formats"),
    api.get("/api/auth/accounts?role=athlete"),
  ]);

  if (!ctx.selectedTournamentId || !tournaments.some((t) => t.id === ctx.selectedTournamentId)) {
    ctx.selectedTournamentId = tournaments[0]?.id || null;
  }

  const activeDetail = ctx.selectedTournamentId
    ? await api.get(`/api/tournaments/${ctx.selectedTournamentId}`)
    : null;

  const user = ctx.user;
  const isOrganizer = user?.role === "organizer";
  const isAthlete = user?.role === "athlete";

  const tabsHtml = tournaments
    .map(
      (t) => `
      <button class="tab-btn ${t.id === ctx.selectedTournamentId ? "active" : ""}" data-select-tid="${t.id}">
        ${esc(t.name)} · ${esc(ENTRY_MODE_LABEL[t.entry_mode])}
      </button>
    `
    )
    .join("");

  const createFormHtml = isOrganizer
    ? `
      <div class="card" id="create-tournament-card" style="display:none; margin-bottom:20px;">
        <div class="card-header">
          <h3 class="card-title">创建新羽毛球赛事</h3>
          <button class="btn btn-ghost btn-sm" id="cancel-create-btn" type="button">收起</button>
        </div>
        <form id="create-tournament-form">
          <div class="form-grid-2">
            <label class="field">
              <span>赛事名称</span>
              <input name="name" required placeholder="例如：秋季校园羽毛球男子单打赛" />
            </label>
            <label class="field">
              <span>报名截止时间（北京时间）</span>
              <input type="datetime-local" name="registration_deadline" value="${esc(default_registration_deadline.replace(" ", "T"))}" required />
            </label>
          </div>
          <div class="form-grid-2">
            <label class="field">
              <span>参赛形式</span>
              <select name="entry_mode" id="create-entry-mode">
                <option value="doubles">双打（2人组队，须搭档确认）</option>
                <option value="singles">单打（个人直接报名）</option>
              </select>
            </label>
            <label class="field">
              <span>赛制选择</span>
              <select name="format_type">
                ${formats
                  .map(
                    (f) =>
                      `<option value="${esc(f.format_type)}" ${!f.is_implemented ? "disabled" : ""}>${esc(f.display_name)}${f.is_implemented ? "" : "（暂未开放）"}</option>`
                  )
                  .join("")}
              </select>
            </label>
          </div>
          <div class="form-grid-2">
            <label class="field">
              <span>签位上限</span>
              <select name="max_teams">
                <option value="4">4 支队伍 / 人</option>
                <option value="8" selected>8 支队伍 / 人</option>
                <option value="16">16 支队伍 / 人</option>
              </select>
            </label>
            <label class="field">
              <span>计分规则</span>
              <select name="scoring_format">
                <option value="single_game_21">一局 21 分制（便于快节奏演示）</option>
                <option value="best_of_3_21">三局两胜（每局 21 分制）</option>
              </select>
            </label>
          </div>
          <div class="form-grid-2">
            <label class="field">
              <span>性别条件</span>
              <select name="gender_rule">
                <option value="any">不限性别</option>
                <option value="men">男子组</option>
                <option value="women">女子组</option>
                <option value="mixed">混合双打（仅双打可选：1男1女）</option>
              </select>
            </label>
            <label class="field">
              <span>赛事简介</span>
              <input name="description" placeholder="说明参赛要求、场地或奖励" />
            </label>
          </div>
          <div class="field">
            <span>限定学院（不勾选表示面向全校）</span>
            <div class="checkbox-row">
              ${COLLEGES.map(
                (c) => `
                <label class="checkbox-chip">
                  <input type="checkbox" name="allowed_colleges" value="${esc(c)}" />
                  <span>${esc(c)}</span>
                </label>
              `
              ).join("")}
            </div>
          </div>
          <button type="submit" class="btn btn-primary">确认创建赛事</button>
        </form>
      </div>
    `
    : "";

  let detailHtml = "";
  if (activeDetail) {
    const beforeDraw = ["registration", "ready_for_draw"].includes(activeDetail.status);
    const accepting = activeDetail.status === "registration" && !activeDetail.registration_closed;
    const myPendingInvites = isAthlete && beforeDraw
      ? activeDetail.teams.filter(
          (team) =>
            team.status === "pending_partner" &&
            team.members.some((m) => m.user_id === user.id && m.member_role === "partner" && !m.confirmed)
        )
      : [];

    const inviteBannerHtml = myPendingInvites
      .map(
        (team) => `
        <div class="alert alert-warning" style="display:flex; justify-content:space-between; align-items:center; gap:12px; flex-wrap:wrap;">
          <div>
            <strong>收到双打组队邀请：</strong>队长 ${esc(team.members[0]?.display_name)} 邀请您加入队伍「<strong>${esc(team.name)}</strong>」。${accepting ? "确认后报名正式生效。" : "报名已截止。"}
          </div>
          <div style="display:flex; gap:8px;">
            ${accepting ? `<button class="btn btn-primary btn-sm" data-respond-team="${team.id}" data-accept="true">确认加入并报名</button>` : ""}
            <button class="btn btn-secondary btn-sm" data-respond-team="${team.id}" data-accept="false">拒绝邀请</button>
          </div>
        </div>
      `
      )
      .join("");

    // Registration Action Box
    let regBoxHtml = "";
    if (!beforeDraw) {
      regBoxHtml = `
        <div class="alert alert-info" style="margin-bottom:0;">
          本赛事已完成抽签并进入「${activeDetail.status === "in_progress" ? "进行中" : "已结束"}」阶段，报名已关闭。
          <a href="#bracket" style="text-decoration:underline; font-weight:700; margin-left:6px;">前往查看对阵图 →</a>
        </div>
      `;
    } else if (!accepting) {
      regBoxHtml = `<div class="alert alert-info" style="margin-bottom:0;">报名已截止。抽签前仍可撤回报名。</div>`;
    } else if (!isAthlete) {
      regBoxHtml = `
        <div class="alert alert-info" style="margin-bottom:0;">
          当前身份为「${user ? esc(user.display_name) : "观众模式"}」。如需体验单打报名、双打组队、资格检查或重复报名拦截，请先在右上角切换为<strong>参赛选手</strong>身份。
        </div>
      `;
    } else if (activeDetail.entry_mode === "singles") {
      regBoxHtml = `
        <form id="singles-reg-form">
          <div class="secondary" style="font-size:13px; margin-bottom:10px;">
            当前选手：<strong>${esc(user.display_name)}</strong>（${esc(user.college)} · ${user.gender === "M" ? "男" : "女"} · 学号 ${esc(user.student_id)}）。系统将自动核验性别、学院资格及是否重复报名。
          </div>
          <label class="field">
            <span>参赛显示名（可选，留空自动使用姓名与学院）</span>
            <input name="team_name" placeholder="${esc(user.display_name)}（${esc(user.college)}）" />
          </label>
          <button type="submit" class="btn btn-primary">提交单打报名</button>
        </form>
      `;
    } else {
      const candidatePartners = athletes.filter((a) => a.id !== user.id);
      regBoxHtml = `
        <form id="doubles-reg-form">
          <div class="secondary" style="font-size:13px; margin-bottom:10px;">
            由 <strong>${esc(user.display_name)}</strong>（${esc(user.college)} · ${user.gender === "M" ? "男" : "女"}）担任队长发起组队。提交后须由搭档确认加入，系统同时核验双方资格与重复报名。
          </div>
          <label class="field">
            <span>双打队伍名称</span>
            <input name="team_name" required placeholder="例如：计科星火队" />
          </label>
          <label class="field">
            <span>选择搭档选手</span>
            <select name="partner_user_id" required>
              <option value="">— 请选择一位校内选手作为搭档 —</option>
              ${candidatePartners
                .map(
                  (a) =>
                    `<option value="${a.id}">${esc(a.display_name)}（${a.gender === "M" ? "男" : "女"} · ${esc(a.college)} · ${esc(a.student_id)}）</option>`
                )
                .join("")}
            </select>
          </label>
          <button type="submit" class="btn btn-primary">发起双打组队邀请</button>
        </form>
      `;
    }

    const teamsRows = activeDetail.teams.length
      ? activeDetail.teams
          .map((team) => {
            const membersText = team.members
              .map(
                (m) =>
                  `${esc(m.display_name)}（${m.gender === "M" ? "男" : "女"}/${esc(m.college)}${
                    accepting && team.status === "pending_partner" && m.member_role === "partner" && !m.confirmed ? " · 待确认" : ""
                  }）`
              )
              .join(" ＋ ");
            const canWithdraw =
              beforeDraw &&
              team.status !== "withdrawn" &&
              (isOrganizer || (user && team.members.some((m) => m.user_id === user.id)));

            return `
              <tr>
                <td><strong>${esc(team.name)}</strong></td>
                <td>${membersText}</td>
                <td>${team.status === "pending_partner" && !accepting ? "未确认，报名已关闭" : statusPill(team.status)}</td>
                <td>
                  ${
                    canWithdraw
                      ? `<button class="btn btn-ghost btn-sm" data-withdraw-team="${team.id}">撤回报名</button>`
                      : `<span class="muted">—</span>`
                  }
                </td>
              </tr>
            `;
          })
          .join("")
      : `<tr><td colspan="4" class="muted">暂无报名队伍。</td></tr>`;

    detailHtml = `
      ${inviteBannerHtml}
      <div class="grid-main-aside">
        <div class="card">
          <div class="card-header">
            <div>
              <h2 class="card-title" style="font-size:18px;">${esc(activeDetail.name)}</h2>
              <p class="secondary" style="margin:4px 0 0; font-size:13px;">${esc(activeDetail.description)}</p>
            </div>
            ${statusPill(beforeDraw && !accepting ? "ready_for_draw" : activeDetail.status)}
          </div>

          <div class="tournament-meta" style="margin-bottom:14px;">
            <span class="meta-chip">项目：${esc(activeDetail.sport)}</span>
            <span class="meta-chip">形式：${esc(ENTRY_MODE_LABEL[activeDetail.entry_mode])}</span>
            <span class="meta-chip">签位：${activeDetail.confirmed_teams_count} / ${activeDetail.max_teams}</span>
            <span class="meta-chip">性别：${esc(GENDER_RULE_LABEL[activeDetail.gender_rule])}</span>
            <span class="meta-chip">计分：${esc(SCORING_LABEL[activeDetail.scoring_format])}</span>
            <span class="meta-chip">学院限制：${activeDetail.allowed_colleges.length ? esc(activeDetail.allowed_colleges.join("、")) : "全校开放"}</span>
            <span class="meta-chip tabular">报名截止（北京时间）：${esc(activeDetail.registration_deadline)}</span>
          </div>

          <div style="display:flex; justify-content:space-between; align-items:center; margin:16px 0 10px; gap:10px; flex-wrap:wrap;">
            <h3 style="margin:0; font-size:15px;">参赛队伍名单（已确认 ${activeDetail.confirmed_teams_count} 支）</h3>
            <div style="display:flex; gap:8px;">
              ${
                beforeDraw && isOrganizer
                  ? `<button class="btn btn-dark btn-sm" id="run-draw-btn" ${activeDetail.confirmed_teams_count < 2 ? "disabled" : ""}>抽签生成对阵表</button>`
                  : ""
              }
              ${
                activeDetail.matches.length
                  ? `<button class="btn btn-primary btn-sm" id="jump-bracket-btn">查看对阵图（${activeDetail.matches.length} 场）→</button>`
                  : ""
              }
            </div>
          </div>

          <div class="table-wrap">
            <table class="data-table">
              <thead>
                <tr>
                  <th>参赛单位 / 队名</th>
                  <th>选手信息（性别 / 学院）</th>
                  <th>状态</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>${teamsRows}</tbody>
            </table>
          </div>
        </div>

        <div>
          <div class="card">
            <h3 class="card-title" style="margin-bottom:12px;">报名与组队操作</h3>
            ${regBoxHtml}
          </div>

          <div class="card">
            <h3 class="card-title" style="margin-bottom:10px;">资格与防重复核验规则</h3>
            <ul class="secondary" style="margin:0; padding-left:18px; font-size:13px; display:flex; flex-direction:column; gap:6px;">
              <li>同一选手在同一赛事中只能属于 1 支有效队伍（含待搭档确认）。</li>
              <li>双打须由搭档在报名期内确认。抽签时未确认的邀请自动失效。</li>
              <li>混合双打强制校验 1 男 1 女；限定学院赛事会自动拦截非指定学院选手。</li>
              <li>抽签前支持撤回报名；抽签开赛后退赛需在具体场次执行「弃权」。</li>
            </ul>
          </div>
        </div>
      </div>
    `;
  }

  root.innerHTML = `
    <div class="page-shell">
      <div class="page-header">
        <div>
          <h1>赛事与报名管理</h1>
          <p>创建羽毛球赛事、处理单打报名与双打组队邀请、执行资格核验与抽签生成对阵表。</p>
        </div>
        ${
          isOrganizer
            ? `<button class="btn btn-primary" id="toggle-create-btn" type="button">＋ 创建新赛事</button>`
            : `<button class="btn btn-secondary" id="open-login-for-org" type="button">组织者建赛 / 选手报名请先切换身份</button>`
        }
      </div>

      ${createFormHtml}

      <div class="tab-bar">${tabsHtml}</div>
      ${detailHtml}
    </div>
  `;

  // Bindings
  root.querySelector("#toggle-create-btn")?.addEventListener("click", () => {
    const card = root.querySelector("#create-tournament-card");
    card.style.display = card.style.display === "none" ? "block" : "none";
  });
  root.querySelector("#cancel-create-btn")?.addEventListener("click", () => {
    root.querySelector("#create-tournament-card").style.display = "none";
  });
  root.querySelector("#open-login-for-org")?.addEventListener("click", () => ctx.openLoginModal());

  root.querySelectorAll("[data-select-tid]").forEach((btn) => {
    btn.addEventListener("click", () => {
      ctx.selectedTournamentId = Number(btn.dataset.selectTid);
      ctx.rerender();
    });
  });

  root.querySelector("#create-tournament-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const payload = {
      name: fd.get("name"),
      sport: "羽毛球",
      entry_mode: fd.get("entry_mode"),
      format_type: fd.get("format_type"),
      scoring_format: fd.get("scoring_format"),
      max_teams: Number(fd.get("max_teams")),
      gender_rule: fd.get("gender_rule"),
      allowed_colleges: fd.getAll("allowed_colleges"),
      registration_deadline: fd.get("registration_deadline").replace("T", " "),
      description: fd.get("description") || "",
    };
    try {
      const created = await api.post("/api/tournaments", payload);
      ctx.selectedTournamentId = created.id;
      ctx.toast(`赛事「${created.name}」创建成功！`);
      ctx.rerender();
    } catch (err) {
      ctx.toast(err.message, "error");
    }
  });

  root.querySelector("#singles-reg-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await api.post(`/api/tournaments/${activeDetail.id}/register/singles`, {
        team_name: fd.get("team_name") || null,
      });
      ctx.toast("单打报名成功！");
      ctx.rerender();
    } catch (err) {
      ctx.toast(err.message, "error");
    }
  });

  root.querySelector("#doubles-reg-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await api.post(`/api/tournaments/${activeDetail.id}/register/doubles`, {
        team_name: fd.get("team_name"),
        partner_user_id: Number(fd.get("partner_user_id")),
      });
      ctx.toast("已发出双打组队邀请，等待搭档确认后正式生效！");
      ctx.rerender();
    } catch (err) {
      ctx.toast(err.message, "error");
    }
  });

  root.querySelectorAll("[data-respond-team]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const teamId = Number(btn.dataset.respondTeam);
      const accept = btn.dataset.accept === "true";
      try {
        await api.post(`/api/teams/${teamId}/respond`, { accept });
        ctx.toast(accept ? "已确认加入双打队伍，报名生效！" : "已拒绝组队邀请。");
        ctx.rerender();
      } catch (err) {
        ctx.toast(err.message, "error");
      }
    });
  });

  root.querySelectorAll("[data-withdraw-team]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        await api.post(`/api/teams/${Number(btn.dataset.withdrawTeam)}/withdraw`, {});
        ctx.toast("已撤回报名。");
        ctx.rerender();
      } catch (err) {
        ctx.toast(err.message, "error");
      }
    });
  });

  root.querySelector("#run-draw-btn")?.addEventListener("click", async () => {
    try {
      await api.post(`/api/tournaments/${activeDetail.id}/draw`, {});
      ctx.toast("抽签完成，已生成单败淘汰赛对阵表！");
      ctx.navigate("bracket");
    } catch (err) {
      ctx.toast(err.message, "error");
    }
  });

  root.querySelector("#jump-bracket-btn")?.addEventListener("click", () => {
    ctx.navigate("bracket");
  });
}
