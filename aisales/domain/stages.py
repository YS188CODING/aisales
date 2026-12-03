"""The only place a project's stage changes.

- Moves one stage forward at a time.
- The gate of the target stage is checked against the database, never against
  what the browser claims.
- Every move writes a StageLog row with the logged-in user.
- LOST needs a reason from the configured list.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from sqlmodel import Session, func, select

from aisales.config import GateRule, Settings
from aisales.models import Activity, ErpOrder, Project, StageLog, User, utcnow


@dataclass
class GateResult:
    target: str | None
    ok: bool
    missing: list[dict] = field(default_factory=list)   # [{"key":..., "label":...}]


class StageError(ValueError):
    def __init__(self, message: str, missing: list[dict] | None = None):
        super().__init__(message)
        self.missing = missing or []


def _filled(value) -> bool:
    return value is not None and not (isinstance(value, str) and not value.strip())


def _rule_ok(s: Session, p: Project, r: GateRule) -> bool:
    if r.field:
        v = p.get_field(r.field)
        if r.equals is not None:
            return _filled(v) and str(v).strip().upper() == str(r.equals).upper()
        return _filled(v)
    if r.activity:
        n = s.exec(select(func.count()).select_from(Activity).where(
            Activity.project_id == p.id, Activity.type == r.activity)).one()
        return n >= r.min
    orders = s.exec(select(ErpOrder).where(ErpOrder.project_id == p.id)).all()
    if r.erp_orders is not None:
        return len(orders) >= r.erp_orders
    return sum(1 for o in orders if o.paid_amount >= o.amount > 0) >= (r.erp_paid or 0)


def rule_label(cfg: Settings, r: GateRule, lang: str = "en") -> tuple[str, str]:
    zh = lang == "zh"
    if r.field:
        label = cfg.field_label(r.field, lang)
        if r.equals is not None:
            label += f" = {r.equals}"
        return r.field, label
    if r.activity:
        return f"activity:{r.activity}", (f"至少 {r.min} 条 {r.activity} 记录" if zh
                                          else f"At least {r.min} {r.activity} activity")
    if r.erp_orders is not None:
        return "erp_orders", (f"ERP 订单 ≥ {r.erp_orders}" if zh else f"At least {r.erp_orders} ERP order(s)")
    return "erp_paid", (f"已回款订单 ≥ {r.erp_paid}" if zh else f"At least {r.erp_paid} fully paid ERP order(s)")


def check_gate(s: Session, cfg: Settings, p: Project, lang: str = "en") -> GateResult:
    """Gate for the next stage of this project."""
    if p.status != "OPEN":
        return GateResult(None, False)
    nxt = cfg.next_stage(p.stage)
    if not nxt:
        return GateResult(None, False)
    missing = []
    for r in nxt.gate:
        if not _rule_ok(s, p, r):
            key, label = rule_label(cfg, r, lang)
            missing.append({"key": key, "label": label})
    return GateResult(nxt.code, not missing, missing)


def advance(s: Session, cfg: Settings, p: Project, actor: User, note: str | None = None,
            lang: str = "en") -> StageLog:
    if p.status != "OPEN":
        raise StageError(f"Project is {p.status}; only open projects can move")
    gate = check_gate(s, cfg, p, lang)
    if gate.target is None:
        raise StageError("Project is already at the final stage")
    if not gate.ok:
        raise StageError("Gate not passed for stage " + gate.target, gate.missing)
    log = StageLog(project_id=p.id, from_stage=p.stage, to_stage=gate.target,
                   actor_id=actor.id, note=note)
    p.stage = gate.target
    p.stage_entered_at = utcnow()
    p.updated_at = utcnow()
    if gate.target == cfg.final_stage:
        p.status = "WON"
    s.add(p)
    s.add(log)
    return log


def close_lost(s: Session, cfg: Settings, p: Project, actor: User, reason: str,
               note: str | None = None) -> StageLog:
    if p.status != "OPEN":
        raise StageError(f"Project is {p.status}; only open projects can be closed")
    reason = (reason or "").upper()
    if reason not in cfg.lost_reasons:
        raise StageError("Choose a lost reason: " + ", ".join(cfg.lost_reasons))
    if reason == "OTHER" and not (note or "").strip():
        raise StageError("Reason OTHER needs a note")
    log = StageLog(project_id=p.id, from_stage=p.stage, to_stage="LOST",
                   actor_id=actor.id, note=f"{reason}: {note or ''}".strip())
    p.status = "LOST"
    p.lost_reason = reason
    p.lost_note = note
    p.updated_at = utcnow()
    s.add(p)
    s.add(log)
    return log


def days_in_stage(p: Project) -> int:
    return max(0, (utcnow() - p.stage_entered_at).days)


def is_overdue(cfg: Settings, p: Project) -> bool:
    st = cfg.stage(p.stage)
    return bool(p.status == "OPEN" and st and st.max_days and days_in_stage(p) > st.max_days)
