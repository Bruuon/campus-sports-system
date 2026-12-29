import { esc, statusPill } from "./api.js";

/**
 * Renders an interactive Single-Elimination tournament bracket with SVG orthogonal connectors
 * and optional highlighted path (champion path or hovered/selected team path).
 */
export function renderBracket(container, tournament, { highlightTeamId = null, onSelectMatch }) {
  const matches = tournament.matches || [];
  if (!matches.length) {
    container.innerHTML = `
      <div class="alert alert-info" style="margin:0;">
        该赛事尚未抽签生成对阵表。请等待报名确认达到至少 2 支队伍后，由组织者在「赛事与报名」或本页顶部执行抽签。
      </div>
    `;
    return;
  }

  // Group matches by round_number
  const roundsMap = new Map();
  for (const m of matches) {
    if (!roundsMap.has(m.round_number)) {
      roundsMap.set(m.round_number, { roundNumber: m.round_number, roundName: m.round_name, matches: [] });
    }
    roundsMap.get(m.round_number).matches.push(m);
  }
  const rounds = Array.from(roundsMap.values()).sort((a, b) => a.roundNumber - b.roundNumber);

  const activeHighlightTeam = highlightTeamId || tournament.champion_team_id || null;
  const isOnHighlightPath = (m) =>
    activeHighlightTeam &&
    (m.winner_team_id === activeHighlightTeam ||
      m.side_a_team_id === activeHighlightTeam ||
      m.side_b_team_id === activeHighlightTeam);

  const colsHtml = rounds
    .map((r) => {
      const cards = r.matches
        .map((m) => {
          const emptySlot = m.result_type === "bye" ? "轮空" : "待定";
          const aName = m.side_a_team?.name ?? emptySlot;
          const bName = m.side_b_team?.name ?? emptySlot;
          const aWin = m.winner_team_id && m.winner_team_id === m.side_a_team_id;
          const bWin = m.winner_team_id && m.winner_team_id === m.side_b_team_id;
          const forfeit = m.result_type === "forfeit";
          const scoreA = forfeit ? (aWin ? "胜" : "弃权") : m.official_score_a ?? "—";
          const scoreB = forfeit ? (bWin ? "胜" : "弃权") : m.official_score_b ?? "—";
          const pathClass = isOnHighlightPath(m) ? "is-champion-path" : "";

          return `
            <div class="match-node is-${esc(m.status)} ${pathClass}" data-match-id="${m.id}" data-next-id="${m.next_match_id || ""}">
              <div class="match-node-head">
                <span class="match-node-code">${esc(m.match_code)}</span>
                ${statusPill(m.status)}
              </div>
              <div class="match-node-team ${aWin ? "is-winner" : ""} ${!m.side_a_team ? "is-tbd" : ""}">
                <span>${esc(aName)}</span>
                <span class="match-node-score tabular">${scoreA}</span>
              </div>
              <div class="match-node-team ${bWin ? "is-winner" : ""} ${!m.side_b_team ? "is-tbd" : ""}">
                <span>${esc(bName)}</span>
                <span class="match-node-score tabular">${scoreB}</span>
              </div>
              <div class="match-node-foot">
                <span>${esc(m.court_name || "待排场地")}</span>
                <span class="tabular">${esc(m.scheduled_start ? m.scheduled_start.slice(5) : "待排时间")}</span>
              </div>
            </div>
          `;
        })
        .join("");

      return `
        <div class="bracket-round-col">
          <div class="bracket-round-title">
            <span>${esc(r.roundName)}</span>
            <span class="tabular">${r.matches.length} 场</span>
          </div>
          <div class="bracket-round-matches">${cards}</div>
        </div>
      `;
    })
    .join("");

  container.innerHTML = `
    <div class="bracket-stage">
      <svg class="bracket-svg-lines" aria-hidden="true"></svg>
      <div class="bracket-columns">${colsHtml}</div>
    </div>
  `;

  // Bind click events
  container.querySelectorAll(".match-node").forEach((el) => {
    el.addEventListener("click", () => {
      const mid = Number(el.dataset.matchId);
      if (onSelectMatch) onSelectMatch(mid);
    });
  });

  // Draw crisp orthogonal SVG connectors once layout paints
  requestAnimationFrame(() => drawConnectors(container, matches, activeHighlightTeam));
}

function drawConnectors(container, matches, highlightTeamId) {
  const stage = container.querySelector(".bracket-stage");
  const svg = container.querySelector(".bracket-svg-lines");
  if (!stage || !svg) return;

  const stageRect = stage.getBoundingClientRect();
  svg.setAttribute("width", stage.scrollWidth);
  svg.setAttribute("height", stage.scrollHeight);

  const matchById = new Map(matches.map((m) => [m.id, m]));
  const paths = [];

  for (const m of matches) {
    if (!m.next_match_id) continue;
    const fromEl = stage.querySelector(`.match-node[data-match-id="${m.id}"]`);
    const toEl = stage.querySelector(`.match-node[data-match-id="${m.next_match_id}"]`);
    if (!fromEl || !toEl) continue;

    const r1 = fromEl.getBoundingClientRect();
    const r2 = toEl.getBoundingClientRect();

    const x1 = r1.right - stageRect.left;
    const y1 = r1.top + r1.height / 2 - stageRect.top;
    const x2 = r2.left - stageRect.left;
    const y2 = r2.top + r2.height / 2 - stageRect.top;
    const midX = x1 + (x2 - x1) / 2;

    const nextM = matchById.get(m.next_match_id);
    const highlighted =
      highlightTeamId &&
      m.winner_team_id === highlightTeamId &&
      nextM &&
      (nextM.side_a_team_id === highlightTeamId || nextM.side_b_team_id === highlightTeamId);

    const stroke = highlighted ? "#0f7a4d" : "#c7cfc4";
    const width = highlighted ? 2.5 : 1.5;

    paths.push(
      `<path d="M ${x1} ${y1} H ${midX} V ${y2} H ${x2}" fill="none" stroke="${stroke}" stroke-width="${width}" stroke-linecap="round" stroke-linejoin="round" />`
    );
  }

  svg.innerHTML = paths.join("");
}
