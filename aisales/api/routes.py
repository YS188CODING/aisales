"""JSON API. Every write checks the logged-in user's rights; no route trusts
user IDs, stages or streams sent by the browser."""
from __future__ import annotations

import json
from datetime import date

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from aisales import auth
from aisales.ai.visit_note import draft_visit_note
from aisales.ai.gateway import llm
from aisales.auth import current_user, require_admin
from aisales.config import BUILTIN_PROJECT_FIELDS, get_settings
from aisales.db import get_session
from aisales.domain import stages as sm
from aisales.domain.metrics import dashboard
from aisales.domain.status import StreamError, assign_stream, compute_status, compute_statuses
from aisales.domain.today import build_today
from aisales.erp import files as erp
from aisales.models import (AIDraft, Account, Activity, Contact, ErpOrder, Project, StageLog,
                            Target, User, utcnow)

router = APIRouter(prefix="/api")
cfg = get_settings


# --- helpers -----------------------------------------------------------------

def _account_or_404(s: Session, user: User, aid: int) -> Account:
    acc = s.get(Account, aid)
    if not acc or not auth.can_view_account(s, user, acc):
        raise HTTPException(404, "Customer not found")
    return acc


def _project_or_404(s: Session, user: User, pid: int) -> Project:
    p = s.get(Project, pid)
    if not p:
        raise HTTPException(404, "Project not found")
    acc = s.get(Account, p.account_id)
    if not (auth.can_edit_project(s, user, p) or auth.can_view_account(s, user, acc)):
        raise HTTPException(404, "Project not found")
    return p


def _user_names(s: Session) -> dict[int, str]:
    return {u.id: u.name for u in s.exec(select(User)).all()}


def _project_json(s: Session, p: Project, names: dict[int, str], acc: Account | None = None) -> dict:
    acc = acc or s.get(Account, p.account_id)
    st = cfg().stage(p.stage)
    d = p.model_dump(exclude={"extra"})
    d.update(extra=p.extra_dict(), account_name=acc.name if acc else None,
             owner_name=names.get(p.owner_id), days_in_stage=sm.days_in_stage(p),
             overdue=sm.is_overdue(cfg(), p), probability=st.probability if st else None,
             value_base=cfg().to_base(p.value_amount, p.currency))
    return d


# --- me / config -------------------------------------------------------------

@router.get("/me")
def me(user: User = Depends(current_user)):
    return {"id": user.id, "name": user.name, "email": user.email, "role": user.role,
            "team": user.team, "lang": user.lang}


class LangIn(BaseModel):
    lang: str


@router.post("/me/lang")
def set_lang(body: LangIn, user: User = Depends(current_user), s: Session = Depends(get_session)):
    if body.lang not in ("en", "zh"):
        raise HTTPException(400, "lang must be en or zh")
    user.lang = body.lang
    s.add(user)
    s.commit()
    return {"ok": True}


@router.get("/config")
def config(user: User = Depends(current_user)):
    c = cfg()
    lang = user.lang
    return {
        "company": c.company.name, "currency": c.company.base_currency,
        "currencies": list(c.company.fx_rates),
        "business_units": [{"code": b.code, "name": b.name.get(lang)} for b in c.business_units],
        "stages": [{"code": st.code, "name": st.name.get(lang), "probability": st.probability,
                    "max_days": st.max_days,
                    "gate": [sm.rule_label(c, r, lang)[1] for r in st.gate]} for st in c.stages],
        "lead_sources": c.lead_sources, "lost_reasons": c.lost_reasons,
        "churn_reasons": c.churn_reasons, "activity_types": c.activity_types,
        "project_fields": [{"key": f.key, "label": f.label.get(lang)} for f in c.project_fields],
        "builtin_labels": {k: c.field_label(k, lang) for k in BUILTIN_PROJECT_FIELDS},
        "performance": c.performance.model_dump(),
        "ai": "ai" if llm.available else "rules",
    }


@router.get("/users")
def users(user: User = Depends(current_user), s: Session = Depends(get_session)):
    return [{"id": u.id, "name": u.name, "team": u.team, "role": u.role}
            for u in auth.visible_users(s, user)]


# --- customers ---------------------------------------------------------------

