"""Database tables.

Rules that keep the data trustworthy:
- Customer status is never stored; it is computed (domain/status.py).
- A project's stage only changes through domain/stages.py, which checks the gate
  against the database and writes a StageLog row.
- A project's stream (A/B/C) is set by the server when the project is created.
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
    lang: str = "en"


class Account(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(index=True)
    name_norm: str = Field(index=True, unique=True)
    code: str | None = Field(default=None, index=True)   # ERP customer code, filled by ERP
    country: str | None = None
    industry: str | None = None
    owner_id: int | None = Field(default=None, foreign_key="user.id", index=True)
    team: str | None = None
    notes: str | None = None
    churned_at: datetime | None = None
    churn_reason: str | None = None
    churn_note: str | None = None
    created_at: datetime = Field(default_factory=utcnow)


class Contact(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    account_id: int = Field(foreign_key="account.id", index=True)
    name: str
    title: str | None = None
    role_type: str | None = None        # DECISION / INFLUENCER / USER / BLOCKER
    phone: str | None = None
    email: str | None = None


class Project(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    account_id: int = Field(foreign_key="account.id", index=True)
    owner_id: int | None = Field(default=None, foreign_key="user.id", index=True)
    business_unit: str
    stream: str = Field(index=True)     # A / B / C, set by server at creation
    stage: str = Field(index=True)
    stage_entered_at: datetime = Field(default_factory=utcnow)
    status: str = Field(default="OPEN", index=True)   # OPEN / WON / LOST
    lost_reason: str | None = None
    lost_note: str | None = None
    # built-in fields that gates may require
    name: str
    need: str | None = None
    contact_id: int | None = Field(default=None, foreign_key="contact.id")
    source: str | None = None
    value_amount: float | None = None
    currency: str | None = None
    expected_close: date | None = None
    competitor: str | None = None
    annual_volume: str | None = None
    decision_process: str | None = None
    payment_terms: str | None = None
    test_result: str | None = None
    quote_ref: str | None = None
    extra: str = "{}"                   # JSON of company-specific fields (config.project_fields)
    created_by: int | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    def extra_dict(self) -> dict:
        try:
            return json.loads(self.extra or "{}")
        except json.JSONDecodeError:
            return {}

    def get_field(self, key: str):
        if key in type(self).model_fields:
            return getattr(self, key)
        return self.extra_dict().get(key)


class StageLog(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    project_id: int = Field(foreign_key="project.id", index=True)
    from_stage: str
    to_stage: str
    actor_id: int = Field(foreign_key="user.id")
    note: str | None = None
    at: datetime = Field(default_factory=utcnow, index=True)


class Activity(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    account_id: int = Field(foreign_key="account.id", index=True)
    project_id: int | None = Field(default=None, foreign_key="project.id", index=True)
    type: str = "NOTE"
    occurred_at: datetime = Field(default_factory=utcnow, index=True)
    summary: str
    consensus: str | None = None        # what the customer agreed
    next_step: str | None = None
    next_date: date | None = None
    author_id: int = Field(foreign_key="user.id")
    source: str = "MANUAL"              # MANUAL / AI_DRAFT
    created_at: datetime = Field(default_factory=utcnow)


class ErpOrder(SQLModel, table=True):
    """Orders, invoices and payments imported from the ERP (the system of record)."""
    id: int | None = Field(default=None, primary_key=True)
    order_no: str = Field(index=True, unique=True)
    account_id: int = Field(foreign_key="account.id", index=True)
    project_id: int | None = Field(default=None, foreign_key="project.id", index=True)
    order_date: date = Field(index=True)
    amount: float
    currency: str
    paid_amount: float = 0.0
    due_date: date | None = None
    imported_at: datetime = Field(default_factory=utcnow)


class Target(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    year: int = Field(index=True)
    user_id: int | None = Field(default=None, foreign_key="user.id", index=True)  # empty = company
    stream: str = "ALL"                 # A / B / C / ALL
    amount: float                       # in base currency


class AIDraft(SQLModel, table=True):
    """Every AI output is a draft. Records whether a person accepted it."""
    id: int | None = Field(default=None, primary_key=True)
    kind: str                           # visit_note / today
    actor_id: int = Field(foreign_key="user.id")
    input_text: str
    output_json: str
    model: str
    accepted: bool | None = None
    created_at: datetime = Field(default_factory=utcnow)
