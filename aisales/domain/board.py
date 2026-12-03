"""看板 (dashboard): what a rep needs every morning, in the AICRM order.

1. KPIs: MTD / YTD sales vs target (from ERP orders), trading customers, running leads.
2. The three businesses (your performance model):
   current customer + current project · new project · new-customer leads.
3. My customers by status, my leads by stage.
4. Today: today's visit plans, then the follow-ups that need action today
   (overdue payments, next steps due, leads stuck too long), each with one button.
"""
from __future__ import annotations

from datetime import date

from sqlmodel import Session, select

from aisales.config import Settings
from aisales.domain import gates
from aisales.domain.customers import BUCKETS, business_kind, statuses
from aisales.domain.leads import amount_base, is_stuck
from aisales.models import Customer, ErpOrder, Lead, Target, Visit


def sales_between(cfg: Settings, orders: list[ErpOrder], start: date, end: date) -> float:
    return round(sum(cfg.to_base(o.amount, o.currency) for o in orders if start <= o.order_date <= end), 2)


def target_for(s: Session, user_ids: list[int] | None, year: int, month: int | None) -> float | None:
    q = select(Target).where(Target.year == year, Target.month == month)
    rows = s.exec(q).all()
    if user_ids is None:
        rows = [t for t in rows if t.user_id is None]
    else:
        rows = [t for t in rows if t.user_id in user_ids]
    return round(sum(t.amount for t in rows), 2) if rows else None


def pct(a: float, b: float | None) -> float | None:
    return round(a / b, 3) if b else None


def build(s: Session, cfg: Settings, user_ids: list[int], company_scope: bool, lang: str,
          today: date | None = None) -> dict:
    today = today or date.today()
    customers = s.exec(select(Customer).where(Customer.owner_id.in_(user_ids))).all()
    cmap = {c.id: c for c in customers}
    st = statuses(s, cfg, customers, today)
    leads = s.exec(select(Lead).where(Lead.owner_id.in_(user_ids))).all()
    open_leads = [l for l in leads if l.status == "OPEN"]
    orders = s.exec(select(ErpOrder).where(ErpOrder.customer_id.in_(list(cmap) or [-1]))).all()

    mtd = sales_between(cfg, orders, today.replace(day=1), today)
    ytd = sales_between(cfg, orders, today.replace(month=1, day=1), today)
    tid = None if company_scope else user_ids
    m_target = target_for(s, tid, today.year, today.month)
    y_target = target_for(s, tid, today.year, None)

    business = {k: {"count": 0, "amount": 0.0} for k in ("CURRENT", "NEW_PROJECT", "NEW_CUSTOMER")}
    for l in open_leads:
        b = business[business_kind(l, cfg)]
        b["count"] += 1
        b["amount"] = round(b["amount"] + (amount_base(cfg, l) or 0), 2)

    receivable, overdue = 0.0, []
    for o in orders:
        due = cfg.to_base(o.amount - o.paid_amount, o.currency)
        if due <= 0:
            continue
        receivable += due
        if o.due_date and o.due_date < today:
            overdue.append((o, due))

    # today's plans
    plans = s.exec(select(Visit).where(Visit.owner_id.in_(user_ids), Visit.plan_date == today)
                   .order_by(Visit.plan_time)).all()
    plan_rows = []
    for v in plans:
        c = cmap.get(v.customer_id) or s.get(Customer, v.customer_id)
        lead = s.get(Lead, v.lead_id) if v.lead_id else None
        plan_rows.append({"id": v.id, "time": v.plan_time, "customer": c.name, "purpose": v.purpose,
                          "stage": lead.stage if lead else None,
                          "state": "RECORDED" if v.recorded_at else ("CHECKED_IN" if v.checkin_at else "PLANNED")})

    # follow-ups: one button each
    todo = []
    for o, due in sorted(overdue, key=lambda x: x[0].due_date):
        c = cmap[o.customer_id]
        todo.append({"kind": "collect", "customer": c.name, "amount": round(due, 2),
                     "days": (today - o.due_date).days, "line": o.order_no,
                     "href": f"/customer.html?id={c.id}"})
    due_steps = s.exec(select(Visit).where(Visit.owner_id.in_(user_ids), Visit.recorded_at != None,  # noqa: E711
                                           Visit.next_done == False, Visit.next_date != None,  # noqa: E711,E712
                                           Visit.next_date <= today)).all()
    for v in due_steps:
        c = cmap.get(v.customer_id) or s.get(Customer, v.customer_id)
        todo.append({"kind": "next", "customer": c.name, "line": v.next_what,
                     "days": (today - v.next_date).days, "date": v.next_date.isoformat(),
                     "href": f"/visits.html?plan={v.customer_id}"})
    for l in open_leads:
        d = gates.days_in_stage(l)
        if is_stuck(cfg, l, d):
            todo.append({"kind": "stuck", "customer": cmap[l.customer_id].name, "line": l.name,
                         "stage": l.stage, "days": d, "href": f"/lead.html?id={l.id}"})

    return {
        "kpi": {"mtd": mtd, "mtd_target": m_target, "mtd_pct": pct(mtd, m_target),
                "ytd": ytd, "ytd_target": y_target, "ytd_pct": pct(ytd, y_target),
                "active_customers": sum(1 for v in st.values() if v == "ACTIVE"),
                "open_leads": len(open_leads), "receivable": round(receivable, 2),
                "overdue": round(sum(d for _, d in overdue), 2)},
        "business": business,
        "customers": [{"bucket": b, "count": sum(1 for v in st.values() if v == b)} for b in BUCKETS],
        "leads": [{"stage": x.code, "count": sum(1 for l in open_leads if l.stage == x.code)}
                  for x in cfg.stages],
        "plans": plan_rows,
        "todo": todo,
    }
