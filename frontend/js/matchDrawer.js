import { api, esc, statusPill, RESULT_TYPE_LABEL, SCORING_LABEL } from "./api.js";

export async function renderMatchDrawer(drawerEl, matchId, ctx) {
  drawerEl.innerHTML = `<p class="muted">正在加载场次详情…</p>`;
  const m = await api.get(`/api/matches/${matchId}`);
  const user = ctx.user;

  const teamA = m.side_a_team;
  const teamB = m.side_b_team;
  const membersA = teamA ? teamA.members.map((x) => x.display_name).join(" / ") : "待上一轮决出";
  const membersB = teamB ? teamB.members.map((x) => x.display_name).join(" / ") : "待上一轮决出";

  const isOrganizer = user?.role === "organizer";
  const isReferee = user?.role === "referee" && (!m.referee_id || m.referee_id === user.id);
  const mySide =
    user?.role === "athlete"
      ? teamA?.members.some((x) => x.user_id === user.id)
        ? "side_a"
        : teamB?.members.some((x) => x.user_id === user.id)
        ? "side_b"
        : null
      : null;

  const isBestOf3 = m.scoring_format === "best_of_3_21";
  const subA = m.submissions.find((s) => s.submitted_side === "side_a");
  const subB = m.submissions.find((s) => s.submitted_side === "side_b");
  const otherSub = mySide === "side_a" ? subB : mySide === "side_b" ? subA : null;
  const mySub = mySide === "side_a" ? subA : mySide === "side_b" ? subB : null;

  const canStart = (isOrganizer || isReferee) && m.status === "scheduled" && teamA && teamB;
  const canSubmitScore =
    mySide &&
    !mySub &&
    ["scheduled", "in_progress", "pending_confirmation"].includes(m.status);
  const canAdjudicate = (isOrganizer || isReferee) && m.status === "disputed";
  const canForfeit =
    ["scheduled", "in_progress", "pending_confirmation"].includes(m.status) &&
    teamA &&
    teamB &&
    (mySide || isOrganizer || isReferee);
  const canAppeal = mySide && m.status === "completed";

  const scoreText =
    m.official_score_a !== null && m.official_score_a !== undefined
      ? `${m.official_score_a} : ${m.official_score_b}`
      : "VS";

  drawerEl.innerHTML = `
    <div style="display:flex; justify-content:space-between; align-items:flex-start; gap:12px;">
      <div>
        <div class="muted" style="font-size:12px;">${esc(m.tournament_name)} · ${esc(m.round_name)}</div>
        <h2 style="margin:2px 0 6px; font-size:20px;">场次 ${esc(m.match_code)}</h2>
        <div style="display:flex; gap:6px; flex-wrap:wrap;">
          ${statusPill(m.status)}
          <span class="meta-chip">${esc(SCORING_LABEL[m.scoring_format])}</span>
          ${m.result_type ? `<span class="meta-chip">${esc(RESULT_TYPE_LABEL[m.result_type] || m.result_type)}</span>` : ""}
        </div>
      </div>
      <button class="icon-btn" id="close-drawer-btn" type="button" aria-label="关闭">✕</button>
    </div>

    <div class="scoreboard-vs">
      <div class="scoreboard-side">
        <span class="side-tag">甲方 (SIDE A)</span>
        <span class="team-name">${esc(teamA ? teamA.name : "待定")}</span>
        <span class="team-members">${esc(membersA)}</span>
      </div>
      <div class="scoreboard-center">
        <div class="scoreboard-big tabular">${scoreText}</div>
        ${m.official_game_scores ? `<div style="font-size:11.5px; opacity:.78;" class="tabular">${esc(m.official_game_scores)}</div>` : ""}
      </div>
      <div class="scoreboard-side right">
        <span class="side-tag">乙方 (SIDE B)</span>
        <span class="team-name">${esc(teamB ? teamB.name : "待定")}</span>
        <span class="team-members">${esc(membersB)}</span>
      </div>
    </div>

    <div style="display:flex; gap:14px; flex-wrap:wrap; font-size:12.5px; margin-bottom:14px;" class="secondary">
      <span>场地：<strong>${esc(m.court_name || "未分配")}</strong></span>
      <span>裁判：<strong>${esc(m.referee_name || "未指派")}</strong></span>
      <span class="tabular">时间：<strong>${esc(m.scheduled_start || "待安排")}</strong></span>
    </div>

    ${m.result_note ? `<div class="alert alert-info"><strong>成绩与裁决说明：</strong>${esc(m.result_note)}</div>` : ""}

    ${
      m.submissions.length
        ? `
      <div class="section-mini-title">双方比分提报记录（统一按甲方 : 乙方顺序）</div>
      <div class="sub-compare-grid">
        <div class="sub-box ${m.status === "disputed" ? "conflict" : ""}">
          <div style="font-size:11.5px;" class="muted">甲方提报</div>
          ${
            subA
              ? `<strong class="tabular" style="font-size:18px;">${subA.score_a} : ${subA.score_b}</strong>
                 <div style="font-size:12px;">主张胜方：${esc(subA.claimed_winner_name)}</div>
                 <div class="muted" style="font-size:11.5px;">${esc(subA.submitted_by_name)} · ${esc(subA.note || "无备注")}</div>`
              : `<div class="muted">尚未提报</div>`
          }
        </div>
        <div class="sub-box ${m.status === "disputed" ? "conflict" : ""}">
          <div style="font-size:11.5px;" class="muted">乙方提报</div>
          ${
            subB
              ? `<strong class="tabular" style="font-size:18px;">${subB.score_a} : ${subB.score_b}</strong>
                 <div style="font-size:12px;">主张胜方：${esc(subB.claimed_winner_name)}</div>
                 <div class="muted" style="font-size:11.5px;">${esc(subB.submitted_by_name)} · ${esc(subB.note || "无备注")}</div>`
              : `<div class="muted">等待提报确认</div>`
          }
        </div>
      </div>
    `
        : ""
    }

    ${
      canStart
        ? `
      <div style="margin-bottom:16px;">
        <button class="btn btn-primary" id="drawer-start-btn" type="button">宣布开赛（待开始 → 进行中）</button>
      </div>
    `
        : ""
    }

    ${
      canSubmitScore
        ? `
      <div class="card" style="background:var(--surface-subtle);">
        <h3 class="card-title" style="margin-bottom:8px;">选手提交比分（统一按 甲方 : 乙方 顺序）</h3>
        <p class="secondary" style="font-size:12.5px; margin:0 0 10px;">
          您代表 <strong>${mySide === "side_a" ? "甲方（" + esc(teamA.name) + "）" : "乙方（" + esc(teamB.name) + "）"}</strong>。
          ${
            otherSub
              ? `对方已提交 <strong>${otherSub.score_a} : ${otherSub.score_b}</strong>（主张 ${esc(otherSub.claimed_winner_name)} 胜）。若一致将立即确认晋级；若填写不同比分将保留双份记录并进入「争议中」交裁判核实。`
              : "提交后将进入「待确认」状态，等待对手核对；在确认前下一轮席位保持「待定」。"
          }
        </p>

        ${
          otherSub
            ? `<button class="btn btn-primary btn-sm" id="drawer-agree-score-btn" type="button" style="margin-bottom:12px;">认同对方比分（${otherSub.score_a}:${otherSub.score_b}）并确认晋级</button>`
            : ""
        }

        <form id="drawer-score-form">
          ${
            isBestOf3
              ? `
            <label class="field">
              <span>三局两胜每局比分（甲-乙，逗号分隔）</span>
              <input name="game_scores" required placeholder="例如：21-18, 19-21, 21-16" />
            </label>
          `
              : `
            <div class="form-grid-2">
              <label class="field">
                <span>甲方（${esc(teamA.name)}）得分</span>
                <input type="number" name="score_a" min="0" max="30" required placeholder="如 21" />
              </label>
              <label class="field">
                <span>乙方（${esc(teamB.name)}）得分</span>
                <input type="number" name="score_b" min="0" max="30" required placeholder="如 19" />
              </label>
            </div>
          `
          }
          <label class="field">
            <span>备注（可选）</span>
            <input name="note" placeholder="如：末局 21:19 完赛" />
          </label>
          <button type="submit" class="btn btn-dark btn-sm">提交本方比分记录</button>
        </form>
      </div>
    `
        : ""
    }

    ${
      canAdjudicate
        ? `
      <div class="card" style="border-color:var(--danger); background:#fff8f7;">
        <h3 class="card-title" style="color:var(--danger); margin-bottom:8px;">裁判 / 组织者争议裁决</h3>
        <form id="drawer-adjudicate-form">
          ${
            isBestOf3
              ? `
            <label class="field">
              <span>核定每局比分（甲-乙）</span>
              <input name="game_scores" required placeholder="21-18, 21-16" />
            </label>
          `
              : `
            <div class="form-grid-2">
              <label class="field">
                <span>甲方（${esc(teamA.name)}）核定得分</span>
                <input type="number" name="score_a" min="0" max="30" required />
              </label>
              <label class="field">
                <span>乙方（${esc(teamB.name)}）核定得分</span>
                <input type="number" name="score_b" min="0" max="30" required />
              </label>
            </div>
          `
          }
          <label class="field">
            <span>核实与裁决依据（必填）</span>
            <input name="ruling_note" required placeholder="例如：查验司线与现场裁判记录，确认甲方 21:19 胜" />
          </label>
          <button type="submit" class="btn btn-danger btn-sm">正式裁决并更新下一轮晋级</button>
        </form>
      </div>
    `
        : ""
    }

    ${
      canForfeit
        ? `
      <details style="margin-top:14px;">
        <summary style="cursor:pointer; font-weight:600; color:var(--ink-secondary); font-size:13px;">登记弃权 / 退赛（Walkover）</summary>
        <form id="drawer-forfeit-form" class="card" style="margin-top:8px;">
          ${
            !mySide
              ? `
            <label class="field">
              <span>选择弃权方</span>
              <select name="forfeiting_side" required>
                <option value="side_a">甲方弃权（${esc(teamA.name)}）→ 乙方晋级</option>
                <option value="side_b">乙方弃权（${esc(teamB.name)}）→ 甲方晋级</option>
              </select>
            </label>
          `
              : `<p class="muted" style="font-size:12.5px; margin-top:0;">您作为参赛选手提交弃权后，己方判负，对手将自动晋级。</p>`
          }
          <label class="field">
            <span>弃权原因</span>
            <input name="reason" required placeholder="如：脚踝扭伤退赛 / 超过检录时限未到场" />
          </label>
          <button type="submit" class="btn btn-secondary btn-sm">确认登记弃权</button>
        </form>
      </details>
    `
        : ""
    }

    ${
      canAppeal
        ? `
      <details style="margin-top:14px;">
        <summary style="cursor:pointer; font-weight:600; color:var(--danger); font-size:13px;">对已公布成绩有异议？发起赛后申诉</summary>
        <form id="drawer-appeal-form" class="card" style="margin-top:8px;">
          <p class="muted" style="font-size:12.5px; margin-top:0;">
            系统将自动检查下一轮是否已经开赛：若尚未开赛，可由裁判/组织者复核更正晋级名单；若已开赛，将自动升级由组织者专项裁决并保留修改记录。
          </p>
          <label class="field">
            <span>申诉理由与证据说明</span>
            <textarea name="reason" rows="2" required placeholder="请说明计分遗漏、误判或录入错误情况"></textarea>
          </label>
          <button type="submit" class="btn btn-danger btn-sm">提交申诉</button>
        </form>
      </details>
    `
        : ""
    }

    ${
      m.appeals.length
        ? `
      <div style="margin-top:16px;">
        <div class="section-mini-title">本场申诉记录</div>
        ${m.appeals
          .map(
            (a) => `
          <div class="alert ${a.status === "open" ? "alert-warning" : "alert-info"}">
            <div style="display:flex; justify-content:space-between;">
              <strong>申诉 #${a.id}（${esc(a.filed_by_name)}）</strong>
              ${statusPill(a.status)}
            </div>
            <div style="margin-top:4px;">理由：${esc(a.reason)}</div>
            ${a.resolution_note ? `<div style="margin-top:4px;"><strong>裁决：</strong>${esc(a.resolution_note)}</div>` : `<div style="margin-top:4px;"><a href="#disputes" id="jump-disputes-link" style="text-decoration:underline; font-weight:600;">前往争议与申诉中心处理 →</a></div>`}
          </div>
        `
          )
          .join("")}
      </div>
    `
        : ""
    }

    ${
      !canStart && !canSubmitScore && !canAdjudicate && !canAppeal && m.status !== "completed"
        ? `
      <div class="alert alert-info" style="margin-top:14px;">
        提示：如需操作本场次，可在右上角切换为<strong>本场参赛选手</strong>（提报比分）、<strong>当值裁判 ${esc(m.referee_name || "")}</strong>（开赛/裁决争议）或<strong>组织者</strong>。
      </div>
    `
        : ""
    }
  `;

  drawerEl.querySelector("#close-drawer-btn")?.addEventListener("click", () => ctx.closeMatchDrawer());

  drawerEl.querySelector("#jump-disputes-link")?.addEventListener("click", () => {
    ctx.closeMatchDrawer();
    ctx.navigate("disputes");
  });

  drawerEl.querySelector("#drawer-start-btn")?.addEventListener("click", async () => {
    try {
      await api.post(`/api/matches/${matchId}/start`, {});
      ctx.toast(`场次 ${m.match_code} 已开赛！`);
      await renderMatchDrawer(drawerEl, matchId, ctx);
      ctx.rerender();
    } catch (err) {
      ctx.toast(err.message, "error");
    }
  });

  drawerEl.querySelector("#drawer-agree-score-btn")?.addEventListener("click", async () => {
    try {
      await api.post(`/api/matches/${matchId}/scores`, {
        score_a: otherSub.score_a,
        score_b: otherSub.score_b,
        game_scores: otherSub.game_scores || "",
        note: "核对一致，确认对方提报比分",
      });
      ctx.toast("双方比分一致，成绩已正式确认并自动晋级！");
      await renderMatchDrawer(drawerEl, matchId, ctx);
      ctx.rerender();
    } catch (err) {
      ctx.toast(err.message, "error");
    }
  });

  drawerEl.querySelector("#drawer-score-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const payload = isBestOf3
      ? { game_scores: fd.get("game_scores"), note: fd.get("note") || "" }
      : { score_a: Number(fd.get("score_a")), score_b: Number(fd.get("score_b")), note: fd.get("note") || "" };
    try {
      const updated = await api.post(`/api/matches/${matchId}/scores`, payload);
      if (updated.status === "disputed") {
        ctx.toast("双方比分不一致，已保留双份记录并进入「争议中」等待裁判核实！", "error");
      } else if (updated.status === "completed") {
        ctx.toast("双方比分一致，成绩正式确认并更新下一轮对阵！");
      } else {
        ctx.toast("已提交本方比分，等待对手确认（下一轮保持待定）。");
      }
      await renderMatchDrawer(drawerEl, matchId, ctx);
      ctx.rerender();
    } catch (err) {
      ctx.toast(err.message, "error");
    }
  });

  drawerEl.querySelector("#drawer-adjudicate-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const payload = isBestOf3
      ? { game_scores: fd.get("game_scores"), ruling_note: fd.get("ruling_note") }
      : { score_a: Number(fd.get("score_a")), score_b: Number(fd.get("score_b")), ruling_note: fd.get("ruling_note") };
    try {
      await api.post(`/api/matches/${matchId}/adjudicate`, payload);
      ctx.toast("争议裁决生效，胜方已晋级下一轮！");
      await renderMatchDrawer(drawerEl, matchId, ctx);
      ctx.rerender();
    } catch (err) {
      ctx.toast(err.message, "error");
    }
  });

  drawerEl.querySelector("#drawer-forfeit-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await api.post(`/api/matches/${matchId}/forfeit`, {
        forfeiting_side: mySide || fd.get("forfeiting_side"),
        reason: fd.get("reason"),
      });
      ctx.toast("弃权登记完成，对手已自动晋级！");
      await renderMatchDrawer(drawerEl, matchId, ctx);
      ctx.rerender();
    } catch (err) {
      ctx.toast(err.message, "error");
    }
  });

  drawerEl.querySelector("#drawer-appeal-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      const res = await api.post(`/api/matches/${matchId}/appeals`, { reason: fd.get("reason") });
      ctx.toast(
        res.next_round_started
          ? "申诉已提交：检测到下一轮已开赛，已升级交由组织者专项裁决！"
          : "申诉已提交：下一轮尚未开赛，已进入复核流程。"
      );
      await renderMatchDrawer(drawerEl, matchId, ctx);
      ctx.rerender();
    } catch (err) {
      ctx.toast(err.message, "error");
    }
  });
}