@router.get("/accounts")
def list_accounts(status: str | None = None, q: str | None = None,
                  user: User = Depends(current_user), s: Session = Depends(get_session)):
    accs = [a for a in s.exec(select(Account).order_by(Account.name)).all()
            if auth.can_view_account(s, user, a)]
    if q:
        accs = [a for a in accs if q.lower() in a.name.lower()]
    st = compute_statuses(s, cfg(), accs)
    names = _user_names(s)
    projects = s.exec(select(Project).where(Project.account_id.in_([a.id for a in accs] or [-1]))).all()
    open_by: dict[int, list[Project]] = {}
    for p in projects:
        if p.status == "OPEN":
            open_by.setdefault(p.account_id, []).append(p)
    counts = {k: 0 for k in ("SUSPECT", "POTENTIAL", "APPROACH", "ACTIVE", "CHURNED")}
    rows = []
    for a in accs:
        counts[st[a.id]] += 1
        if status and st[a.id] != status.upper():
            continue
        ops = open_by.get(a.id, [])
        rows.append({"id": a.id, "name": a.name, "code": a.code, "country": a.country,
                     "industry": a.industry, "status": st[a.id], "owner_id": a.owner_id,
                     "owner_name": names.get(a.owner_id), "open_projects": len(ops),
                     "pipeline": round(sum(cfg().to_base(p.value_amount, p.currency) for p in ops), 2)})
    return {"counts": counts, "rows": rows}


class AccountIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    country: str | None = None
    industry: str | None = None
    notes: str | None = None
    claim: bool = True          # put it in my name (otherwise it goes to the public pool)


@router.post("/accounts")
def create_account(body: AccountIn, user: User = Depends(current_user), s: Session = Depends(get_session)):
    nn = erp.norm_name(body.name)
    dup = s.exec(select(Account).where(Account.name_norm == nn)).first()
    if dup:
        raise HTTPException(409, {"message": "This customer already exists", "id": dup.id,
                                  "name": dup.name, "owner": _user_names(s).get(dup.owner_id)})
    acc = Account(name=body.name.strip(), name_norm=nn, country=body.country, industry=body.industry,
                  notes=body.notes, owner_id=user.id if body.claim else None,
                  team=user.team if body.claim else None)
    s.add(acc)
    s.commit()
    s.refresh(acc)
    return {"id": acc.id, "status": compute_status(s, cfg(), acc)}


@router.get("/accounts/{aid}")
def get_account(aid: int, user: User = Depends(current_user), s: Session = Depends(get_session)):
    acc = _account_or_404(s, user, aid)
    names = _user_names(s)
    projects = s.exec(select(Project).where(Project.account_id == aid)
                      .order_by(Project.created_at.desc())).all()
    acts = s.exec(select(Activity).where(Activity.account_id == aid)
                  .order_by(Activity.occurred_at.desc())).all()
    orders = s.exec(select(ErpOrder).where(ErpOrder.account_id == aid)
                    .order_by(ErpOrder.order_date.desc())).all()
    return {
        **acc.model_dump(exclude={"name_norm"}),
        "status": compute_status(s, cfg(), acc), "owner_name": names.get(acc.owner_id),
        "can_edit": auth.can_edit_account(s, user, acc),
        "contacts": [c.model_dump() for c in s.exec(select(Contact).where(Contact.account_id == aid)).all()],
        "projects": [_project_json(s, p, names, acc) for p in projects],
        "activities": [{**a.model_dump(), "author_name": names.get(a.author_id)} for a in acts],
        "orders": [o.model_dump() for o in orders],
    }


class AccountPatch(BaseModel):
    name: str | None = None
    country: str | None = None
    industry: str | None = None
    notes: str | None = None


@router.patch("/accounts/{aid}")
def patch_account(aid: int, body: AccountPatch, user: User = Depends(current_user),
                  s: Session = Depends(get_session)):
    acc = _account_or_404(s, user, aid)
    if not auth.can_edit_account(s, user, acc):
        raise HTTPException(403, "You cannot edit this customer")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(acc, k, v)
    if body.name:
        acc.name_norm = erp.norm_name(body.name)
    s.add(acc)
    s.commit()
    return {"ok": True}


