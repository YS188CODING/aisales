"""Leads page (商机) numbers: KPIs, cumulative funnel, cards. Same rules as AICRM SPEC-LEADS.

- Potential sales (潜在销售额) = amounts of leads at 30 / 60 / 90 / 100; START is not counted.
- Funnel is cumulative: START = every open lead; each later stage counts only the
  leads that have reached it, so the bars always narrow.
- Missing data shows "—" (None), never 0 or an estimate.
"""
from __future__ import annotations

from statistics import median

from sqlmodel import Session, select

from aisales.config import Settings
from aisales.domain import gates
from aisales.domain.customers import business_kind
from aisales.domain.keywords import extract_keywords, summarize
from aisales.models import Customer, Lead, StageLog, Visit


def is_stuck(cfg: Settings, lead: Lead, days: int | None = None) -> bool:
    """Too long in one stage. The last stage (repeat business) is a steady state, never stuck."""
    if lead.status != "OPEN" or lead.stage == cfg.stages[-1].code:
        return False
    return (gates.days_in_stage(lead) if days is None else days) > cfg.stuck_days


def amount_base(cfg: Settings, lead: Lead) -> float | None:
    return round(cfg.to_base(lead.amount, lead.currency), 2) if lead.amount else None


def funnel(cfg: Settings, leads: list[Lead]) -> list[dict]:
    open_leads = [l for l in leads if l.status == "OPEN"]
    rows = []
    for i, st in enumerate(cfg.stages):
        reached = [l for l in open_leads if cfg.stage_index(l.stage) >= i]
        rows.append({"stage": st.code, "count": len(reached),
                     "amount": round(sum(amount_base(cfg, l) or 0 for l in reached), 2)})
    return rows


def rates(s: Session, cfg: Settings, leads: list[Lead]) -> dict:
    """WINRATE, LOST and median days 30 → 90. None when there is no history."""
    i90 = cfg.stage_index("90")
    won = sum(1 for l in leads if l.status == "OPEN" and i90 >= 0 and cfg.stage_index(l.stage) >= i90)
    lost = sum(1 for l in leads if l.status == "LOST")
    ids = [l.id for l in leads]
    days = []
    if ids:
        logs = s.exec(select(StageLog).where(StageLog.lead_id.in_(ids),
                                             StageLog.to_stage.in_(["30", "90"]))).all()
        at: dict[int, dict] = {}
        for g in logs:
            at.setdefault(g.lead_id, {})[g.to_stage] = g.at
        days = [(d["90"] - d["30"]).days for d in at.values() if "30" in d and "90" in d]
    return {"winrate": round(won / (won + lost), 3) if won + lost else None,
            "lost": round(lost / len(leads), 3) if leads else None,
            "days_30_90": median(days) if days else None}


def last_next_steps(s: Session, lead_ids: list[int]) -> dict[int, str]:
    """Latest open next step written on a visit record, per lead."""
    if not lead_ids:
        return {}
    out: dict[int, str] = {}
    for v in s.exec(select(Visit).where(Visit.lead_id.in_(lead_ids), Visit.recorded_at != None,  # noqa: E711
                                        Visit.next_done == False)  # noqa: E712
                    .order_by(Visit.recorded_at.desc())).all():
        if v.next_what and v.lead_id not in out:
            out[v.lead_id] = v.next_what
    return out


def card(cfg: Settings, lead: Lead, customer: Customer, owner_name: str | None,
         step: str | None, lang: str) -> dict:
    st = cfg.stage(lead.stage)
    days = gates.days_in_stage(lead)
    bu = cfg.bu(lead.business_unit)
    return {
        "id": lead.id, "code": lead.code, "name": lead.name,
        "customer": customer.name, "customer_id": customer.id, "country": customer.country,
        "business_unit": lead.business_unit, "bu_name": bu.name.get(lang) if bu else lead.business_unit,
        "stage": lead.stage if lead.status == "OPEN" else "LOST",
        "stage_name": st.name.get(lang) if st else lead.stage,
        "status": lead.status, "lost_reason": lead.lost_reason,
        "amount": amount_base(cfg, lead), "currency": lead.currency, "amount_raw": lead.amount,
        "detail": lead.detail, "keywords": extract_keywords(lead.detail, 5),
        "next_step": gates.next_step(cfg, lead, step, lang),
        "kind": business_kind(lead, cfg), "origin": lead.origin,
        "owner": owner_name, "owner_id": lead.owner_id,
        "days": days, "stuck": is_stuck(cfg, lead, days),
        "contact_name": lead.contact_name,
    }


def leads_page(s: Session, cfg: Settings, leads: list[Lead], customers: dict[int, Customer],
               names: dict[int, str], stage: str | None, target: float | None, ytd_sales: float,
               lang: str) -> dict:
    open_leads = [l for l in leads if l.status == "OPEN"]
    potential = sum(amount_base(cfg, l) or 0 for l in open_leads if l.stage != cfg.stages[0].code)
    with_amount = [amount_base(cfg, l) for l in open_leads if l.amount]
    steps = last_next_steps(s, [l.id for l in open_leads])

    if stage == "LOST":
        shown = [l for l in leads if l.status == "LOST"]
    else:
        stage = stage or cfg.stages[0].code
        shown = [l for l in open_leads if l.stage == stage]
    shown.sort(key=lambda l: -gates.days_in_stage(l))            # longest waiting first

    counts = {st.code: sum(1 for l in open_leads if l.stage == st.code) for st in cfg.stages}
    counts["LOST"] = sum(1 for l in leads if l.status == "LOST")
    return {
        "kpi": {
            "leads": len(open_leads),
            "customers": len({l.customer_id for l in open_leads}),
            "potential_sales": round(potential, 2),
            "avg_amount": round(sum(with_amount) / len(with_amount), 2) if with_amount else None,
            "gap": round(max(0.0, target - ytd_sales - potential), 2) if target else None,
        },
        "funnel": funnel(cfg, leads),
        "rates": rates(s, cfg, leads),
        "counts": counts,
        "stage": stage,
        "words": summarize(l.detail for l in shown),
        "cards": [card(cfg, l, customers[l.customer_id], names.get(l.owner_id), steps.get(l.id), lang)
                  for l in shown],
    }
