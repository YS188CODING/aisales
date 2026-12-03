"""拜访计划 / 拜访记录 API, plus the AI visit-note draft."""
from __future__ import annotations

import json
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session

from aisales.ai.visit_note import draft
from aisales.api.common import bad, clean, names, scope_ids
from aisales.api.customers import customer_or_404
from aisales.auth import can_edit_customer, can_edit_lead, can_edit_visit, current_user
from aisales.config import get_settings
from aisales.db import get_session
from aisales.domain import visits as dv
from aisales.models import AIDraft, Lead, User, Visit

router = APIRouter(prefix="/api")


def visit_or_404(s: Session, user: User, vid: int) -> Visit:
    v = s.get(Visit, vid)
    if not v or not can_edit_visit(s, user, v):
        raise HTTPException(404, "找不到这条拜访")
    return v


@router.get("/visits")
def week(week: date | None = None, scope: str = "me", owner_id: int | None = None,
         user: User = Depends(current_user), s: Session = Depends(get_session)):
    start = dv.week_start(week or date.today())
    return dv.week(s, get_settings(), scope_ids(s, user, scope, owner_id), start, names(s), user.lang)


class PlanIn(BaseModel):
    customer_id: int
    lead_id: int | None = None
    plan_date: date
    plan_time: str | None = Field(default=None, max_length=5)
    purpose: str = Field(default="", max_length=500)


def _check_lead(s: Session, user: User, lead_id: int | None, customer_id: int) -> None:
    if lead_id:
        lead = s.get(Lead, lead_id)
        if not lead or lead.customer_id != customer_id or not can_edit_lead(s, user, lead):
            raise bad("这条商机不属于这家客户")


@router.post("/visits")
def add_plan(body: PlanIn, user: User = Depends(current_user), s: Session = Depends(get_session)):
    c = customer_or_404(s, user, body.customer_id)
    if not can_edit_customer(s, user, c):
        raise HTTPException(403, "先认领这家客户再安排拜访")
    _check_lead(s, user, body.lead_id, c.id)
    v = Visit(owner_id=user.id, **body.model_dump())
    v.purpose = v.purpose.strip()
    s.add(v)
    s.commit()
    return {"id": v.id}


class PlanPatch(BaseModel):
    lead_id: int | None = None
    plan_date: date | None = None
    plan_time: str | None = None
    purpose: str | None = None


@router.patch("/visits/{vid}")
def edit_plan(vid: int, body: PlanPatch, user: User = Depends(current_user), s: Session = Depends(get_session)):
    v = visit_or_404(s, user, vid)
    data = body.model_dump(exclude_unset=True)
    if "lead_id" in data:
        _check_lead(s, user, data["lead_id"], v.customer_id)
    for k, val in data.items():
        setattr(v, k, clean(val))
    s.add(v)
    s.commit()
    return {"ok": True}


@router.delete("/visits/{vid}")
def delete_plan(vid: int, user: User = Depends(current_user), s: Session = Depends(get_session)):
    v = visit_or_404(s, user, vid)
    if v.recorded_at:
        raise bad("已经写了记录的拜访不能删")
    s.delete(v)
    s.commit()
    return {"ok": True}


class CheckIn(BaseModel):
    lat: float | None = None
    lng: float | None = None


@router.post("/visits/{vid}/checkin")
def checkin(vid: int, body: CheckIn, user: User = Depends(current_user), s: Session = Depends(get_session)):
    v = visit_or_404(s, user, vid)
    out = dv.check_in(s, get_settings(), v, body.lat, body.lng)
    s.commit()
    return out


class RecordIn(BaseModel):
    company_update: str | None = None
    people_update: str | None = None
    price_update: str | None = None
    cust_commit: str | None = None
    our_commit: str | None = None
    next_dept: str | None = None
    next_who: str | None = None
    next_date: date | None = None
    next_what: str | None = None
    support_type: str | None = None
    support_who: str | None = None
    support_what: str | None = None
    lead_fields: dict = Field(default_factory=dict)    # confirmed by the rep, written to the lead
    ai_draft_id: int | None = None


@router.post("/visits/{vid}/record")
def record(vid: int, body: RecordIn, user: User = Depends(current_user), s: Session = Depends(get_session)):
    from aisales.api.leads import LeadPatch, apply_patch
    cfg = get_settings()
    v = visit_or_404(s, user, vid)
    data = body.model_dump(exclude={"lead_fields", "ai_draft_id"})
    try:
        dv.save_record(s, cfg, v, data, "AI_DRAFT" if body.ai_draft_id else "MANUAL")
    except dv.VisitError as e:
        raise bad(str(e))
    if body.lead_fields:
        lead = s.get(Lead, v.lead_id) if v.lead_id else None
        if not lead:
            raise bad("这次拜访没挂商机，字段没地方写")
        apply_patch(s, lead, LeadPatch(fields=body.lead_fields))
    if body.ai_draft_id:
        d = s.get(AIDraft, body.ai_draft_id)
        if d and d.actor_id == user.id:
            d.accepted = True
            s.add(d)
    s.commit()
    return {"ok": True}


class NoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=6000)


@router.post("/ai/visit-note")
def ai_visit_note(body: NoteIn, user: User = Depends(current_user), s: Session = Depends(get_session)):
    try:
        out = draft(body.text, user.lang)
    except ValueError as e:
        raise bad(str(e))
    d = AIDraft(kind="visit_note", actor_id=user.id, input_text=body.text,
                output_json=json.dumps(out, ensure_ascii=False), model=out.get("model", "rules"))
    s.add(d)
    s.commit()
    return {**out, "draft_id": d.id}
