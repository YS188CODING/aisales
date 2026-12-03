// Shared helpers for every page: API, words (zh/en), money, header, bottom nav, sheets, voice.
// Page code uses t("key") for words; data (customer names, models) is shown as entered.
const WORDS = {
  board: ["看板", "Board"], customers: ["客户", "Customers"], leads: ["商机", "Leads"], visits: ["拜访", "Visits"],
  me: ["我的", "Me"], rank: ["排行榜", "Ranking"], admin: ["管理", "Admin"],
  save: ["SAVE 保存", "Save"], edit: ["EDIT 编辑", "Edit"], submit: ["提交", "Submit"], cancel: ["取消", "Cancel"],
  close: ["关闭", "Close"], all: ["全部", "All"], me_scope: ["我", "Me"], team: ["团队", "Team"],
  new_lead: ["＋ 新建商机", "+ New lead"], new_customer: ["新增客户", "New customer"],
  new_pool: ["＋ 新建公海", "+ To pool"], new_potential: ["＋ 新建潜在", "+ Potential"],
  claim: ["认领", "Claim"], assign: ["指派", "Assign"], file: ["建档案", "Profile"], to_lead: ["转接触", "Start lead"],
  add_visit: ["记拜访", "Plan visit"], churn: ["登记流失", "Churned"], invalid: ["无效", "Invalid"],
  reopen: ["恢复", "Reopen"], see_leads: ["看商机", "Leads"], open: ["详情 →", "Open →"], go: ["去处理", "Go"],
  customer: ["客户", "Customer"], bu: ["业务", "Line"], status: ["商机状态", "Stage"], lead_name: ["商机名", "Lead name"],
  contact: ["联系人", "Contact"], amount: ["预估金额", "Amount"], detail: ["商机详情（必填）", "Lead details (required)"],
  owner: ["负责人", "Owner"], days: ["天", "days"], stuck: ["逾期", "overdue"], reason: ["原因", "Reason"],
  note: ["备注", "Note"], lost: ["丢单", "Lost"], next_step: ["下一步", "Next step"],
  type_in: ["⌨ 手动输入", "⌨ Type"], voice: ["🎙 语音转文字", "🎙 Voice"], listening: ["■ 停止（听着…）", "■ Stop (listening…)"],
  no_voice: ["这个浏览器不支持语音，请用键盘输入", "Voice not supported here, please type"],
  keywords: ["关键词", "Keywords"], facts: ["可结构化", "Possible fields"],
  saved: ["已保存", "Saved"], logout: ["退出登录", "Log out"], language: ["界面语言", "Language"],
  winrate: ["WINRATE", "WIN RATE"], lostrate: ["LOST", "LOST"], d3090: ["30 → 90", "30 → 90"],
  plan: ["计划", "Plan"], record: ["记录", "Record"], checkin: ["✓ 打卡", "✓ Check in"], write_record: ["写记录", "Write record"],
  edit_plan: ["改计划", "Edit plan"], del_plan: ["删计划", "Delete"], add_plan: ["＋ 添加计划", "+ Add plan"],
  consensus: ["共识", "Consensus"], support: ["需要支持", "Support needed"],
};
const App = { me: null, cfg: null, lang: "zh" };
const t = (k) => { const w = WORDS[k]; return w ? (App.lang === "en" ? w[1] : w[0]) : k; };
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const qs = (k) => new URLSearchParams(location.search).get(k);
const $ = (sel) => document.querySelector(sel);
const DASH = "—";

// money in the base currency: 12.5万 in Chinese, 125k in English. Missing = "—"
function money(v) {
  if (v === null || v === undefined || v === "") return DASH;
  const n = Number(v);
  if (App.lang === "en") return Math.abs(n) >= 1e6 ? (n / 1e6).toFixed(2) + "M" : Math.abs(n) >= 1e3 ? Math.round(n / 1e3) + "k" : String(Math.round(n));
  return Math.abs(n) >= 1e4 ? (n / 1e4).toFixed(n >= 1e6 ? 0 : 1).replace(/\.0$/, "") + "万" : String(Math.round(n));
}
const yuan = (v) => (v === null || v === undefined ? DASH : (App.cfg?.currency === "CNY" ? "¥" : "") + money(v));
const pct = (v) => (v === null || v === undefined ? DASH : Math.round(v * 100) + "%");
const stageColor = (code) => `var(--s-${code === "LOST" ? "LOST" : code})`;
const stageName = (code) => (App.cfg?.stages.find((s) => s.code === code) || {}).name || (code === "LOST" ? t("lost") : code);
const badge = (code) => code ? `<span class="badge" style="background:${stageColor(code)}">${esc(code === "LOST" ? "CLOSE" : code)} · ${esc(stageName(code))}</span>` : "";

