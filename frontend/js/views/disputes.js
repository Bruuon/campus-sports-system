import { api, esc, statusPill } from "../api.js";
import { gameScores, officialScore, readScore, scoreFields } from "../scores.js";

export async function renderDisputes(root, ctx) {
  const data = await api.get("/api/disputes-appeals");
  const { disputes, appeals, audit_logs: audits } = data;
  const user = ctx.user;
  const isOrganizer = user?.role === "organizer";
  const isReferee = user?.role === "referee";

  const disputedCount = disputes.filter((d) => d.status === "disputed").length;
  const openAppealsCount = appeals.filter((a) => a.status === "open").length;
  ctx.updateAlertBadge(disputedCount + openAppealsCount);

  const disputesHtml = disputes.length
    ? disputes
        .map((d) => {
          const subA = d.submissions.find((s) => s.submitted_side === "side_a");
          const subB = d.submissions.find((s) => s.submitted_side === "side_b");
          const isDisputed = d.status === "disputed";
          const canAdjudicate =
            isDisputed && (isOrganizer || (isReferee && (!d.referee_id || d.referee_id === user.id)));

          return `
            <div class="card" style="border-left:4px solid ${isDisputed ? "var(--danger)" : "var(--warning)"};">
              <div class="card-header">
                <div>
                  <h3 class="card-title">
                    <span class="tabular">${esc(d.match_code)}</span> · ${esc(d.side_a_name)}（甲） vs ${esc(d.side_b_name)}（乙）
                  </h3>
                  <div class="muted" style="font-size:12.5px; margin-top:2px;">
                    ${esc(d.tournament_name)} · ${esc(d.court_name || "待排场地")} · 当值裁判：${esc(d.referee_name || "未指派")}
                  </div>
                </div>
                <div style="display:flex; gap:8px; align-items:center;">
                  ${statusPill(d.status)}
                  <button class="btn btn-secondary btn-sm" data-open-match="${d.id}">打开详情</button>
                </div>
              </div>

              <div class="sub-compare-grid">
                <div class="sub-box ${isDisputed ? "conflict" : ""}">
                  <div class="section-mini-title">甲方提报（按甲:乙顺序）</div>
                  ${
                    subA
                      ? `
                    <div class="tabular" style="font-size:20px; font-weight:800;">${subA.score_a} : ${subA.score_b}</div>
                    ${gameScores(d, subA.game_scores)}
                    <div style="font-size:12.5px;">主张胜方：<strong>${esc(subA.claimed_winner_name)}</strong></div>
                    <div class="muted" style="font-size:12px;">提交人：${esc(subA.submitted_by_name)} · ${esc(subA.note || "无备注")}</div>
                  `
                      : `<div class="muted">甲方尚未提交</div>`
                  }
                </div>

                <div class="sub-box ${isDisputed ? "conflict" : ""}">
                  <div class="section-mini-title">乙方提报（按甲:乙顺序）</div>
                  ${
                    subB
                      ? `
                    <div class="tabular" style="font-size:20px; font-weight:800;">${subB.score_a} : ${subB.score_b}</div>
                    ${gameScores(d, subB.game_scores)}
                    <div style="font-size:12.5px;">主张胜方：<strong>${esc(subB.claimed_winner_name)}</strong></div>
                    <div class="muted" style="font-size:12px;">提交人：${esc(subB.submitted_by_name)} · ${esc(subB.note || "无备注")}</div>
                  `
                      : `<div class="muted">等待乙方确认或提报（下一轮席位保持「待定」）</div>`
                  }
                </div>
              </div>

              ${
                canAdjudicate
                  ? `
                <form class="adjudicate-inline-form" data-match-id="${d.id}">
                  <div class="section-mini-title">裁判核实并录入正式裁决比分（甲:乙）</div>
                  <div class="form-row-3">
                    ${scoreFields(d)}
                    <div class="field field-align-end">
                      <button type="submit" class="btn btn-danger">确认裁决并更新晋级</button>
                    </div>
                  </div>
                  <label class="field" style="margin-bottom:0;">
                    <span>裁决与现场核实说明（必填，写入留痕日志）</span>
                    <input name="ruling_note" required placeholder="例如：核对裁判记分表与司线记录，确认末球压线有效，甲方 21:19 胜。" />
                  </label>
                </form>
              `
                  : isDisputed
                  ? `<div class="alert alert-warning" style="margin-bottom:0;">争议未解决前，下一轮对应席位保持「待定」。请切换为当值裁判（${esc(d.referee_name || "裁判")}）或组织者进行核实裁决。</div>`
                  : ""
              }
            </div>
          `;
        })
        .join("")
    : `<div class="card"><div class="alert alert-success" style="margin:0;">当前没有待裁决的比分争议或待确认场次。</div></div>`;

  const appealsHtml = appeals.length
    ? appeals
        .map((a) => {
          const isOpen = a.status === "open";
          const canResolve = isOpen && (isOrganizer || (isReferee && !a.next_round_started));
          const reviewHint = a.next_round_started
            ? `下一轮 ${esc(a.next_match_code)} 已开赛。组织者可单独更正比分。改判胜方时，系统将重置受影响的后续场次。`
            : a.next_match_code
            ? "下一轮尚未开赛。裁判或组织者可复核成绩，改判胜方后系统会同步更新晋级名单。"
            : "决赛可由裁判或组织者复核。改判胜方后系统会同步更新冠军。";

          return `
            <div class="card">
              <div class="card-header">
                <div>
                  <h3 class="card-title">
                    申诉 #${a.id} · ${esc(a.match_code)}（${esc(a.side_a_name)} vs ${esc(a.side_b_name)}）
                  </h3>
                  <div class="muted" style="font-size:12.5px; margin-top:2px;">
                    ${esc(a.tournament_name)} · 申诉人：${esc(a.filed_by_name)}（${esc(a.filed_by_team_name || "")}）
                    ${isOpen ? ` · 原判 ${esc(officialScore(a))}（胜方 ${esc(a.winner_team_name)}）${gameScores(a, a.official_game_scores)}` : ""}
                  </div>
                </div>
                ${statusPill(a.status)}
              </div>

              ${isOpen ? `<div class="alert ${a.next_round_started ? "alert-danger" : "alert-info"}">${reviewHint}</div>` : ""}

              <p style="margin:0 0 12px;"><strong>申诉理由：</strong>${esc(a.reason)}</p>

              ${
                !isOpen
                  ? `<div class="alert alert-success" style="margin-bottom:0;"><strong>复核结论（${esc(a.resolved_by_name)}）：</strong>${esc(a.resolution_note)}</div>`
                  : canResolve
                  ? `
                <form class="resolve-appeal-form" data-appeal-id="${a.id}" data-next-started="${a.next_round_started ? "1" : "0"}">
                  <div class="form-grid-2">
                    <label class="field">
                      <span>复核处理方式</span>
                      <select name="decision" class="appeal-decision-select">
                        <option value="reject">驳回申诉，维持原判</option>
                        <option value="uphold">${a.next_round_started ? "更正比分，维持胜方" : "申诉成立，更正比赛成绩"}</option>
                        ${a.next_round_started ? `
                          <option value="record_ruling">维持原判，记录专项复核意见</option>
                          <option value="void_and_reset_next">改判胜方并重置受影响的后续场次</option>
                        ` : ""}
                      </select>
                    </label>
                    <label class="field">
                      <span>裁决说明（必填，记入档案）</span>
                      <input name="resolution_note" required placeholder="说明复核依据与处理结果" />
                    </label>
                  </div>
                  <div class="form-grid-2 revised-score-fields hidden">
                    ${scoreFields(a, "revised_")}
                  </div>
                  <button type="submit" class="btn btn-dark btn-sm">提交复核裁决</button>
                </form>
              `
                  : `<div class="alert alert-warning" style="margin-bottom:0;">${a.next_round_started ? "下一轮已开赛，请切换为组织者身份处理该申诉。" : "请切换为裁判或组织者身份复核该申诉。"}</div>`
              }
            </div>
          `;
        })
        .join("")
    : `<div class="card"><p class="muted" style="margin:0;">当前暂无赛后申诉。参赛选手可在双方参赛且已结束的场次详情中提交申诉。</p></div>`;

  root.innerHTML = `
    <div class="page-shell">
      <div class="page-header">
        <div>
          <h1>争议裁决与申诉复核中心</h1>
          <p>处理双端比分不一致争议与赛后申诉，完整保留双方原始提交记录与组织者修改留痕。</p>
        </div>
      </div>

      <div class="section-header" style="margin-top:0;">
        <h2>一、比分争议与待确认场次（${disputes.length}）</h2>
      </div>
      ${disputesHtml}

      <div class="section-header">
        <h2>二、赛后申诉复核（${appeals.length}）</h2>
      </div>
      ${appealsHtml}

      <div class="section-header">
        <h2>三、全局赛务与裁决审计留痕</h2>
      </div>
      <div class="card">
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>时间</th>
                <th>赛事 / 场次</th>
                <th>操作人</th>
                <th>事件摘要</th>
              </tr>
            </thead>
            <tbody>
              ${audits
                .slice(0, 20)
                .map(
                  (l) => `
                <tr>
                  <td class="tabular muted" style="white-space:nowrap;">${esc(l.created_at)}</td>
                  <td>${esc(l.tournament_name || "")} ${l.match_code ? `<code>${esc(l.match_code)}</code>` : ""}</td>
                  <td>${esc(l.actor_name || "系统")}</td>
                  <td>${esc(l.summary)}</td>
                </tr>
              `
                )
                .join("")}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  `;

  root.querySelectorAll("[data-open-match]").forEach((btn) => {
    btn.addEventListener("click", () => ctx.openMatchDrawer(Number(btn.dataset.openMatch)));
  });

  root.querySelectorAll(".adjudicate-inline-form").forEach((form) => {
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const matchId = Number(form.dataset.matchId);
      const fd = new FormData(form);
      try {
        await api.post(`/api/matches/${matchId}/adjudicate`, {
          ...readScore(fd),
          ruling_note: fd.get("ruling_note"),
        });
        ctx.toast("争议裁决完成，正式成绩已生效并更新下一轮晋级名单！");
        ctx.rerender();
      } catch (err) {
        ctx.toast(err.message, "error");
      }
    });
  });

  root.querySelectorAll(".resolve-appeal-form").forEach((form) => {
    const select = form.querySelector(".appeal-decision-select");
    const scoreBox = form.querySelector(".revised-score-fields");
    const syncVisibility = () => {
      const needsScore = select.value === "uphold" || select.value === "void_and_reset_next";
      scoreBox.classList.toggle("hidden", !needsScore);
      scoreBox.querySelectorAll("input").forEach((input) => {
        input.disabled = !needsScore;
      });
    };
    select.addEventListener("change", syncVisibility);
    syncVisibility();

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const appealId = Number(form.dataset.appealId);
      const fd = new FormData(form);
      const decision = fd.get("decision");
      const payload = {
        decision,
        resolution_note: fd.get("resolution_note"),
      };
      if (decision === "uphold" || decision === "void_and_reset_next") {
        Object.assign(payload, readScore(fd, "revised_"));
      }
      try {
        await api.post(`/api/appeals/${appealId}/resolve`, payload);
        ctx.toast("申诉复核已完成并写入审计日志！");
        ctx.rerender();
      } catch (err) {
        ctx.toast(err.message, "error");
        if (form.dataset.nextStarted === "0" && ["ORGANIZER_REQUIRED", "NEXT_ROUND_STARTED"].includes(err.code)) {
          ctx.rerender();
        }
      }
    });
  });
}
