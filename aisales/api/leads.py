"""商机 API: list page, new lead (6 fields), detail with stage bar and gate, submit, lost."""
from __future__ import annotations

import re
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from aisales.api.common import bad, clean, names, scope_ids
from aisales.api.customers import customer_or_404
from aisales.auth import can_edit_lead, current_user, visible_users
from aisales.config import get_settings
from aisales.db import get_session
from aisales.domain import customers as dc
from aisales.domain import gates
from aisales.domain.board import sales_between, target_for
from aisales.domain.keywords import extract_facts, extract_keywords
from aisales.domain.leads import card, last_next_steps, leads_page
from aisales.models import Contact, Customer, ErpOrder, Lead, StageLog, User, Visit, utcnow

router = APIRouter(prefix="/api")


def lead_or_404(s: Session, user: User, lid: int) -> Lead:
    lead = s.get(Lead, lid)
    if not lead or not can_edit_lead(s, user, lead):
        raise HTTPException(404, "找不到这条商机")
    return lead


@router.get("/leads")
def list_leads(stage: str | None = None, bu: str | None = None, scope: str = "me",
               owner_id: int | None = None, user: User = Depends(current_user),
               s: Session = Depends(get_session)):
    cfg = get_settings()
    ids = scope_ids(s, user, scope, owner_id)
    q = select(Lead).where(Lead.owner_id.in_(ids))
    if bu:
        q = q.where(Lead.business_unit == bu)
    leads = s.exec(q).all()
    customers = {c.id: c for c in s.exec(select(Customer).where(
        Customer.id.in_([l.customer_id for l in leads] or [-1]))).all()}
    today = date.today()
    orders = s.exec(select(ErpOrder).where(ErpOrder.customer_id.in_(
        [c.id for c in s.exec(select(Customer).where(Customer.owner_id.in_(ids))).all()] or [-1]))).all()
    ytd = sales_between(cfg, orders, today.replace(month=1, day=1), today)
    target = target_for(s, ids, today.year, None)
    return leads_page(s, cfg, leads, customers, names(s), stage, target, ytd, user.lang)


class LeadIn(BaseModel):
    """New lead: at most 6 fields (PROCESS R6). Only customer + details are required."""
    customer_id: int
    business_unit: str | None = None
    name: str | None = Field(default=None, max_length=80)
    contact_name: str | None = None
    amount: float | None = Field(default=None, ge=0)
    detail: str = Field(min_length=1, max_length=4000)
    currency: str | None = None
    owner_id: int | None = None


def _default_name(detail: str) -> str:
    first = re.split(r"[，。,.;；\n]", detail.strip())[0]
    return first[:20] or "新商机"


@router.post("/leads")
def create_lead(body: LeadIn, user: User = Depends(current_user), s: Session = Depends(get_session)):
    cfg = get_settings()
    c = customer_or_404(s, user, body.customer_id)
    bucket = dc.status(s, cfg, c)
    if bucket in ("INVALID", "CHURNED"):
        raise bad("这家客户已退出（无效 / 流失），先恢复再建商机")
    if not clean(body.detail):
        raise bad("商机详情必填：写一句客户要什么")
    owner = user
    if body.owner_id and body.owner_id != user.id:
        owner = next((u for u in visible_users(s, user) if u.id == body.owner_id), None)
        if not owner:
            raise bad("不能指派给这个人")
    if c.owner_id is None:                       # a lead from the pool claims the customer
        c.owner_id, c.team = owner.id, owner.team
        s.add(c)
    elif c.owner_id != owner.id and user.role == "SALES":
        raise HTTPException(403, "这家客户是别人在跟")
    bu = body.business_unit or cfg.business_units[0].code
    if not cfg.bu(bu):
        raise bad("业务线不对")
    currency = (body.currency or cfg.company.base_currency).upper()
    cfg.to_base(1, currency)
    lead = Lead(code=dc.lead_code(s, cfg, bu), customer_id=c.id, owner_id=owner.id, business_unit=bu,
                origin=dc.origin_for(bucket), stage=cfg.stages[0].code,
                name=clean(body.name) or _default_name(body.detail), detail=body.detail.strip(),
                contact_name=clean(body.contact_name), amount=body.amount, currency=currency,
                created_by=user.id)
    s.add(lead)
    if lead.contact_name and not s.exec(select(Contact).where(Contact.customer_id == c.id,
                                                              Contact.name == lead.contact_name)).first():
        s.add(Contact(customer_id=c.id, name=lead.contact_name))
    s.commit()
    return {"id": lead.id, "code": lead.code, "keywords": extract_keywords(lead.detail)}


