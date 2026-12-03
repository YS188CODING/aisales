"""客户状态 API: buckets, the customer file (档案), claim / assign, and the exits."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from aisales.api.common import bad, clean, names, scope_ids
from aisales.auth import can_edit_customer, can_view_customer, current_user, visible_users
from aisales.config import get_settings
from aisales.db import get_session
from aisales.domain import customers as dc
from aisales.domain.leads import card as lead_card, last_next_steps
from aisales.models import Contact, Customer, ErpOrder, Lead, User, Visit

router = APIRouter(prefix="/api")


def customer_or_404(s: Session, user: User, cid: int) -> Customer:
    c = s.get(Customer, cid)
    if not c or not can_view_customer(s, user, c):
        raise HTTPException(404, "找不到这家客户")
    return c


def _missing_profile(c: Customer, n_contacts: int, n_visits: int, n_leads: int, lang: str) -> list[str]:
    zh = lang != "en"
    out = []
    if not (c.need or c.profile):
        out.append("需求" if zh else "need")
    if not n_contacts:
        out.append("联系人" if zh else "contact")
    if not n_visits:
        out.append("拜访" if zh else "visit")
    if not n_leads:
        out.append("商机" if zh else "lead")
    return out


@router.get("/customers")
def list_customers(bucket: str | None = None, q: str | None = None, scope: str = "me",
                   owner_id: int | None = None, user: User = Depends(current_user),
                   s: Session = Depends(get_session)):
    cfg = get_settings()
    ids = scope_ids(s, user, scope, owner_id)
    rows = s.exec(select(Customer).where((Customer.owner_id.in_(ids)) | (Customer.owner_id == None))).all()  # noqa: E711
    if q:
        rows = [c for c in rows if q.lower() in c.name.lower() or q.lower() in (c.code or "").lower()]
    st = dc.statuses(s, cfg, rows)
    counts = {b: sum(1 for c in rows if st[c.id] == b) for b in dc.BUCKETS + ["INVALID"]}
    bucket = bucket or "POTENTIAL"
    shown = [c for c in rows if st[c.id] == bucket]
    cids = [c.id for c in shown] or [-1]
    leads = s.exec(select(Lead).where(Lead.customer_id.in_(cids), Lead.status == "OPEN")).all()
    contacts = s.exec(select(Contact).where(Contact.customer_id.in_(cids))).all()
    visits = s.exec(select(Visit).where(Visit.customer_id.in_(cids))).all()
    nm = names(s)
    items = []
    for c in sorted(shown, key=lambda c: c.created_at, reverse=True):
        my_leads = [l for l in leads if l.customer_id == c.id]
        top = max(my_leads, key=lambda l: cfg.stage_index(l.stage), default=None)
        last = max((v.plan_date for v in visits if v.customer_id == c.id and v.recorded_at), default=None)
        items.append({
            "id": c.id, "code": c.code, "name": c.name, "country": c.country, "industry": c.industry,
            "team": c.team, "owner": nm.get(c.owner_id), "owner_id": c.owner_id, "source": c.source,
            "bucket": st[c.id], "leads": len(my_leads), "top_stage": top.stage if top else None,
            "last_visit": last.isoformat() if last else None,
            "missing": _missing_profile(c, sum(1 for x in contacts if x.customer_id == c.id),
                                        sum(1 for v in visits if v.customer_id == c.id), len(my_leads), user.lang),
            "exit_reason": c.invalid_reason or c.churn_reason,
        })
    return {"bucket": bucket, "counts": counts, "items": items,
            "labels": {k: v[user.lang if user.lang == "en" else "zh"] for k, v in dc.BUCKET_LABELS.items()}}


class CustomerIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    country: str | None = None
    industry: str | None = None
    need: str | None = Field(default=None, max_length=2000)
    contact_name: str | None = None
    contact_phone: str | None = None
    to_pool: bool = False               # True: 公海 (no owner); False: my potential customer
    source: str | None = None


@router.post("/customers")
def create_customer(body: CustomerIn, user: User = Depends(current_user), s: Session = Depends(get_session)):
    norm = dc.norm_name(body.name)
    dup = s.exec(select(Customer).where(Customer.name_norm == norm)).first()
    if dup:
        raise HTTPException(409, {"message": f"已有同名客户：{dup.name}", "id": dup.id})
    c = Customer(name=body.name.strip(), name_norm=norm, country=clean(body.country),
                 industry=clean(body.industry), need=clean(body.need), source=body.source or "MANUAL",
                 owner_id=None if body.to_pool else user.id, team=None if body.to_pool else user.team,
                 code=dc.customer_code(s))
    s.add(c)
    s.flush()
    if clean(body.contact_name):
        s.add(Contact(customer_id=c.id, name=body.contact_name.strip(), phone=clean(body.contact_phone)))
    s.commit()
    return {"id": c.id, "code": c.code}


@router.get("/customers/options")
def customer_options(user: User = Depends(current_user), s: Session = Depends(get_session)):
    """Pickers (new lead, visit plan): my customers that have not exited, plus 公海 for claiming."""
    cfg = get_settings()
    ids = [u.id for u in visible_users(s, user)]
    rows = s.exec(select(Customer).where(Customer.owner_id.in_(ids))).all()
    st = dc.statuses(s, cfg, rows)
    return [{"id": c.id, "name": c.name, "bucket": st[c.id]}
            for c in sorted(rows, key=lambda c: c.name) if st[c.id] not in ("INVALID", "CHURNED")]


@router.get("/customers/{cid}")
def get_customer(cid: int, user: User = Depends(current_user), s: Session = Depends(get_session)):
    cfg = get_settings()
    c = customer_or_404(s, user, cid)
    nm = names(s)
    leads = s.exec(select(Lead).where(Lead.customer_id == c.id).order_by(Lead.created_at.desc())).all()
    steps = last_next_steps(s, [l.id for l in leads])
    visits = s.exec(select(Visit).where(Visit.customer_id == c.id, Visit.recorded_at != None)  # noqa: E711
                    .order_by(Visit.plan_date.desc())).all()
    orders = s.exec(select(ErpOrder).where(ErpOrder.customer_id == c.id).order_by(ErpOrder.order_date.desc())).all()
    bucket = dc.status(s, cfg, c)
    return {
        "customer": c.model_dump(mode="json"), "bucket": bucket, "owner": nm.get(c.owner_id),
        "can_edit": can_edit_customer(s, user, c),
        "contacts": [x.model_dump() for x in s.exec(select(Contact).where(Contact.customer_id == c.id)).all()],
        "leads": [lead_card(cfg, l, c, nm.get(l.owner_id), steps.get(l.id), user.lang) for l in leads],
        "visits": [{"id": v.id, "date": v.plan_date.isoformat(), "owner": nm.get(v.owner_id),
                    "cust_commit": v.cust_commit, "our_commit": v.our_commit,
                    "next_what": v.next_what, "next_date": v.next_date.isoformat() if v.next_date else None}
                   for v in visits[:20]],
        "orders": [{"order_no": o.order_no, "date": o.order_date.isoformat(),
                    "amount": round(cfg.to_base(o.amount, o.currency), 2),
                    "due": round(cfg.to_base(o.amount - o.paid_amount, o.currency), 2),
                    "due_date": o.due_date.isoformat() if o.due_date else None} for o in orders[:20]],
    }


class CustomerPatch(BaseModel):
    name: str | None = None
    country: str | None = None
    industry: str | None = None
    address: str | None = None
    need: str | None = None
    profile: str | None = None
    lat: float | None = None
    lng: float | None = None


@router.patch("/customers/{cid}")
def patch_customer(cid: int, body: CustomerPatch, user: User = Depends(current_user),
                   s: Session = Depends(get_session)):
    c = customer_or_404(s, user, cid)
    if not can_edit_customer(s, user, c):
        raise HTTPException(403, "先认领这家客户")
    for k, v in body.model_dump(exclude_unset=True).items():
        if k == "name":
            v = clean(v)
            if not v:
                raise bad("客户名不能为空")
            c.name_norm = dc.norm_name(v)
        setattr(c, k, clean(v))
    s.add(c)
    s.commit()
    return {"ok": True}


@router.post("/customers/{cid}/claim")
def claim(cid: int, user: User = Depends(current_user), s: Session = Depends(get_session)):
    c = customer_or_404(s, user, cid)
    try:
        dc.claim(s, c, user)
    except dc.CustomerError as e:
        raise bad(str(e))
    s.commit()
    return {"ok": True}


class AssignIn(BaseModel):
    owner_id: int


@router.post("/customers/{cid}/assign")
def assign(cid: int, body: AssignIn, user: User = Depends(current_user), s: Session = Depends(get_session)):
    if user.role not in ("MANAGER", "ADMIN"):
        raise HTTPException(403, "只有主管可以指派")
    c = customer_or_404(s, user, cid)
    target = next((u for u in visible_users(s, user) if u.id == body.owner_id), None)
    if not target:
        raise bad("不能指派给这个人")
    c.owner_id, c.team = target.id, target.team
    for lead in s.exec(select(Lead).where(Lead.customer_id == c.id, Lead.status == "OPEN")).all():
        lead.owner_id = target.id
        s.add(lead)
    s.add(c)
    s.commit()
    return {"ok": True}


class ExitIn(BaseModel):
    reason: str
    note: str | None = None


@router.post("/customers/{cid}/invalid")
def invalid(cid: int, body: ExitIn, user: User = Depends(current_user), s: Session = Depends(get_session)):
    c = customer_or_404(s, user, cid)
    if c.owner_id and not can_edit_customer(s, user, c):
        raise HTTPException(403, "不是你的客户")
    try:
        dc.mark_invalid(s, get_settings(), c, body.reason, body.note)
    except dc.CustomerError as e:
        raise bad(str(e))
    s.commit()
    return {"ok": True}


@router.post("/customers/{cid}/churn")
def churn(cid: int, body: ExitIn, user: User = Depends(current_user), s: Session = Depends(get_session)):
    c = customer_or_404(s, user, cid)
    if not can_edit_customer(s, user, c):
        raise HTTPException(403, "不是你的客户")
    try:
        dc.mark_churned(s, get_settings(), c, body.reason, body.note)
    except dc.CustomerError as e:
        raise bad(str(e))
    s.commit()
    return {"ok": True}


@router.post("/customers/{cid}/reopen")
def reopen(cid: int, user: User = Depends(current_user), s: Session = Depends(get_session)):
    c = customer_or_404(s, user, cid)
    if not can_edit_customer(s, user, c):
        raise HTTPException(403, "不是你的客户")
    dc.reopen(c)
    s.add(c)
    s.commit()
    return {"ok": True}


class ContactIn(BaseModel):
    name: str = Field(min_length=1)
    title: str | None = None
    phone: str | None = None
    role: str | None = None
    motivator: str | None = None


@router.post("/customers/{cid}/contacts")
def add_contact(cid: int, body: ContactIn, user: User = Depends(current_user), s: Session = Depends(get_session)):
    c = customer_or_404(s, user, cid)
    if not can_edit_customer(s, user, c):
        raise HTTPException(403, "先认领这家客户")
    if body.role and body.role not in ("DECISION", "INFLUENCER", "BLOCKER", "EXECUTOR"):
        raise bad("角色只能是 决策 / 影响 / 反对 / 执行")
    x = Contact(customer_id=c.id, **{k: clean(v) for k, v in body.model_dump().items()})
    s.add(x)
    s.commit()
    return {"id": x.id}
