const TOKEN_KEY = "campus_sports_auth_token";

export const api = {
  getToken() {
    return localStorage.getItem(TOKEN_KEY);
  },

  setToken(token) {
    if (token) {
      localStorage.setItem(TOKEN_KEY, token);
    } else {
      localStorage.removeItem(TOKEN_KEY);
    }
  },

  async request(path, options = {}) {
    const headers = { "Content-Type": "application/json", ...(options.headers || {}) };
    const token = this.getToken();
    if (token) {
      headers.Authorization = `Bearer ${token}`;
    }
    const res = await fetch(path, { ...options, headers });
    let data = null;
    try {
      data = await res.json();
    } catch {
      data = null;
    }
    if (!res.ok) {
      const err = new Error((data && data.detail) || `请求失败（HTTP ${res.status}）`);
      err.status = res.status;
      err.code = data && data.code;
      err.details = data && data.details;
      throw err;
    }
    return data;
  },

  get(path) {
    return this.request(path, { method: "GET" });
  },

  post(path, body = {}) {
    return this.request(path, { method: "POST", body: JSON.stringify(body) });
  },

  put(path, body = {}) {
    return this.request(path, { method: "PUT", body: JSON.stringify(body) });
  },
};

export const STATUS_LABEL = {
  registration: "报名中",
  ready_for_draw: "待抽签",
  in_progress: "进行中",
  completed: "已结束",
  pending_players: "待定对手",
  scheduled: "待开始",
  pending_confirmation: "待确认",
  disputed: "争议中",
  appealed: "申诉复核中",
  pending_partner: "待搭档确认",
  confirmed: "已确认报名",
  withdrawn: "已撤回",
  rejected: "已驳回",
  open: "待复核",
  upheld: "已改判",
  organizer_ruling: "组织者专项裁决",
};

export const ROLE_LABEL = {
  organizer: "组织者",
  referee: "裁判",
  athlete: "参赛选手",
  spectator: "观众模式",
};

export const ENTRY_MODE_LABEL = {
  singles: "单打",
  doubles: "双打",
};

export const GENDER_RULE_LABEL = {
  any: "不限性别",
  men: "男子组",
  women: "女子组",
  mixed: "混合双打（1男1女）",
};

export const SCORING_LABEL = {
  single_game_21: "一局 21 分制",
  best_of_3_21: "三局两胜（21 分制）",
};

export const RESULT_TYPE_LABEL = {
  normal: "双方确认",
  forfeit: "弃权判负",
  adjudicated: "裁判/组织者裁决",
  bye: "轮空晋级",
};

export function esc(str) {
  if (str === null || str === undefined) return "";
  return String(str)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

export function statusPill(status) {
  const label = STATUS_LABEL[status] || status;
  return `<span class="status-pill st-${esc(status)}">${esc(label)}</span>`;
}
