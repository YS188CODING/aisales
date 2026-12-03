// Shared helpers for every page: API calls, translation, formatting, layout.
const I18N = {
  en: {
    today: "Today", customers: "Customers", projects: "Projects", dashboard: "Dashboard", admin: "Admin",
    logout: "Log out", save: "Save", cancel: "Cancel", add: "Add", search: "Search",
    SUSPECT: "Suspect", POTENTIAL: "Potential", APPROACH: "Approach", ACTIVE: "Active", CHURNED: "Churned",
    ALL: "All", OPEN: "Open", WON: "Won", LOST: "Lost",
    A: "A · Current business", B: "B · New project", C: "C · New customer",
    nothing_today: "Nothing urgent today. Use the time to open a new customer lead.",
    my_day: "My day", team_day: "Team", new_customer: "New customer", new_project: "New project",
    owner: "Owner", pool: "Public pool", claim: "Claim", open_projects: "open projects",
    contacts: "Contacts", activities: "Activities", orders: "ERP orders", log_activity: "Log activity",
    advance: "Move to stage", mark_lost: "Mark lost", gate_ok: "All evidence is in.", gate_missing: "Still missing for stage",
    history: "Stage history", details: "Details", ai_note: "Dictate or paste visit notes",
    ai_draft: "Draft with AI", use_draft: "Use this draft", evidence: "Source", risks: "Risks",
    repeat: "Repeat business (renewal of something this customer already buys)",
    score: "Score", revenue: "Revenue", le: "Latest estimate", target: "Target", weighted: "Weighted pipeline",
    win_rate: "Win rate", funnel: "Funnel", lost_reasons: "Lost reasons", days: "days",
    no_customers: "No customers here. Add one with \"New customer\", or claim one from the public pool.",
    no_projects: "No projects here. Open a customer and tap \"New project\".",
    no_acts: "No activity yet. Log the first visit or call.",
    churn: "Mark churned", next_step: "Next step", next_date: "Next step date", consensus: "Customer agreed",
    summary: "Summary", type: "Type", project: "Project", none: "None",
  },
  zh: {
    today: "今日", customers: "客户", projects: "项目", dashboard: "看板", admin: "管理",
    logout: "退出", save: "保存", cancel: "取消", add: "添加", search: "搜索",
    SUSPECT: "公海", POTENTIAL: "潜在", APPROACH: "接洽", ACTIVE: "交易", CHURNED: "流失",
    ALL: "全部", OPEN: "进行中", WON: "成交", LOST: "丢单",
    A: "A · 现有业务", B: "B · 新项目", C: "C · 新客户",
    nothing_today: "今天没有紧急事项，去开发一个新客户吧。",
    my_day: "我的", team_day: "团队", new_customer: "新建客户", new_project: "新建项目",
    owner: "负责人", pool: "公海", claim: "认领", open_projects: "个进行中项目",
    contacts: "联系人", activities: "跟进记录", orders: "ERP 订单", log_activity: "记录跟进",
    advance: "推进到", mark_lost: "标记丢单", gate_ok: "证据已齐。", gate_missing: "推进还缺",
    history: "阶段历史", details: "详细信息", ai_note: "语音或粘贴拜访笔记",
    ai_draft: "AI 生成草稿", use_draft: "使用此草稿", evidence: "原文依据", risks: "风险",
    repeat: "复购业务（客户已在购买的产品续单）",
    score: "得分", revenue: "已实现收入", le: "最新预估", target: "目标", weighted: "加权管线",
    win_rate: "赢单率", funnel: "漏斗", lost_reasons: "丢单原因", days: "天",
    no_customers: "这里还没有客户。点「新建客户」，或从公海认领。",
    no_projects: "这里还没有项目。打开一个客户，点「新建项目」。",
    no_acts: "还没有跟进记录，记下第一次拜访或电话吧。",
    churn: "标记流失", next_step: "下一步", next_date: "下一步日期", consensus: "客户认可",
    summary: "摘要", type: "类型", project: "项目", none: "无",
  },
};

const App = { me: null, cfg: null, lang: "en" };
const t = (k) => (I18N[App.lang] && I18N[App.lang][k]) || I18N.en[k] || k;
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const qs = (k) => new URLSearchParams(location.search).get(k);
const $ = (sel) => document.querySelector(sel);

