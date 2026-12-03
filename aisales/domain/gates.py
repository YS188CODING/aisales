"""The only place a lead's stage changes.

Rules (PROCESS R1-R3, DECISIONS 11-25):
- A lead moves one stage at a time: START → 30 → 60 → 90 → 100. Skipping is refused.
- Entering a stage needs that stage's gate fields (config: stages[].gate).
- "Submit" saves what the rep typed FIRST, then checks the gate, so nothing is
  lost when a field is still missing; the error lists exactly what is missing.
- A yes/no field answered "No" counts as answered.
- LOST needs a reason. Every move writes a StageLog row with the real user.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from sqlmodel import Session

from aisales.config import Settings
from aisales.models import Lead, StageLog, User, utcnow


class GateError(ValueError):
    def __init__(self, message: str, missing: list[dict] | None = None):
        super().__init__(message)
        self.missing = missing or []


@dataclass
class Gate:
    target: str | None                  # next stage code, None at the last stage / when lost
    missing: list[dict] = field(default_factory=list)   # [{key, label, type, options}]

    @property
    def ok(self) -> bool:
        return self.target is not None and not self.missing


def answered(value, ftype: str = "text") -> bool:
    if ftype == "yesno":
        return value is not None and value != ""          # False / "no" is an answer
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    return True                                           # numbers, incl. 0


def field_info(cfg: Settings, key: str, lang: str) -> dict:
    f = cfg.lead_field(key)
    ftype = f.type if f else ("number" if key == "amount" else "text")
    return {"key": key, "label": cfg.field_label(key, lang), "type": ftype,
            "options": f.options if f else []}


def missing_for(cfg: Settings, lead: Lead, stage_code: str, lang: str = "zh") -> list[dict]:
    st = cfg.stage(stage_code)
    out = []
    for key in (st.gate if st else []):
        info = field_info(cfg, key, lang)
        if not answered(lead.get(key), info["type"]):
            out.append(info)
    return out


def check(cfg: Settings, lead: Lead, lang: str = "zh") -> Gate:
    if lead.status != "OPEN":
        return Gate(None)
    nxt = cfg.next_stage(lead.stage)
    if not nxt:
        return Gate(None)
    return Gate(nxt.code, missing_for(cfg, lead, nxt.code, lang))


def _move(s: Session, lead: Lead, to: str, actor: User, note: str | None) -> StageLog:
    log = StageLog(lead_id=lead.id, from_stage=lead.stage, to_stage=to, actor_id=actor.id, note=note)
    lead.stage = to
    lead.stage_entered_at = utcnow()
    lead.updated_at = utcnow()
    s.add(lead)
    s.add(log)
    return log


def advance(s: Session, cfg: Settings, lead: Lead, actor: User, to: str | None = None,
            note: str | None = None, lang: str = "zh") -> StageLog:
    """Move to the next stage. `to`, if given, must be exactly the next stage."""
    zh = lang != "en"
    if lead.status != "OPEN":
        raise GateError("丢单的商机不能推进" if zh else "A lost lead cannot move")
    gate = check(cfg, lead, lang)
    if gate.target is None:
        raise GateError("已经是最后一个阶段" if zh else "Already at the last stage")
    if to and to != gate.target:
        raise GateError(f"只能推进到下一格 {gate.target}，不能跳级" if zh
                        else f"Can only move to the next stage {gate.target}; no skipping")
    if gate.missing:
        names = "、".join(m["label"] for m in gate.missing) if zh else ", ".join(m["label"] for m in gate.missing)
        raise GateError((f"推进到 {gate.target} 还缺：{names}" if zh
                         else f"To reach {gate.target} still missing: {names}"), gate.missing)
    return _move(s, lead, gate.target, actor, note)


def mark_lost(s: Session, cfg: Settings, lead: Lead, actor: User, reason: str,
              note: str | None = None, lang: str = "zh") -> StageLog:
    zh = lang != "en"
    if lead.status != "OPEN":
        raise GateError("这条商机已经丢单" if zh else "This lead is already lost")
    if reason not in cfg.lost_reasons:
        raise GateError("请选择丢单原因" if zh else "Choose a lost reason")
    if reason.endswith("OTHER") and not (note or "").strip():
        raise GateError("选「其他」要写一句原因" if zh else "Reason OTHER needs a note")
    log = StageLog(lead_id=lead.id, from_stage=lead.stage, to_stage="LOST", actor_id=actor.id,
                   note=f"{reason} {note or ''}".strip())
    lead.status = "LOST"
    lead.lost_reason = reason
    lead.lost_note = note
    lead.updated_at = utcnow()
    s.add(lead)
    s.add(log)
    return log


def days_in_stage(lead: Lead) -> int:
    entered = lead.stage_entered_at
    if entered.tzinfo is None:                     # SQLite returns naive datetimes
        entered = entered.replace(tzinfo=utcnow().tzinfo)
    return max(0, (utcnow() - entered).days)


def next_step(cfg: Settings, lead: Lead, last_visit_next: str | None, lang: str = "zh") -> str:
    """Computed, never typed (PROCESS R2): the latest open visit next step, else the stage default."""
    if lead.status != "OPEN":
        return "—"
    if last_visit_next:
        return last_visit_next
    st = cfg.stage(lead.stage)
    return st.next_step.get(lang) if st else "—"
