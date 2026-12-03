"""Customer status and performance stream: computed, never typed by hand."""
from __future__ import annotations

from datetime import date, timedelta

from sqlmodel import Session, select

from aisales.config import Settings
from aisales.models import Account, ErpOrder, Project

STATUSES = ["SUSPECT", "POTENTIAL", "APPROACH", "ACTIVE", "CHURNED"]


def compute_statuses(s: Session, cfg: Settings, accounts: list[Account],
                     today: date | None = None) -> dict[int, str]:
    """Status for many accounts in three queries (no per-account queries)."""
    today = today or date.today()
    ids = [a.id for a in accounts]
    if not ids:
        return {}
    rules = cfg.customer_status
    projects = s.exec(select(Project).where(Project.account_id.in_(ids),
                                            Project.status != "LOST")).all()
    since = today - timedelta(days=30 * rules.active_order_months)
    recent_orders = {o.account_id for o in s.exec(
        select(ErpOrder).where(ErpOrder.account_id.in_(ids), ErpOrder.order_date >= since)).all()}

    active, approach = set(), set()
    for p in projects:
        if p.stage in rules.active_stages:
            active.add(p.account_id)
        elif p.status == "OPEN" and p.stage in rules.approach_stages:
            approach.add(p.account_id)

    out = {}
    for a in accounts:
        if a.churned_at:
            out[a.id] = "CHURNED"
        elif a.id in active or a.id in recent_orders:
            out[a.id] = "ACTIVE"
        elif a.id in approach:
            out[a.id] = "APPROACH"
        elif a.owner_id:
            out[a.id] = "POTENTIAL"
        else:
            out[a.id] = "SUSPECT"
    return out


def compute_status(s: Session, cfg: Settings, account: Account) -> str:
    return compute_statuses(s, cfg, [account])[account.id]


class StreamError(ValueError):
    pass


def assign_stream(status: str, repeat_business: bool) -> str:
    """A = repeat business at an active customer, B = new project at an active
    customer, C = any project at a customer that is not active yet."""
    if status == "ACTIVE":
        return "A" if repeat_business else "B"
    if repeat_business:
        raise StreamError("Repeat business is only possible for an ACTIVE customer")
    return "C"