function money(v, cur) {
  if (v === null || v === undefined) return "—";
  const n = Number(v);
  const s = Math.abs(n) >= 1e6 ? (n / 1e6).toFixed(2) + "M" : Math.abs(n) >= 1e3 ? (n / 1e3).toFixed(0) + "k" : n.toFixed(0);
  return (cur || App.cfg?.currency || "") + " " + s;
}
const pct = (v) => (v === null || v === undefined ? "—" : Math.round(v * 100) + "%");
const fmtDate = (d) => (d ? String(d).slice(0, 10) : "");

function toast(msg) {
  const el = document.createElement("div");
  el.className = "toast";
  el.textContent = msg;
  document.body.appendChild(el);
  setTimeout(() => el.remove(), 3500);
}

async function api(method, path, body) {
  const opt = { method, headers: {} };
  if (body instanceof FormData) opt.body = body;
  else if (body !== undefined) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
  const r = await fetch(path, opt);
  if (r.status === 401) { location.href = "/login?next=" + encodeURIComponent(location.pathname + location.search); throw new Error("login"); }
  const ct = r.headers.get("content-type") || "";
  const data = ct.includes("json") ? await r.json() : await r.text();
  if (!r.ok) {
    const d = data && data.detail;
    const err = new Error(typeof d === "string" ? d : (d && d.message) || "Error " + r.status);
    err.detail = d;
    throw err;
  }
  return data;
}

function stageName(code) {
  const st = App.cfg.stages.find((s) => s.code === code);
  return st ? st.name : code;
}

function stageBar(p) {
  const codes = App.cfg.stages.map((s) => s.code);
  const cur = codes.indexOf(p.stage);
  return `<div class="stagebar ${p.status === "LOST" ? "lost" : ""}">` + App.cfg.stages.map((s, i) =>
    `<div class="${i < cur || p.status === "WON" ? "done" : i === cur ? "cur" : ""}">${esc(s.code)}</div>`).join("") + "</div>";
}

async function shell(active, title) {
  [App.me, App.cfg] = await Promise.all([api("GET", "/api/me"), api("GET", "/api/config")]);
  App.lang = App.me.lang || "en";
  document.title = title ? `${t(title)} · ${App.cfg.company}` : App.cfg.company;
  const tabs = [["today", "☀"], ["accounts", "🏢"], ["projects", "📈"], ["dashboard", "📊"]];
  if (App.me.role === "ADMIN") tabs.push(["admin", "⚙"]);
  document.body.insertAdjacentHTML("afterbegin", `
    <header class="top"><h1>${esc(App.cfg.company)}</h1>
      <span class="muted" style="color:#dfe7f7">${esc(App.me.name)}</span>
      <select id="langSel"><option value="en">EN</option><option value="zh">中文</option></select>
      <button id="logoutBtn">${t("logout")}</button></header>`);
  document.body.insertAdjacentHTML("beforeend", `<nav class="tabs">${tabs.map(([k, icon]) =>
    `<a href="/${k}.html" class="${k === active ? "on" : ""}"><b>${icon}</b>${t(k === "accounts" ? "customers" : k)}</a>`).join("")}</nav>`);
  $("#langSel").value = App.lang;
  $("#langSel").onchange = async (e) => { await api("POST", "/api/me/lang", { lang: e.target.value }); location.reload(); };
  $("#logoutBtn").onclick = async () => { await api("POST", "/auth/logout"); location.href = "/login"; };
}

function options(list, selected, labelFn) {
  return list.map((v) => {
    const val = typeof v === "object" ? v.code ?? v.id ?? v.key : v;
    const lab = labelFn ? labelFn(v) : typeof v === "object" ? v.name ?? v.label : v;
    return `<option value="${esc(val)}" ${String(val) === String(selected ?? "") ? "selected" : ""}>${esc(lab)}</option>`;
  }).join("");
}

function openDialog(html, onSubmit) {
  const d = document.createElement("dialog");
  d.innerHTML = `<form method="dialog">${html}
    <div class="row" style="margin-top:14px;justify-content:flex-end">
      <button type="button" class="ghost" data-x>${t("cancel")}</button><button type="submit">${t("save")}</button></div></form>`;
  document.body.appendChild(d);
  d.querySelector("[data-x]").onclick = () => d.close();
  d.addEventListener("close", () => d.remove());
  d.querySelector("form").onsubmit = async (e) => {
    e.preventDefault();
    const data = Object.fromEntries(new FormData(e.target).entries());
    try { await onSubmit(data, d); d.close(); } catch (err) { if (err.message !== "keep") toast(err.message); }
  };
  d.showModal();
  return d;
}