@router.post("/accounts/{aid}/claim")
def claim_account(aid: int, user: User = Depends(current_user), s: Session = Depends(get_session)):
    acc = _account_or_404(s, user, aid)
    if acc.owner_id is not None:
        raise HTTPException(409, "This customer already has an owner")
    acc.owner_id, acc.team = user.id, user.team
    s.add(acc)
    s.commit()
    return {"ok": True, "status": compute_status(s, cfg(), acc)}


class AssignIn(BaseModel):
    owner_id: int


@router.post("/accounts/{aid}/assign")
def assign_account(aid: int, body: AssignIn, user: User = Depends(current_user),
                   s: Session = Depends(get_session)):
    if user.role not in ("MANAGER", "ADMIN"):
        raise HTTPException(403, "Only managers can assign customers")
    acc = _account_or_404(s, user, aid)
    target = s.get(User, body.owner_id)
    if not target or target not in auth.visible_users(s, user):
        raise HTTPException(400, "Unknown sales rep")
    acc.owner_id, acc.team = target.id, target.team
    for p in s.exec(select(Project).where(Project.account_id == aid, Project.status == "OPEN")).all():
        p.owner_id = target.id
        s.add(p)
    s.add(acc)
    s.commit()
    return {"ok": True}


class ChurnIn(BaseModel):
    reason: str
    note: str | None = None


@router.post("/accounts/{aid}/churn")
def churn_account(aid: int, body: ChurnIn, user: User = Depends(current_user),
                  s: Session = Depends(get_session)):
    acc = _account_or_404(s, user, aid)
    if not auth.can_edit_account(s, user, acc):
        raise HTTPException(403, "You cannot edit this customer")
    reason = body.reason.upper()
    if reason not in cfg().churn_reasons:
        raise HTTPException(400, "Choose a churn reason: " + ", ".join(cfg().churn_reasons))
    if s.exec(select(Project).where(Project.account_id == aid, Project.status == "OPEN")).first():
        raise HTTPException(409, "Close the open projects first (mark them won or lost)")
    acc.churned_at, acc.churn_reason, acc.churn_note = utcnow(), reason, body.note
    s.add(acc)
    s.commit()
    return {"ok": True}


class ContactIn(BaseModel):
    name: str = Field(min_length=1)
    title: str | None = None
    role_type: str | None = None
    phone: str | None = None
    email: str | None = None


@router.post("/accounts/{aid}/contacts")
def add_contact(aid: int, body: ContactIn, user: User = Depends(current_user),
                s: Session = Depends(get_session)):
    acc = _account_or_404(s, user, aid)
    if not auth.can_edit_account(s, user, acc):
        raise HTTPException(403, "You cannot edit this customer")
    c = Contact(account_id=aid, **body.model_dump())
    s.add(c)
    s.commit()
    s.refresh(c)
    return c.model_dump()


# --- projects ----------------------------------------------------------------

@router.get("/projects")
def list_projects(stage: str | None = None, stream: str | None = None,
                  status: str = "OPEN", owner_id: int | None = None,
                  user: User = Depends(current_user), s: Session = Depends(get_session)):
    uids = [u.id for u in auth.visible_users(s, user)]
    qy = select(Project).where(Project.owner_id.in_(uids))
    if status != "ALL":
        qy = qy.where(Project.status == status.upper())
    if stage:
        qy = qy.where(Project.stage == stage)
    if stream:
        qy = qy.where(Project.stream == stream.upper())
    if owner_id:
        qy = qy.where(Project.owner_id == owner_id)
    names = _user_names(s)
    rows = [_project_json(s, p, names) for p in s.exec(qy).all()]
    rows.sort(key=lambda r: (-r["overdue"], -r["days_in_stage"]))
    return rows


class ProjectIn(BaseModel):
    account_id: int
    name: str = Field(min_length=1, max_length=200)
    business_unit: str
    repeat_business: bool = False
    need: str | None = None
    source: str | None = None
    contact_id: int | None = None
    value_amount: float | None = None
    currency: str | None = None
    expected_close: date | None = None