function toast(msg) {
  const el = document.createElement("div");
  el.className = "toast"; el.setAttribute("role", "status"); el.textContent = msg;
  document.body.appendChild(el);
  setTimeout(() => el.remove(), 3800);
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
    const err = new Error(typeof d === "string" ? d : (d && d.message) || (Array.isArray(d) ? d.map((x) => x.msg).join("; ") : "出错了 Error"));
    err.missing = (d && d.missing) || [];
    err.data = d;
    throw err;
  }
  return data;
}

const ICONS = {
  board: '<path d="M5 3h14v18H5zM8 7h8M8 11h8M8 15h5"/>',
  customers: '<path d="M3 21V9l9-6 9 6v12M9 21v-6h6v6"/>',
  leads: '<path d="M3 4h18l-7 9v6l-4 2v-8z"/>',
  visits: '<path d="M12 21s7-6.3 7-12a7 7 0 1 0-14 0c0 5.7 7 12 7 12z"/><circle cx="12" cy="9" r="2.5"/>',
  me: '<circle cx="12" cy="8" r="4"/><path d="M4 21c1.5-4 4.5-6 8-6s6.5 2 8 6"/>',
};

// Header + bottom nav. opts: {sub, back, active}
async function boot(title, opts = {}) {
  [App.me, App.cfg] = await Promise.all([api("GET", "/api/me"), api("GET", "/api/config")]);
  App.lang = App.me.lang || "zh";
  document.documentElement.lang = App.lang === "en" ? "en" : "zh";
  const head = document.createElement("header");
  head.className = "top";
  head.innerHTML = `<div class="row1">
      ${opts.back ? `<a class="back" href="${esc(opts.back)}" onclick="if(history.length>1){history.back();return false}">‹ ${App.lang === "en" ? "Back" : "返回"}</a>` : ""}
      <h1>${esc(typeof title === "function" ? title() : title)}</h1>
      <div class="lang" role="group" aria-label="Language">
        <button data-l="zh" class="${App.lang !== "en" ? "on" : ""}">中</button><button data-l="en" class="${App.lang === "en" ? "on" : ""}">EN</button>
      </div></div>
    <div class="sub" id="sub">${esc(opts.sub || "")}</div>`;
  document.body.prepend(head);
  head.querySelectorAll(".lang button").forEach((b) => b.onclick = async () => {
    await api("POST", "/api/me/lang", { lang: b.dataset.l }); location.reload();
  });
  const nav = document.createElement("nav");
  nav.className = "bottom";
  nav.setAttribute("aria-label", "Main");
  nav.innerHTML = ["board", "customers", "leads", "visits", "me"].map((k) =>
    `<a href="/${k}.html" class="${opts.active === k ? "on" : ""}" ${opts.active === k ? 'aria-current="page"' : ""}>
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" aria-hidden="true">${ICONS[k]}</svg>${t(k)}</a>`).join("");
  document.body.appendChild(nav);
}
const setSub = (s) => { const el = $("#sub"); if (el) el.textContent = s; };

// Bottom sheet. Returns {el, close}
function sheet(html) {
  const bg = document.createElement("div");
  bg.className = "sheet-bg";
  bg.innerHTML = `<div class="sheet" role="dialog" aria-modal="true">${html}</div>`;
  document.body.appendChild(bg);
  const close = () => bg.remove();
  bg.addEventListener("click", (e) => { if (e.target === bg) close(); });
  bg.querySelectorAll("[data-close]").forEach((b) => b.onclick = close);
  const first = bg.querySelector("input,select,textarea");
  if (first) setTimeout(() => first.focus(), 50);
  return { el: bg.querySelector(".sheet"), close };
}