// Log an activity, optionally drafted by AI from free text. AI output is shown
// with its source sentence; nothing is saved until the rep presses Save.
function activityDialog({ account_id, project_id, projects = [], onSaved }) {
  let draftId = null, suggested = {};
  const d = openDialog(`
    <h2>${t("log_activity")}</h2>
    <label>${t("ai_note")}</label>
    <textarea id="aiText" placeholder="e.g. Visited Mr. Li today. Samples passed the 300 C test. Competitor X quoted lower. Next week send final quote."></textarea>
    <div class="row"><button type="button" class="ghost" id="aiBtn">✨ ${t("ai_draft")}</button>
      <span class="muted" id="aiMode"></span></div>
    <div id="aiOut"></div>
    <div class="grid2">
      <div><label>${t("type")}</label><select name="type">${options(App.cfg.activity_types, "VISIT")}</select></div>
      <div><label>${t("project")}</label><select name="project_id"><option value="">${t("none")}</option>
        ${options(projects.filter(p => p.status === "OPEN"), project_id, p => p.name)}</select></div>
    </div>
    <label>${t("summary")}</label><textarea name="summary" required></textarea>
    <label>${t("consensus")}</label><input name="consensus">
    <div class="grid2"><div><label>${t("next_step")}</label><input name="next_step"></div>
      <div><label>${t("next_date")}</label><input name="next_date" type="date"></div></div>
    <div id="applyBox"></div>`,
    async (data) => {
      const body = { account_id, type: data.type, summary: data.summary, consensus: data.consensus || null,
        next_step: data.next_step || null, next_date: data.next_date || null,
        project_id: data.project_id ? Number(data.project_id) : null, ai_draft_id: draftId };
      await api("POST", "/api/activities", body);
      const apply = {};
      document.querySelectorAll("[data-apply]:checked").forEach(c => apply[c.dataset.apply] = suggested[c.dataset.apply]);
      if (body.project_id && Object.keys(apply).length) await api("PATCH", `/api/projects/${body.project_id}`, apply);
      toast("✓"); onSaved && onSaved();
    });
  d.querySelector("#aiBtn").onclick = async () => {
    const text = d.querySelector("#aiText").value.trim();
    if (!text) return;
    const btn = d.querySelector("#aiBtn"); btn.disabled = true;
    try {
      const r = await api("POST", "/api/ai/visit-note", { text });
      draftId = r.draft_id;
      d.querySelector("#aiMode").textContent = r.mode === "ai" ? "AI: " + r.model : (App.lang === "zh" ? "规则模式（未配置 AI 模型）" : "Rule mode (no AI model configured)");
      const f = d.querySelector("form");
      f.summary.value = r.summary || text;
      f.consensus.value = r.consensus || "";
      f.next_step.value = r.next_step || "";
      f.next_date.value = r.next_date || "";
      suggested = Object.fromEntries(Object.entries(r.fields || {}).filter(([, v]) => v));
      const ev = r.evidence || {};
      d.querySelector("#aiOut").innerHTML = (r.risks && r.risks.length ? `<p><span class="tag warn">${t("risks")}</span> ${r.risks.map(esc).join("; ")}</p>` : "");
      d.querySelector("#applyBox").innerHTML = Object.keys(suggested).length ? `<label>${App.lang === "zh" ? "同时更新项目字段（勾选确认）" : "Also update project fields (tick to confirm)"}</label>` +
        Object.entries(suggested).map(([k, v]) => `<div><label style="display:flex;gap:6px;color:var(--ink)"><input type="checkbox" data-apply="${esc(k)}" style="width:auto">
          <b>${esc(App.cfg.builtin_labels[k] || k)}</b>: ${esc(v)}</label>${ev[k] ? `<div class="ev">${t("evidence")}: “${esc(ev[k])}”</div>` : ""}</div>`).join("") : "";
    } catch (e) { toast(e.message); } finally { btn.disabled = false; }
  };
}