@router.post("/projects")
def create_project(body: ProjectIn, user: User = Depends(current_user), s: Session = Depends(get_session)):
    c = cfg()
    acc = _account_or_404(s, user, body.account_id)
    if acc.owner_id is None:
        acc.owner_id, acc.team = user.id, user.team        # opening a project claims the customer
    elif not auth.can_edit_account(s, user, acc):
        raise HTTPException(403, "This customer belongs to another rep")
    if body.business_unit not in [b.code for b in c.business_units]:
        raise HTTPException(400, "Unknown business unit")
    if body.source and body.source not in c.lead_sources:
        raise HTTPException(400, "Unknown lead source")
    if body.contact_id:
        ct = s.get(Contact, body.contact_id)
        if not ct or ct.account_id != acc.id:
            raise HTTPException(400, "Contact does not belong to this customer")
    currency = (body.currency or c.company.base_currency).upper()
    if currency not in c.company.fx_rates:
        raise HTTPException(400, "Unknown currency")
    try:
        stream = assign_stream(compute_status(s, c, acc), body.repeat_business)
    except StreamError as e:
        raise HTTPException(400, str(e))
    if acc.churned_at:                                     # a new project is a win-back attempt
        acc.churned_at = acc.churn_reason = acc.churn_note = None
    p = Project(account_id=acc.id, owner_id=acc.owner_id, business_unit=body.business_unit,
                stream=stream, stage=c.stages[0].code, name=body.name.strip(), need=body.need,
                source=body.source, contact_id=body.contact_id, value_amount=body.value_amount,
                currency=currency, expected_close=body.expected_close, created_by=user.id)
    s.add(acc)
    s.add(p)
    s.flush()
    s.add(StageLog(project_id=p.id, from_stage="NEW", to_stage=p.stage, actor_id=user.id,
                   note=f"created, stream {stream}"))
    s.commit()
    s.refresh(p)
    return _project_json(s, p, _user_names(s), acc)


@router.get("/projects/{pid}")
def get_project(pid: int, user: User = Depends(current_user), s: Session = Depends(get_session)):
    p = _project_or_404(s, user, pid)
    names = _user_names(s)
    gate = sm.check_gate(s, cfg(), p, user.lang)
    logs = s.exec(select(StageLog).where(StageLog.project_id == pid).order_by(StageLog.at)).all()
    acts = s.exec(select(Activity).where(Activity.project_id == pid)
                  .order_by(Activity.occurred_at.desc())).all()
    orders = s.exec(select(ErpOrder).where(ErpOrder.project_id == pid)).all()
    contacts = s.exec(select(Contact).where(Contact.account_id == p.account_id)).all()
    return {**_project_json(s, p, names),
            "can_edit": auth.can_edit_project(s, user, p),
            "gate": {"target": gate.target, "ok": gate.ok, "missing": gate.missing},
            "log": [{**l.model_dump(), "actor_name": names.get(l.actor_id)} for l in logs],
            "activities": [{**a.model_dump(), "author_name": names.get(a.author_id)} for a in acts],
            "orders": [o.model_dump() for o in orders],
            "contacts": [c.model_dump() for c in contacts]}


EDITABLE = BUILTIN_PROJECT_FIELDS | {"owner_id"}


@router.patch("/projects/{pid}")
def patch_project(pid: int, body: dict, user: User = Depends(current_user),
                  s: Session = Depends(get_session)):
    """Edit project fields. Stage, status and stream cannot be changed here."""
    c = cfg()
    p = _project_or_404(s, user, pid)
    if not auth.can_edit_project(s, user, p):
        raise HTTPException(403, "You cannot edit this project")
    custom = {f.key for f in c.project_fields}
    extra = p.extra_dict()
    for key, value in body.items():
        if isinstance(value, str):
            value = value.strip() or None
        if key in ("stage", "status", "stream", "account_id", "id"):
            raise HTTPException(400, f"'{key}' cannot be edited directly"
                                + ("; use the advance or lost actions" if key in ("stage", "status") else ""))
        if key in custom:
            extra[key] = value
            continue
        if key not in EDITABLE:
            raise HTTPException(400, f"Unknown field '{key}'")
        if key == "name" and not value:
            raise HTTPException(400, "Project name cannot be empty")
        if key == "owner_id":
            if user.role not in ("MANAGER", "ADMIN"):
                raise HTTPException(403, "Only managers can reassign projects")
            if value is None or s.get(User, int(value)) not in auth.visible_users(s, user):
                raise HTTPException(400, "Unknown sales rep")
            value = int(value)
        elif key == "contact_id" and value is not None:
            ct = s.get(Contact, int(value))
            if not ct or ct.account_id != p.account_id:
                raise HTTPException(400, "Contact does not belong to this customer")
            value = int(value)
        elif key == "test_result" and value is not None:
            value = str(value).upper()
            if value not in ("PASS", "FAIL", "PENDING"):
                raise HTTPException(400, "Test result must be PASS, FAIL or PENDING")
        elif key == "currency":
            value = (value or c.company.base_currency).upper()
            if value not in c.company.fx_rates:
                raise HTTPException(400, "Unknown currency")
        elif key == "source" and value is not None and value not in c.lead_sources:
            raise HTTPException(400, "Unknown lead source")
        elif key == "value_amount" and value is not None:
            value = float(value)
            if value < 0:
                raise HTTPException(400, "Value cannot be negative")
        elif key == "expected_close" and value is not None:
            value = date.fromisoformat(str(value))
        setattr(p, key, value)
    p.extra = json.dumps(extra, ensure_ascii=False)
    p.updated_at = utcnow()
    s.add(p)
    s.commit()
    return get_project(pid, user, s)