// A reason picker for the three exits (PROCESS R3): returns {reason, note} or null
function askReason(title, reasons) {
  return new Promise((resolve) => {
    const sh = sheet(`<h2>${esc(title)}</h2>
      <label>${t("reason")}</label><select id="rs">${reasons.map((r) => `<option>${esc(r)}</option>`).join("")}</select>
      <label>${t("note")}</label><textarea id="rn" placeholder="${App.lang === "en" ? "One sentence: what happened" : "一句话说清楚发生了什么"}"></textarea>
      <div class="grid2" style="margin-top:12px"><button class="ghost" data-close>${t("cancel")}</button><button id="ok">${t("submit")}</button></div>`);
    sh.el.querySelector("[data-close]").addEventListener("click", () => resolve(null));
    sh.el.querySelector("#ok").onclick = () => { const v = { reason: sh.el.querySelector("#rs").value, note: sh.el.querySelector("#rn").value }; sh.close(); resolve(v); };
  });
}

// Voice to text into a textarea (browser speech recognition). Never pretends to work.
function voiceButton(btn, textarea, onDone) {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  let rec = null;
  btn.onclick = () => {
    if (!SR) { toast(t("no_voice")); textarea.focus(); return; }
    if (rec) { rec.stop(); return; }
    rec = new SR();
    rec.lang = App.lang === "en" ? "en-US" : "zh-CN";
    rec.continuous = true; rec.interimResults = false;
    const base = textarea.value;
    let said = "";
    rec.onresult = (e) => { for (let i = e.resultIndex; i < e.results.length; i++) said += e.results[i][0].transcript; textarea.value = (base ? base + " " : "") + said; };
    rec.onend = () => { rec = null; btn.textContent = t("voice"); btn.classList.remove("red"); onDone && onDone(); };
    rec.onerror = () => toast(t("no_voice"));
    rec.start();
    btn.textContent = t("listening"); btn.classList.add("red");
  };
}

// Keyword hints while typing (rule-based, only hints, never saved)
function keywordHints(textarea, out) {
  let timer;
  const run = async () => {
    const r = await api("GET", "/api/keywords?text=" + encodeURIComponent(textarea.value));
    const f = Object.entries(r.facts).map(([k, v]) => `${k}「${esc(v)}」`).join(" ");
    out.innerHTML = (r.keywords.length ? `${t("keywords")}：${r.keywords.map((k) => `<span class="chip">${esc(k)}</span>`).join(" ")}` : "") +
      (f ? ` ｜ ${t("facts")}：${f}` : "");
  };
  textarea.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(run, 350); });
  return run;
}

const localTime = (iso) => iso ? new Date(/Z|[+-]\d\d:\d\d$/.test(iso) ? iso : iso + "Z").toTimeString().slice(0, 5) : "";
const daysAgo = (iso) => Math.floor((Date.now() - new Date(iso)) / 864e5);
const fmtDate = (d) => (d ? String(d).slice(5, 10) : DASH);

