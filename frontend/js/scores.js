import { esc } from "./api.js";

export function officialScore(match) {
  if (match.result_type === "bye") return "轮空";
  if (match.result_type === "forfeit") return "W/O";
  if (match.official_score_a == null || match.official_score_b == null) return "VS";
  return `${match.official_score_a} : ${match.official_score_b}`;
}

export function gameScores(match, scores) {
  if (match.scoring_format !== "best_of_3_21" || !scores || scores === "W/O") return "";
  return `<div class="tabular" style="font-size:12px;">${esc(scores)}</div>`;
}

export function scoreFields(match, prefix = "") {
  if (match.scoring_format === "best_of_3_21") {
    return `
      <label class="field" style="grid-column:1 / span 2;">
        <span>每局比分（甲-乙，逗号分隔）</span>
        <input name="${prefix}game_scores" required placeholder="21-18, 19-21, 21-16" />
      </label>`;
  }
  return ["a", "b"].map((side) => {
    const name = match[`side_${side}_name`] ?? match[`side_${side}_team`]?.name;
    return `
      <label class="field">
        <span>${side === "a" ? "甲" : "乙"}方（${esc(name)}）得分</span>
        <input type="number" name="${prefix}score_${side}" min="0" max="30" required />
      </label>`;
  }).join("");
}

export function readScore(fd, prefix = "") {
  const games = `${prefix}game_scores`;
  if (fd.has(games)) return { [games]: fd.get(games) };
  return {
    [`${prefix}score_a`]: Number(fd.get(`${prefix}score_a`)),
    [`${prefix}score_b`]: Number(fd.get(`${prefix}score_b`)),
  };
}