class AdvanceIn(BaseModel):
    note: str | None = None


@router.post("/projects/{pid}/advance")
def advance_project(pid: int, body: AdvanceIn, user: User = Depends(current_user),
                    s: Session = Depends(get_session)):
    p = _project_or_404(s, user, pid)
    if not auth.can_edit_project(s, user, p):
        raise HTTPException(403, "You cannot edit this project")
    try:
        sm.advance(s, cfg(), p, user, body.note, user.lang)
    except sm.StageError as e:
        raise HTTPException(409, {"message": str(e), "missing": e.missing})
    s.commit()
    return get_project(pid, user, s)


class LostIn(BaseModel):
    reason: str
    note: str | None = None


@router.post("/projects/{pid}/lost")
def lose_project(pid: int, body: LostIn, user: User = Depends(current_user),
                 s: Session = Depends(get_session)):
    p = _project_or_404(s, user, pid)
    if not auth.can_edit_project(s, user, p):
        raise HTTPException(403, "You cannot edit this project")
    try:
        sm.close_lost(s, cfg(), p, user, body.reason, body.note)
    except sm.StageError as e:
        raise HTTPException(400, str(e))
    s.commit()
    return get_project(pid, user, s)


# --- activities & AI ---------------------------------------------------------

class ActivityIn(BaseModel):
    account_id: int
    project_id: int | None = None
    type: str = "NOTE"
    summary: str = Field(min_length=1, max_length=4000)
    consensus: str | None = None
    next_step: str | None = None
    next_date: date | None = None
    ai_draft_id: int | None = None


@router.post("/activities")
def add_activity(body: ActivityIn, user: User = Depends(current_user), s: Session = Depends(get_session)):
    acc = _account_or_404(s, user, body.account_id)
    if not auth.can_edit_account(s, user, acc):
        raise HTTPException(403, "You cannot log activities for this customer")
    if body.type not in cfg().activity_types:
        raise HTTPException(400, "Unknown activity type")
    if body.project_id:
        p = s.get(Project, body.project_id)
        if not p or p.account_id != acc.id:
            raise HTTPException(400, "Project does not belong to this customer")
    a = Activity(account_id=acc.id, project_id=body.project_id, type=body.type, summary=body.summary,
                 consensus=body.consensus, next_step=body.next_step, next_date=body.next_date,
                 author_id=user.id, source="AI_DRAFT" if body.ai_draft_id else "MANUAL")
    if body.ai_draft_id:
        d = s.get(AIDraft, body.ai_draft_id)
        if d and d.actor_id == user.id:
            d.accepted = True
            s.add(d)
    s.add(a)
    s.commit()
    s.refresh(a)
    return a.model_dump()


class NoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=8000)
    project_id: int | None = None


@router.post("/ai/visit-note")
def ai_visit_note(body: NoteIn, user: User = Depends(current_user), s: Session = Depends(get_session)):
    competitors = sorted({p.competitor for p in s.exec(select(Project)).all() if p.competitor})
    try:
        out = draft_visit_note(body.text, user.lang, known_competitors=competitors)
    except ValueError as e:
        raise HTTPException(400, str(e))
    d = AIDraft(kind="visit_note", actor_id=user.id, input_text=body.text,
                output_json=json.dumps(out, ensure_ascii=False, default=str), model=out.get("model", "?"))
    s.add(d)
    s.commit()
    s.refresh(d)
    return {"draft_id": d.id, **out}


