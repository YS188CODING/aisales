"""排行榜: same score as AICRM leaderboard.

score = stage moves x 10 + new leads x 6 + weighted pipeline / 10,000 + won sales / 5,000
Moving customers forward weighs most: the ranking rewards pushing, not sitting on history.
Sales reps see exact amounts only for themselves; others show the score.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

from sqlmodel import Session, select

from aisales.config import Settings
from aisales.domain.leads import amount_base
from aisales.models import Customer, ErpOrder, Lead, StageLog, User


def window_start(period: str, today: date) -> date:
    if period == "week":
        return today - timedelta(days=today.weekday())
    if period == "month":
        return today.replace(day=1)
    if period == "quarter":
        return date(today.year, ((today.month - 1) // 3) * 3 + 1, 1)
    return date(today.year, 1, 1)


def build(s: Session, cfg: Settings, viewer: User, period: str = "month",
          today: date | None = None) -> dict:
    today = today or date.today()
    start = window_start(period, today)
    since = datetime.combine(start, time.min, tzinfo=timezone.utc)
    users = s.exec(select(User).where(User.role.in_(["SALES", "MANAGER"]), User.active == True)).all()  # noqa: E712
    leads = s.exec(select(Lead)).all()
    owner_of = {l.id: l.owner_id for l in leads}
    logs = s.exec(select(StageLog).where(StageLog.to_stage != "LOST")).all()
    cust_owner = {c.id: c.owner_id for c in s.exec(select(Customer)).all()}
    orders = s.exec(select(ErpOrder).where(ErpOrder.order_date >= start)).all()

    def aware(dt: datetime) -> datetime:
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)

    rows = []
    for u in users:
        mine = [l for l in leads if l.owner_id == u.id]
        new = sum(1 for l in mine if aware(l.created_at) >= since)
        moved = sum(1 for g in logs if owner_of.get(g.lead_id) == u.id and aware(g.at) >= since)
        weighted = sum((amount_base(cfg, l) or 0) * cfg.stage(l.stage).probability
                       for l in mine if l.status == "OPEN" and cfg.stage(l.stage))
        won = sum(cfg.to_base(o.amount, o.currency) for o in orders if cust_owner.get(o.customer_id) == u.id)
        score = moved * 10 + new * 6 + weighted / 10000 + won / 5000
        rows.append({"user_id": u.id, "name": u.name, "team": u.team, "new_leads": new,
                     "moves": moved, "weighted": round(weighted, 2), "won": round(won, 2),
                     "score": round(score, 1)})
    rows.sort(key=lambda r: -r["score"])
    see_all = viewer.role in ("ADMIN", "MANAGER")
    for i, r in enumerate(rows, start=1):
        r["rank"] = i
        r["me"] = r["user_id"] == viewer.id
        if not (see_all or r["me"]):
            r["weighted"] = r["won"] = None           # amounts hidden; score still comparable
    me = next((r for r in rows if r["me"]), None)
    return {"period": period, "start": start.isoformat(), "rows": rows, "me": me, "total": len(rows),
            "amounts_visible": "all" if see_all else "own"}
