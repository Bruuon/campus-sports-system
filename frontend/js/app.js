import { api, esc, ROLE_LABEL } from "./api.js";
import { renderHome } from "./views/home.js";
import { renderTournaments } from "./views/tournaments.js";
import { renderBracketView } from "./views/bracketView.js";
import { renderScheduling } from "./views/scheduling.js";
import { renderDisputes } from "./views/disputes.js";
import { renderMatchDrawer } from "./matchDrawer.js";

const ROUTES = {
  home: renderHome,
  tournaments: renderTournaments,
  bracket: renderBracketView,
  scheduling: renderScheduling,
  disputes: renderDisputes,
};

const appRoot = document.getElementById("app-root");
const toastContainer = document.getElementById("toast-container");
const loginModal = document.getElementById("login-modal");
const drawerBackdrop = document.getElementById("match-drawer-backdrop");
const matchDrawer = document.getElementById("match-drawer");

const ctx = {
  user: null,
  currentRoute: "home",
  selectedTournamentId: null,
  selectedScheduleMatchId: null,
  highlightTeamId: null,

  toast(message, type = "info") {
    const el = document.createElement("div");
    el.className = `toast ${type === "error" ? "error" : ""}`;
    el.textContent = message;
    toastContainer.appendChild(el);
    setTimeout(() => el.remove(), 4200);
  },

  updateAlertBadge(count) {
    const badge = document.getElementById("nav-alert-badge");
    if (!badge) return;
    if (count > 0) {
      badge.textContent = String(count);
      badge.classList.remove("hidden");
    } else {
      badge.classList.add("hidden");
    }
  },

  navigate(route) {
    if (!ROUTES[route]) route = "home";
    if (window.location.hash !== `#${route}`) {
      window.location.hash = `#${route}`;
    } else {
      this.rerender();
    }
  },

  async rerender() {
    const hash = window.location.hash.replace("#", "") || "home";
    const route = ROUTES[hash] ? hash : "home";
    this.currentRoute = route;

    document.querySelectorAll(".nav-link").forEach((link) => {
      link.classList.toggle("active", link.dataset.nav === route);
    });

    try {
      await ROUTES[route](appRoot, this);
    } catch (err) {
      appRoot.innerHTML = `<div class="page-shell"><div class="alert alert-danger">页面加载失败：${esc(err.message)}</div></div>`;
    }
  },

  async loginAs(username, password = "demo123") {
    try {
      const res = await api.post("/api/auth/login", { username, password });
      api.setToken(res.token);
      this.user = res.user;
      syncIdentityBar();
      closeLoginModal();
      this.toast(`已切换身份：${res.user.display_name}（${ROLE_LABEL[res.user.role]}）`);
      this.rerender();
    } catch (err) {
      this.toast(err.message, "error");
    }
  },

  async logout() {
    try {
      await api.post("/api/auth/logout", {});
    } catch {
      // ignore
    }
    api.setToken(null);
    this.user = null;
    syncIdentityBar();
    closeLoginModal();
    this.toast("已切换为观众模式（只读公开浏览）。");
    this.rerender();
  },

  openLoginModal,

  async openMatchDrawer(matchId) {
    drawerBackdrop.classList.remove("hidden");
    try {
      await renderMatchDrawer(matchDrawer, matchId, this);
    } catch (err) {
      matchDrawer.innerHTML = `<div class="alert alert-danger">${esc(err.message)}</div>`;
    }
  },

  closeMatchDrawer() {
    drawerBackdrop.classList.add("hidden");
  },
};

function syncIdentityBar() {
  const pill = document.getElementById("identity-role-pill");
  const name = document.getElementById("identity-name");
  if (!ctx.user) {
    pill.className = "role-pill role-spectator";
    pill.textContent = "观众模式";
    name.textContent = "公开浏览";
  } else {
    pill.className = `role-pill role-${ctx.user.role}`;
    pill.textContent = ROLE_LABEL[ctx.user.role] || ctx.user.role;
    name.textContent = ctx.user.display_name;
  }
}

async function openLoginModal() {
  loginModal.classList.remove("hidden");
  const grid = document.getElementById("quick-accounts-grid");
  grid.innerHTML = `<div class="muted">加载演示账号…</div>`;
  try {
    const { users } = await api.get("/api/auth/accounts");
    const featured = users.filter((u) => u.role !== "spectator");
    grid.innerHTML = featured
      .map(
        (u) => `
        <button type="button" class="account-chip" data-login-user="${esc(u.username)}">
          <div style="display:flex; justify-content:space-between; align-items:center; gap:6px;">
            <strong>${esc(u.display_name)}</strong>
            <span class="role-pill role-${esc(u.role)}">${esc(ROLE_LABEL[u.role])}</span>
          </div>
          <small>${esc(u.username)} · ${esc(u.college || "")}${u.gender ? " · " + (u.gender === "M" ? "男" : "女") : ""}</small>
        </button>
      `
      )
      .join("");

    grid.querySelectorAll("[data-login-user]").forEach((btn) => {
      btn.addEventListener("click", () => ctx.loginAs(btn.dataset.loginUser));
    });
  } catch (err) {
    grid.innerHTML = `<div class="alert alert-danger">${esc(err.message)}</div>`;
  }
}

function closeLoginModal() {
  loginModal.classList.add("hidden");
}

// Wire static shell interactions
document.getElementById("identity-trigger")?.addEventListener("click", openLoginModal);
document.getElementById("close-login-modal")?.addEventListener("click", closeLoginModal);
document.getElementById("switch-spectator-btn")?.addEventListener("click", () => ctx.logout());
loginModal.addEventListener("click", (e) => {
  if (e.target === loginModal) closeLoginModal();
});
drawerBackdrop.addEventListener("click", (e) => {
  if (e.target === drawerBackdrop) ctx.closeMatchDrawer();
});

document.getElementById("manual-login-form")?.addEventListener("submit", (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  ctx.loginAs(fd.get("username"), fd.get("password"));
});

window.addEventListener("hashchange", () => ctx.rerender());

// Bootstrap session & initial view
async function init() {
  try {
    const res = await api.get("/api/auth/me");
    ctx.user = res.user;
  } catch {
    ctx.user = null;
  }
  syncIdentityBar();
  await ctx.rerender();
}

init();