@router.get("/ai/stats")
def ai_stats(user: User = Depends(current_user), s: Session = Depends(get_session)):
    drafts = s.exec(select(AIDraft)).all()
    acc = sum(1 for d in drafts if d.accepted)
    return {"drafts": len(drafts), "accepted": acc,
            "acceptance_rate": round(acc / len(drafts), 3) if drafts else None}


# --- today & dashboard -------------------------------------------------------

@router.get("/today")
def today(scope: str = "me", user: User = Depends(current_user), s: Session = Depends(get_session)):
    people = auth.visible_users(s, user) if scope == "team" else [user]
    return build_today(s, cfg(), people, user.lang)


@router.get("/dashboard")
def get_dashboard(year: int | None = None, user: User = Depends(current_user),
                  s: Session = Depends(get_session)):
    return dashboard(s, cfg(), auth.visible_users(s, user), year)


# --- admin: targets, users, ERP ----------------------------------------------

class TargetIn(BaseModel):
    year: int
    user_id: int
    stream: str
    amount: float = Field(ge=0)


@router.put("/targets")
def set_target(body: TargetIn, user: User = Depends(require_admin), s: Session = Depends(get_session)):
    if body.stream not in ("A", "B", "C"):
        raise HTTPException(400, "stream must be A, B or C")
    t = s.exec(select(Target).where(Target.year == body.year, Target.user_id == body.user_id,
                                    Target.stream == body.stream)).first() \
        or Target(year=body.year, user_id=body.user_id, stream=body.stream, amount=0)
    t.amount = body.amount
    s.add(t)
    s.commit()
    return {"ok": True}


class UserIn(BaseModel):
    email: str
    name: str
    password: str = Field(min_length=8)
    role: str = "SALES"
    team: str | None = None


@router.post("/users")
def create_user(body: UserIn, user: User = Depends(require_admin), s: Session = Depends(get_session)):
    if body.role not in ("SALES", "MANAGER", "ADMIN"):
        raise HTTPException(400, "role must be SALES, MANAGER or ADMIN")
    if s.exec(select(User).where(User.email == body.email.lower())).first():
        raise HTTPException(409, "Email already in use")
    u = User(email=body.email.lower(), name=body.name, role=body.role, team=body.team,
             password_hash=auth.hash_password(body.password))
    s.add(u)
    s.commit()
    return {"id": u.id}


@router.post("/erp/import/{kind}")
async def erp_import(kind: str, commit: bool = Query(False), file: UploadFile = File(...),
                     user: User = Depends(require_admin), s: Session = Depends(get_session)):
    data = await file.read()
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(413, "File larger than 10 MB")
    try:
        rows = erp.read_rows(file.filename or "", data)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"Cannot read file: {e}")
    if kind == "customers":
        rep = erp.import_customers(s, rows, commit)
    elif kind == "orders":
        rep = erp.import_orders(s, cfg(), rows, commit)
    else:
        raise HTTPException(404, "kind must be customers or orders")
    return {"rows": len(rows), **rep.as_dict()}


@router.get("/erp/export/{kind}.csv", response_class=PlainTextResponse)
def erp_export(kind: str, user: User = Depends(require_admin), s: Session = Depends(get_session)):
    if kind == "new_customers":
        rows = erp.export_new_customers(s, cfg())
    elif kind == "won_projects":
        rows = erp.export_won_projects(s, cfg())
    else:
        raise HTTPException(404, "kind must be new_customers or won_projects")
    return PlainTextResponse(erp.to_csv(rows), media_type="text/csv",
                             headers={"Content-Disposition": f"attachment; filename={kind}.csv"})


@router.get("/erp/template/{kind}.csv", response_class=PlainTextResponse)
def erp_template(kind: str, user: User = Depends(current_user)):
    cols = {"customers": erp.CUSTOMER_COLS, "orders": erp.ORDER_COLS}.get(kind)
    if not cols:
        raise HTTPException(404, "kind must be customers or orders")
    return PlainTextResponse(",".join(cols) + "\n", media_type="text/csv",
                             headers={"Content-Disposition": f"attachment; filename={kind}_template.csv"})
