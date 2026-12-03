"""Weekly visit plan and record (拜访计划 / 拜访记录), plan and record side by side.

- A plan is a customer + day + purpose. The record is written on the same row.
- Each plan shows the previous record's next step for that customer, so the rep
  walks in knowing what was promised.
- Check-in stores the distance to the customer when both positions are known.
  Far away is kept as a warning, never blocks the rep.
- A record needs a consensus or a next step: a visit with neither did not move anything.
"""
from __future__ import annotations

import math
from datetime import date, timedelta

from sqlmodel import Session, select

from aisales.config import Settings
from aisales.models import Customer, Lead, Visit, utcnow

RECORD_FIELDS = ("company_update", "people_update", "price_update", "cust_commit", "our_commit",
                 "next_dept", "next_who", "next_date", "next_what", "support_type", "support_who",
                 "support_what")


class VisitError(ValueError):
    pass


def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def distance_m(lat1: float, lng1: float, lat2: float, lng2: float) -> int:
    r = 6371000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return int(2 * r * math.asin(math.sqrt(a)))


def check_in(s: Session, cfg: Settings, v: Visit, lat: float | None, lng: float | None) -> dict:
    c = s.get(Customer, v.customer_id)
    v.checkin_at = utcnow()
    v.checkin_distance_m = (distance_m(lat, lng, c.lat, c.lng)
                            if None not in (lat, lng, c.lat, c.lng) else None)
    s.add(v)
    within = v.checkin_distance_m is not None and v.checkin_distance_m <= cfg.checkin_radius_m
    return {"distance_m": v.checkin_distance_m, "within": within,
            "warning": None if within or v.checkin_distance_m is None
            else f"距离客户 {v.checkin_distance_m} 米，超过 {cfg.checkin_radius_m} 米，已记录"}


def save_record(s: Session, cfg: Settings, v: Visit, data: dict, source: str = "MANUAL") -> None:
    for k in RECORD_FIELDS:
        if k in data:
            val = data[k]
            setattr(v, k, (val.strip() or None) if isinstance(val, str) else val)
    if v.support_type and v.support_type not in {t.code for t in cfg.support_types}:
        raise VisitError("需要支持的类型不对")
    if not any([v.cust_commit, v.our_commit, v.next_what]):
        raise VisitError("记录至少写一条共识或下一步：没有共识、没有下一步的拜访等于没推进")
    v.recorded_at = v.recorded_at or utcnow()
    v.source = source
    # the earlier open next step for this customer is now handled
    for old in s.exec(select(Visit).where(Visit.customer_id == v.customer_id, Visit.id != v.id,
                                          Visit.recorded_at != None, Visit.next_done == False)).all():  # noqa: E711,E712
        old.next_done = True
        s.add(old)
    s.add(v)


def previous_next_step(s: Session, v: Visit) -> dict | None:
    q = (select(Visit).where(Visit.customer_id == v.customer_id, Visit.id != v.id,
                             Visit.recorded_at != None, Visit.plan_date <= v.plan_date)  # noqa: E711
         .order_by(Visit.plan_date.desc(), Visit.id.desc()))
    prev = s.exec(q).first()
    if not prev or not prev.next_what:
        return None
    return {"date": prev.plan_date.isoformat(), "what": prev.next_what, "done": prev.next_done}


def visit_json(s: Session, cfg: Settings, v: Visit, customers: dict[int, Customer],
               names: dict[int, str], lang: str) -> dict:
    c = customers.get(v.customer_id) or s.get(Customer, v.customer_id)
    lead = s.get(Lead, v.lead_id) if v.lead_id else None
    d = v.model_dump(mode="json")
    d.update({
        "customer": c.name, "owner": names.get(v.owner_id),
        "lead": {"id": lead.id, "name": lead.name, "stage": lead.stage if lead.status == "OPEN" else "LOST"}
        if lead else None,
        "state": "RECORDED" if v.recorded_at else ("CHECKED_IN" if v.checkin_at else "PLANNED"),
        "previous": previous_next_step(s, v),
        "checkin_within": (v.checkin_distance_m is not None and v.checkin_distance_m <= cfg.checkin_radius_m)
        if v.checkin_at else None,
    })
    return d


def week(s: Session, cfg: Settings, owner_ids: list[int], start: date, names: dict[int, str],
         lang: str) -> dict:
    end = start + timedelta(days=6)
    vs = s.exec(select(Visit).where(Visit.owner_id.in_(owner_ids), Visit.plan_date >= start,
                                    Visit.plan_date <= end)
                .order_by(Visit.plan_date, Visit.plan_time)).all()
    customers = {c.id: c for c in s.exec(select(Customer).where(
        Customer.id.in_([v.customer_id for v in vs] or [-1]))).all()}
    rows = [visit_json(s, cfg, v, customers, names, lang) for v in vs]
    by_stage: dict[str, int] = {}
    for r in rows:
        key = r["lead"]["stage"] if r["lead"] else "—"
        by_stage[key] = by_stage.get(key, 0) + 1
    return {
        "start": start.isoformat(), "end": end.isoformat(),
        "stats": {"plans": len(rows), "customers": len({r["customer_id"] for r in rows}),
                  "records": sum(1 for r in rows if r["state"] == "RECORDED"),
                  "checkins": sum(1 for r in rows if r["checkin_at"]), "by_stage": by_stage},
        "visits": rows,
    }
