"""Customer status (computed, never typed), lead origin, codes and the two customer exits.

Status buckets, in pipeline order:
  SUSPECT   公海      no owner yet
  POTENTIAL 潜在      has an owner, no open lead
  APPROACH  接触谈判  has an open lead at START / 30 / 60
  ACTIVE    交易      has a lead at 90 / 100, or an ERP order in the last N months
  CHURNED   流失      marked churned with a reason (only possible after ACTIVE)
INVALID (无效) potential customers drop out of the buckets with their reason kept.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from sqlmodel import Session, select

from aisales.config import Settings
from aisales.models import CodeSeq, Customer, ErpOrder, Lead, User, utcnow

BUCKETS = ["SUSPECT", "POTENTIAL", "APPROACH", "ACTIVE", "CHURNED"]
BUCKET_LABELS = {
    "SUSPECT": {"zh": "公海", "en": "Pool"},
    "POTENTIAL": {"zh": "潜在", "en": "Potential"},
    "APPROACH": {"zh": "接触谈判", "en": "Approach"},
    "ACTIVE": {"zh": "交易", "en": "Active"},
    "CHURNED": {"zh": "流失", "en": "Churned"},
    "INVALID": {"zh": "无效", "en": "Invalid"},
}


class CustomerError(ValueError):
    pass


def norm_name(name: str) -> str:
    n = (name or "").lower()
    n = re.sub(r"\b(co|ltd|limited|inc|llc|corp|corporation|company|gmbh)\b\.?", "", n)
    n = re.sub(r"(有限公司|股份|集团|公司)", "", n)
    return re.sub(r"[\s.,()（）\-_&]+", "", n)


def next_code(s: Session, key: str, width: int = 4) -> str:
    """Server-side sequence, e.g. key 'OPP-L-2612' -> 'OPP-L-2612-0001'."""
    seq = s.get(CodeSeq, key) or CodeSeq(key=key, last=0)
    seq.last += 1
    s.add(seq)
    s.flush()
    return f"{key}-{seq.last:0{width}d}"


def customer_code(s: Session) -> str:
    return next_code(s, f"C-{date.today().year % 100:02d}")


def lead_code(s: Session, cfg: Settings, bu: str) -> str:
    b = cfg.bu(bu)
    return next_code(s, f"OPP-{b.letter if b else 'X'}-{date.today():%y%m}")


def statuses(s: Session, cfg: Settings, customers: list[Customer],
             today: date | None = None) -> dict[int, str]:
    """Bucket for many customers with two queries."""
    today = today or date.today()
    ids = [c.id for c in customers]
    if not ids:
        return {}
    rules = cfg.customer_status
    leads = s.exec(select(Lead).where(Lead.customer_id.in_(ids), Lead.status == "OPEN")).all()
    since = today - timedelta(days=30 * rules.active_order_months)
    ordered = {o.customer_id for o in s.exec(
        select(ErpOrder).where(ErpOrder.customer_id.in_(ids), ErpOrder.order_date >= since)).all()}
    active = {l.customer_id for l in leads if l.stage in rules.active_stages}
    approach = {l.customer_id for l in leads if l.stage in rules.approach_stages}
    out = {}
    for c in customers:
        if c.invalid_at:
            out[c.id] = "INVALID"
        elif c.churned_at:
            out[c.id] = "CHURNED"
        elif c.id in active or c.id in ordered:
            out[c.id] = "ACTIVE"
        elif c.id in approach:
            out[c.id] = "APPROACH"
        elif c.owner_id:
            out[c.id] = "POTENTIAL"
        else:
            out[c.id] = "SUSPECT"
    return out


def status(s: Session, cfg: Settings, c: Customer) -> str:
    return statuses(s, cfg, [c])[c.id]


def origin_for(bucket: str) -> str:
    """Your performance model: a lead at a trading customer is a NEW PROJECT;
    anywhere else it is a NEW CUSTOMER lead. Leads at 90/100 are CURRENT business."""
    return "NEW_PROJECT" if bucket == "ACTIVE" else "NEW_CUSTOMER"


def business_kind(lead: Lead, cfg: Settings) -> str:
    """CURRENT (现有客户现有项目) / NEW_PROJECT (新项目) / NEW_CUSTOMER (新客户商机)."""
    if lead.stage in cfg.customer_status.active_stages:
        return "CURRENT"
    return lead.origin


def mark_invalid(s: Session, cfg: Settings, c: Customer, reason: str, note: str | None) -> None:
    st = status(s, cfg, c)
    if st not in ("SUSPECT", "POTENTIAL"):
        raise CustomerError("只有公海 / 潜在客户能标无效（已有商机的请走丢单）")
    _need_reason(reason, cfg.invalid_reasons, note)
    c.invalid_at, c.invalid_reason, c.exit_note = utcnow(), reason, note
    s.add(c)


def mark_churned(s: Session, cfg: Settings, c: Customer, reason: str, note: str | None) -> None:
    if status(s, cfg, c) != "ACTIVE":
        raise CustomerError("只有交易客户才会流失")
    _need_reason(reason, cfg.churn_reasons, note)
    c.churned_at, c.churn_reason, c.exit_note = utcnow(), reason, note
    s.add(c)


def reopen(c: Customer) -> None:
    """Undo an exit (e.g. the customer comes back)."""
    c.invalid_at = c.invalid_reason = c.churned_at = c.churn_reason = None
    c.exit_note = None


def claim(s: Session, c: Customer, user: User) -> None:
    if c.owner_id:
        raise CustomerError("这家客户已经有人跟了")
    c.owner_id, c.team = user.id, user.team
    s.add(c)


def _need_reason(reason: str, allowed: list[str], note: str | None) -> None:
    if reason not in allowed:
        raise CustomerError("请选择原因")
    if reason.endswith("OTHER") and not (note or "").strip():
        raise CustomerError("选「其他」要写一句原因")