def lead_detail(s: Session, user: User, lead: Lead) -> dict:
    cfg = get_settings()
    lang = user.lang
    c = s.get(Customer, lead.customer_id)
    nm = names(s)
    step = last_next_steps(s, [lead.id]).get(lead.id)
    gate = gates.check(cfg, lead, lang)
    cur = cfg.stage_index(lead.stage)
    bar = [{"code": st.code, "name": st.name.get(lang), "color": st.color,
            "state": "done" if i < cur else ("current" if i == cur else "todo")}
           for i, st in enumerate(cfg.stages)]
    # every gate field, grouped by the stage that asks for it
    groups = []
    for i, st in enumerate(cfg.stages):
        if i > cur + 1:                          # later stages stay out of the way
            break
        keys = [k for k in st.gate if k not in ("detail", "contact_name")]
        if keys:
            groups.append({"stage": st.code, "name": st.name.get(lang),
                           "fields": [{**gates.field_info(cfg, k, lang), "value": lead.get(k)} for k in keys]})
    timeline = []
    for g in s.exec(select(StageLog).where(StageLog.lead_id == lead.id)).all():
        timeline.append({"kind": "stage", "at": g.at.isoformat(), "who": nm.get(g.actor_id),
                         "from": g.from_stage, "to": g.to_stage, "note": g.note})
    for v in s.exec(select(Visit).where(Visit.lead_id == lead.id, Visit.recorded_at != None)).all():  # noqa: E711
        timeline.append({"kind": "visit", "at": v.recorded_at.isoformat(), "who": nm.get(v.owner_id),
                         "consensus": "；".join(x for x in (v.cust_commit, v.our_commit) if x),
                         "next": v.next_what})
    timeline.sort(key=lambda x: x["at"], reverse=True)
    return {
        "lead": {**card(cfg, lead, c, nm.get(lead.owner_id), step, lang), "fields": lead.fields(),
                 "created_at": lead.created_at.isoformat()},
        "customer": {"id": c.id, "name": c.name, "code": c.code},
        "contacts": [x.name for x in s.exec(select(Contact).where(Contact.customer_id == c.id)).all()],
        "bar": bar,
        "gate": {"target": gate.target, "missing": gate.missing,
                 "target_name": cfg.stage(gate.target).name.get(lang) if gate.target else None},
        "groups": groups,
        "facts": extract_facts(lead.detail),
        "timeline": timeline,
        "can_edit": can_edit_lead(s, user, lead),
    }


@router.get("/leads/{lid}")
def get_lead(lid: int, user: User = Depends(current_user), s: Session = Depends(get_session)):
    return lead_detail(s, user, lead_or_404(s, user, lid))


class LeadPatch(BaseModel):
    name: str | None = Field(default=None, max_length=80)
    detail: str | None = Field(default=None, max_length=4000)
    contact_name: str | None = None
    amount: float | None = Field(default=None, ge=0)
    currency: str | None = None
    business_unit: str | None = None
    fields: dict = Field(default_factory=dict)
    note: str | None = None             # only used by submit


def apply_patch(s: Session, lead: Lead, body: LeadPatch) -> None:
    cfg = get_settings()
    data = body.model_dump(exclude_unset=True)
    if "name" in data and not clean(data["name"]):
        raise bad("商机名不能为空")
    if "detail" in data and not clean(data["detail"]):
        raise bad("商机详情不能清空")
    for k in ("name", "detail", "contact_name", "amount"):
        if k in data:
            setattr(lead, k, clean(data[k]))
    if data.get("currency"):
        cfg.to_base(1, data["currency"])
        lead.currency = data["currency"].upper()
    if data.get("business_unit"):
        if not cfg.bu(data["business_unit"]):
            raise bad("业务线不对")
        lead.business_unit = data["business_unit"]
    if body.fields:
        allowed = {f.key: f for f in cfg.lead_fields}
        clean_fields = {}
        for k, v in body.fields.items():
            f = allowed.get(k)
            if not f:
                raise bad(f"未知字段 {k}")
            if f.type == "yesno" and v not in (None, "", True, False):
                v = str(v).lower() in ("yes", "true", "1", "是")
            if f.type == "number" and v not in (None, ""):
                try:
                    v = float(v)
                except (TypeError, ValueError):
                    raise bad(f"{f.label.zh} 要填数字")
            if f.type == "choice" and v not in (None, "") and v not in f.options:
                raise bad(f"{f.label.zh} 只能选：{' / '.join(f.options)}")
            clean_fields[k] = clean(v) if v != "" else None
        lead.set_fields(clean_fields)
    lead.updated_at = utcnow()
    s.add(lead)


@router.patch("/leads/{lid}")
def patch_lead(lid: int, body: LeadPatch, user: User = Depends(current_user), s: Session = Depends(get_session)):
    lead = lead_or_404(s, user, lid)
    if not can_edit_lead(s, user, lead):
        raise HTTPException(403, "不是你的商机")
    apply_patch(s, lead, body)
    s.commit()
    return lead_detail(s, user, lead)


@router.post("/leads/{lid}/submit")
def submit_lead(lid: int, body: LeadPatch, user: User = Depends(current_user), s: Session = Depends(get_session)):
    """Save first, then move one stage. If the gate fails, what was typed is already saved."""
    cfg = get_settings()
    lead = lead_or_404(s, user, lid)
    if not can_edit_lead(s, user, lead):
        raise HTTPException(403, "不是你的商机")
    apply_patch(s, lead, body)
    s.commit()
    try:
        gates.advance(s, cfg, lead, user, note=clean(body.note), lang=user.lang)
    except gates.GateError as e:
        s.rollback()
        raise bad(str(e), e.missing)
    s.commit()
    return lead_detail(s, user, lead)


class LostIn(BaseModel):
    reason: str
    note: str | None = None


@router.post("/leads/{lid}/lost")
def lost(lid: int, body: LostIn, user: User = Depends(current_user), s: Session = Depends(get_session)):
    lead = lead_or_404(s, user, lid)
    if not can_edit_lead(s, user, lead):
        raise HTTPException(403, "不是你的商机")
    try:
        gates.mark_lost(s, get_settings(), lead, user, body.reason, body.note, user.lang)
    except gates.GateError as e:
        raise bad(str(e))
    s.commit()
    return lead_detail(s, user, lead)


@router.get("/keywords")
def keywords(text: str = "", user: User = Depends(current_user)):
    """While the rep types: keywords and possible field values. Hints only, never saved."""
    return {"keywords": extract_keywords(text), "facts": extract_facts(text)}
