"""'My day': the short list of things each rep should do today.

Rule-based on purpose, so every item can be explained. Each item says what is
wrong, why it matters and links to the record to fix it.
"""
from __future__ import annotations

from datetime import date, timedelta

from sqlmodel import Session, select

from aisales.config import Settings
from aisales.domain.stages import check_gate, days_in_stage, is_overdue
from aisales.models import Account, Activity, ErpOrder, Project, User, utcnow

SILENT_DAYS = 14

T = {
    "en": {
        "next_step": "Follow-up due: {step}",
        "overdue": "{days} days at stage {stage} (limit {limit}). Move it forward or close it.",
        "ready": "All evidence is in. Move to stage {stage}.",
        "missing": "To reach stage {stage}, still missing: {items}",
        "silent": "No activity for {days} days. Check in with the customer.",
        "payment": "Payment overdue: order {order}, {amount} {cur} unpaid since {due}.",
        "low_c": "Only {n} open new-customer projects (target {target}). Open new customer leads.",
        "no_new": "No new project (stream B or C) in {days} days. Look for expansion at active customers.",
    },
    "zh": {
        "next_step": "跟进到期：{step}",
        "overdue": "已在 {stage} 阶段停留 {days} 天（上限 {limit}）。请推进或关闭。",
        "ready": "证据已齐，可推进到 {stage}。",
        "missing": "推进到 {stage} 还缺：{items}",
        "silent": "已 {days} 天没有跟进，请联系客户。",
        "payment": "回款逾期：订单 {order}，{amount} {cur} 自 {due} 起未付。",
        "low_c": "新客户项目只有 {n} 个（目标 {target}），请开发新客户。",
        "no_new": "{days} 天没有新项目（B 或 C 类），请在现有客户中挖掘新机会。",
    },
}


def _item(priority: int, kind: str, text: str, link: str, owner: User | None) -> dict:
    return {"priority": priority, "kind": kind, "text": text, "link": link,
            "owner": owner.name if owner else None}


def build_today(s: Session, cfg: Settings, users: list[User], lang: str = "en",
                today: date | None = None) -> list[dict]:
    t = T.get(lang, T["en"])
    today = today or date.today()
    uids = [u.id for u in users]
    by_id = {u.id: u for u in users}
    items: list[dict] = []

    projects = s.exec(select(Project).where(Project.owner_id.in_(uids))).all()
    open_p = [p for p in projects if p.status == "OPEN"]
    accounts = {a.id: a for a in s.exec(select(Account).where(Account.owner_id.in_(uids))).all()}
    acts = s.exec(select(Activity).where(Activity.account_id.in_(list(accounts) or [-1]))
                  .order_by(Activity.occurred_at.desc())).all()

    # latest activity per project / account
    last_by_project: dict[int, Activity] = {}
    last_by_account: dict[int, Activity] = {}
    for a in acts:
        if a.project_id and a.project_id not in last_by_project:
            last_by_project[a.project_id] = a
        last_by_account.setdefault(a.account_id, a)

    def acc_name(aid: int) -> str:
        a = accounts.get(aid) or s.get(Account, aid)
        return a.name if a else "?"

    for p in open_p:
        owner = by_id.get(p.owner_id)
        label = f"{acc_name(p.account_id)} · {p.name}"
        link = f"/project.html?id={p.id}"
        last = last_by_project.get(p.id)
        if last and last.next_date and last.next_date <= today and last.next_step:
            items.append(_item(1, "next_step", f"{label}: " + t["next_step"].format(step=last.next_step),
                               link, owner))
        if is_overdue(cfg, p):
            st = cfg.stage(p.stage)
            items.append(_item(2, "overdue", f"{label}: " + t["overdue"].format(
                days=days_in_stage(p), stage=p.stage, limit=st.max_days), link, owner))
        gate = check_gate(s, cfg, p, lang)
        if gate.target and gate.ok:
            items.append(_item(3, "ready", f"{label}: " + t["ready"].format(stage=gate.target), link, owner))
        elif gate.target:
            items.append(_item(5, "missing", f"{label}: " + t["missing"].format(
                stage=gate.target, items=", ".join(m["label"] for m in gate.missing)), link, owner))
        ref = last.occurred_at if last else p.created_at
        silent = (utcnow() - ref).days
        if silent >= SILENT_DAYS:
            items.append(_item(4, "silent", f"{label}: " + t["silent"].format(days=silent), link, owner))

    orders = s.exec(select(ErpOrder).where(ErpOrder.account_id.in_(list(accounts) or [-1]))).all()
    for o in orders:
        if o.due_date and o.due_date < today and o.paid_amount < o.amount:
            acc = accounts[o.account_id]
            items.append(_item(2, "payment", f"{acc.name}: " + t["payment"].format(
                order=o.order_no, amount=f"{o.amount - o.paid_amount:,.0f}", cur=o.currency,
                due=o.due_date.isoformat()), f"/account.html?id={acc.id}", by_id.get(acc.owner_id)))

    perf = cfg.performance
    since = utcnow() - timedelta(days=perf.no_new_project_alert_days)
    for u in users:
        if u.role != "SALES":
            continue
        mine = [p for p in projects if p.owner_id == u.id]
        n_c = sum(1 for p in mine if p.status == "OPEN" and p.stream == "C")
        if n_c < perf.min_open_c_projects:
            items.append(_item(6, "low_c", t["low_c"].format(n=n_c, target=perf.min_open_c_projects),
                               "/accounts.html?status=SUSPECT", u))
        if not any(p.stream in ("B", "C") and p.created_at >= since for p in mine):
            items.append(_item(6, "no_new", t["no_new"].format(days=perf.no_new_project_alert_days),
                               "/accounts.html?status=ACTIVE", u))

    items.sort(key=lambda i: i["priority"])
    return items
