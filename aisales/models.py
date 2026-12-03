"""Database tables. Names follow the glossary: Customer 客户, Lead 商机, Visit 拜访.

Rules that keep the data trustworthy:
- Customer status (公海/潜在/接触谈判/交易/流失) is computed, never stored.
- A lead's stage only changes in domain/gates.py, which checks the gate and
  writes a StageLog row with the real user.
- Codes (C-26-0001, OPP-L-2612-0001) are made by the server and never edited.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timezone

from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    email: str = Field(index=True, unique=True)
    name: str
    role: str = "SALES"                 # SALES / MANAGER / ADMIN
    team: str | None = None
    password_hash: str = ""
    active: bool = True
    lang: str = "zh"


class Customer(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    code: str | None = Field(default=None, index=True)      # C-26-0001, set when created
    erp_code: str | None = Field(default=None, index=True)  # the ERP's own code, filled by import
    name: str = Field(index=True)
    name_norm: str = Field(index=True, unique=True)
    country: str | None = None
    industry: str | None = None
    address: str | None = None
    lat: float | None = None            # for visit check-in distance
    lng: float | None = None
    profile: str | None = None          # 档案: what we know (features, terms, competitors...)
    need: str | None = None             # what the potential customer wants
    source: str | None = None           # EXHIBITION / WEBSITE / MARKETING / REFERRAL ...
    owner_id: int | None = Field(default=None, foreign_key="user.id", index=True)  # empty = 公海
    team: str | None = None
    invalid_at: datetime | None = None  # exit 1: 无效 (potential customer)
    invalid_reason: str | None = None
    churned_at: datetime | None = None  # exit 3: 流失 (customer after 90)
    churn_reason: str | None = None
    exit_note: str | None = None
    created_at: datetime = Field(default_factory=utcnow)


class Contact(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    customer_id: int = Field(foreign_key="customer.id", index=True)
    name: str
    title: str | None = None
    phone: str | None = None
    role: str | None = None             # DECISION / INFLUENCER / BLOCKER / EXECUTOR
    motivator: str | None = None        # what this person cares about


class Lead(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    code: str = Field(index=True, unique=True)              # OPP-L-2612-0001
    customer_id: int = Field(foreign_key="customer.id", index=True)
    owner_id: int | None = Field(default=None, foreign_key="user.id", index=True)
    business_unit: str
    origin: str = "NEW_CUSTOMER"        # NEW_CUSTOMER / NEW_PROJECT, set by server at creation
    stage: str = Field(default="START", index=True)
    stage_entered_at: datetime = Field(default_factory=utcnow)
    status: str = Field(default="OPEN", index=True)        # OPEN / LOST
    lost_reason: str | None = None
    lost_note: str | None = None
    name: str
    detail: str                         # 商机详情: the rep's own words, required
    contact_name: str | None = None
    amount: float | None = None         # estimated amount; empty shows "—"
    currency: str = "CNY"
    data: str = "{}"                    # gate fields from config.lead_fields (JSON)
    created_by: int | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    def fields(self) -> dict:
        try:
            return json.loads(self.data or "{}")
        except json.JSONDecodeError:
            return {}

    def get(self, key: str):
        if key in ("detail", "contact_name", "amount"):
            return getattr(self, key)
        return self.fields().get(key)

    def set_fields(self, values: dict) -> None:
        d = self.fields()
        d.update(values)
        self.data = json.dumps(d, ensure_ascii=False)


class StageLog(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    lead_id: int = Field(foreign_key="lead.id", index=True)
    from_stage: str
    to_stage: str                       # a stage code, or LOST
    actor_id: int = Field(foreign_key="user.id")
    note: str | None = None
    at: datetime = Field(default_factory=utcnow, index=True)


class Visit(SQLModel, table=True):
    """One row = the plan and, once done, its record (plan and record side by side)."""
    id: int | None = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="user.id", index=True)
    customer_id: int = Field(foreign_key="customer.id", index=True)
    lead_id: int | None = Field(default=None, foreign_key="lead.id", index=True)
    # plan
    plan_date: date = Field(index=True)
    plan_time: str | None = None        # "09:30"
    purpose: str = ""                   # what to achieve
    # check-in (never blocks; far away is kept as a warning)
    checkin_at: datetime | None = None
    checkin_distance_m: int | None = None
    # record
    recorded_at: datetime | None = Field(default=None, index=True)
    company_update: str | None = None   # A 公司层面变化
    people_update: str | None = None    # B 决策人/支持者/反对者变化
    price_update: str | None = None     # C 价格与付款方式变化
    cust_commit: str | None = None      # 共识: customer promised
    our_commit: str | None = None       # 共识: we promised
    next_dept: str | None = None        # 下一步: who does what by when
    next_who: str | None = None
    next_date: date | None = Field(default=None, index=True)
    next_what: str | None = None
    next_done: bool = False
    support_type: str | None = None     # 需要支持: PRODUCT / QUOTE / SOLUTION / PRODUCTION / AFTER_SALES
    support_who: str | None = None
    support_what: str | None = None
    source: str = "MANUAL"              # MANUAL / AI_DRAFT
    created_at: datetime = Field(default_factory=utcnow)


class ErpOrder(SQLModel, table=True):
    """Orders and payments imported from the ERP (the system of record for money)."""
    id: int | None = Field(default=None, primary_key=True)
    order_no: str = Field(index=True, unique=True)
    customer_id: int = Field(foreign_key="customer.id", index=True)
    lead_id: int | None = Field(default=None, foreign_key="lead.id", index=True)
    order_date: date = Field(index=True)
    amount: float
    currency: str
    paid_amount: float = 0.0
    due_date: date | None = None
    imported_at: datetime = Field(default_factory=utcnow)


class Target(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    year: int = Field(index=True)
    month: int | None = None            # empty = whole year
    user_id: int | None = Field(default=None, foreign_key="user.id", index=True)  # empty = company
    amount: float                       # sales target, base currency


class CodeSeq(SQLModel, table=True):
    key: str = Field(primary_key=True)  # e.g. OPP-L-2612 or C-26
    last: int = 0


class AIDraft(SQLModel, table=True):
    """Every AI output is a draft; records whether a person accepted it."""
    id: int | None = Field(default=None, primary_key=True)
    kind: str
    actor_id: int = Field(foreign_key="user.id")
    input_text: str
    output_json: str
    model: str
    accepted: bool | None = None
    created_at: datetime = Field(default_factory=utcnow)