// New lead: at most 6 fields (PROCESS R6). Only customer + details are required.
async function newLeadSheet(customerId) {
  const L = (zh, en) => App.lang === "en" ? en : zh;
  const opts = await api("GET", "/api/customers/options");
  if (!opts.length) { toast(L("先新增一个客户", "Add a customer first")); return; }
  const sh = sheet(`<h2>${L("新建商机", "New lead")}</h2>
    <div class="grid3">
      <div><label>${t("customer")}</label><select id="c">${opts.map((o) => `<option value="${o.id}" ${o.id == customerId ? "selected" : ""}>${esc(o.name)}</option>`).join("")}</select></div>
      <div><label>${t("bu")}</label><select id="bu">${App.cfg.business_units.map((b) => `<option value="${b.code}">${esc(b.name)}</option>`).join("")}</select></div>
      <div><label>${t("status")}</label><select disabled><option>START · ${esc(stageName("START"))}</option></select></div>
      <div><label>${t("lead_name")}</label><input id="n" placeholder="${L("可省，默认取首句", "Optional")}"></div>
      <div><label>${t("contact")}</label><input id="ct" placeholder="${L("客户方对接人", "Customer contact")}"></div>
      <div><label>${t("amount")}（${esc(App.cfg.currency)}）</label><input id="a" type="number" inputmode="decimal" min="0" placeholder="${L("可省，事后再补", "Optional")}"></div>
    </div>
    <label>${t("detail")}</label>
    <div style="position:relative"><div class="row" style="position:absolute;right:8px;top:6px"><button type="button" class="sm ghost" id="vb">${t("voice")}</button></div>
      <textarea id="d" style="padding-top:40px;min-height:120px" placeholder="${L("例：医药瓶标 UV 固化，年用量 200 万片，客户要单价降到 0.18 元，本周寄样测能量", "e.g. needs UV curing for pharma labels, 2M pcs a year, wants a sample this week")}"></textarea></div>
    <div class="muted small" id="kw" style="margin-top:4px"></div>
    <div class="grid2" style="margin-top:12px"><button class="ghost" data-close>${t("cancel")}</button><button id="ok">${t("submit")}</button></div>`);
  const d = sh.el.querySelector("#d");
  const run = keywordHints(d, sh.el.querySelector("#kw"));
  voiceButton(sh.el.querySelector("#vb"), d, run);
  sh.el.querySelector("#ok").onclick = async () => {
    if (!d.value.trim()) { toast(L("商机详情必填：写一句客户要什么", "Lead details are required")); d.focus(); return; }
    const a = sh.el.querySelector("#a").value;
    try {
      const r = await api("POST", "/api/leads", { customer_id: +sh.el.querySelector("#c").value, business_unit: sh.el.querySelector("#bu").value,
        name: sh.el.querySelector("#n").value || null, contact_name: sh.el.querySelector("#ct").value || null,
        amount: a === "" ? null : +a, detail: d.value });
      toast(`${r.code} ${L("已建", "created")} ${r.keywords.length ? "· " + r.keywords.join(" ") : ""}`);
      location.href = "/lead.html?id=" + r.id;
    } catch (e) { toast(e.message); }
  };
}

// Plan a visit: customer, (lead), day, time, purpose
async function planSheet(customerId, onDone) {
  const L = (zh, en) => App.lang === "en" ? en : zh;
  const opts = await api("GET", "/api/customers/options");
  if (!opts.length) { toast(L("先新增一个客户", "Add a customer first")); return; }
  const today = new Date().toISOString().slice(0, 10);
  const sh = sheet(`<h2>${L("添加拜访计划", "Plan a visit")}</h2>
    <label>${t("customer")}</label><select id="c">${opts.map((o) => `<option value="${o.id}" ${o.id == customerId ? "selected" : ""}>${esc(o.name)}</option>`).join("")}</select>
    <label>${L("关联商机（可选）", "Lead (optional)")}</label><select id="l"></select>
    <div class="grid2"><div><label>${L("日期", "Date")}</label><input id="dt" type="date" value="${today}"></div>
      <div><label>${L("时间", "Time")}</label><input id="tm" type="time" value="10:00"></div></div>
    <label>${L("这次要达成什么", "What should this visit achieve")}</label><textarea id="p" placeholder="${L("例：确认年用量与预付比例", "e.g. confirm annual volume and prepayment")}"></textarea>
    <div class="grid2" style="margin-top:12px"><button class="ghost" data-close>${t("cancel")}</button><button id="ok">${t("submit")}</button></div>`);
  const loadLeads = async () => {
    const c = await api("GET", "/api/customers/" + sh.el.querySelector("#c").value);
    sh.el.querySelector("#l").innerHTML = `<option value="">${DASH}</option>` +
      c.leads.filter((x) => x.status === "OPEN").map((x) => `<option value="${x.id}">${esc(x.stage)} · ${esc(x.name)}</option>`).join("");
  };
  sh.el.querySelector("#c").onchange = loadLeads;
  await loadLeads();
  sh.el.querySelector("#ok").onclick = async () => {
    try {
      await api("POST", "/api/visits", { customer_id: +sh.el.querySelector("#c").value, lead_id: +sh.el.querySelector("#l").value || null,
        plan_date: sh.el.querySelector("#dt").value, plan_time: sh.el.querySelector("#tm").value, purpose: sh.el.querySelector("#p").value });
      sh.close(); toast(L("已加入拜访计划", "Added to the plan")); onDone ? onDone() : (location.href = "/visits.html?week=" + sh.el.querySelector("#dt").value);
    } catch (e) { toast(e.message); }
  };
}
