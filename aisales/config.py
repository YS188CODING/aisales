"""Company settings: loaded once from YAML and validated.

Everything company-specific (stages, gates, currencies, business units,
performance weights) comes from here, so a new company only edits YAML.
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, model_validator

ROOT = Path(__file__).resolve().parent.parent
BUILTIN_PROJECT_FIELDS = {
    "name", "need", "contact_id", "source", "value_amount", "currency",
    "expected_close", "competitor", "annual_volume", "decision_process",
    "payment_terms", "test_result", "quote_ref",
}


class Label(BaseModel):
    en: str
    zh: str | None = None

    def get(self, lang: str) -> str:
        return (self.zh if lang == "zh" and self.zh else self.en)


class Company(BaseModel):
    name: str
    base_currency: str = "USD"
    default_language: str = "en"
    fx_rates: dict[str, float] = Field(default_factory=lambda: {"USD": 1.0})


class Coded(BaseModel):
    code: str
    name: Label


class ProjectField(BaseModel):
    key: str
    label: Label


class GateRule(BaseModel):
    field: str | None = None
    equals: Any = None
    activity: str | None = None
    min: int = 1
    erp_orders: int | None = None
    erp_paid: int | None = None

    @model_validator(mode="after")
    def _one_kind(self) -> "GateRule":
        kinds = [self.field, self.activity, self.erp_orders, self.erp_paid]
        if sum(k is not None for k in kinds) != 1:
            raise ValueError("each gate rule needs exactly one of: field, activity, erp_orders, erp_paid")
        return self


class Stage(BaseModel):
    code: str
    name: Label
    probability: float
    max_days: int | None = None
    gate: list[GateRule] = Field(default_factory=list)


class CustomerStatusRules(BaseModel):
    approach_stages: list[str]
    active_stages: list[str]
    active_order_months: int = 12


class Performance(BaseModel):
    score_weights: dict[str, float] = Field(default_factory=lambda: {"A": 0.5, "B": 0.25, "C": 0.25})
    min_open_c_projects: int = 5
    no_new_project_alert_days: int = 30


class Settings(BaseModel):
    company: Company
    business_units: list[Coded]
    lead_sources: list[str]
    project_fields: list[ProjectField] = Field(default_factory=list)
    stages: list[Stage]
    lost_reasons: list[str]
    churn_reasons: list[str]
    customer_status: CustomerStatusRules
    performance: Performance = Field(default_factory=Performance)
    activity_types: list[str] = Field(default_factory=lambda: ["VISIT", "CALL", "NOTE"])

    @model_validator(mode="after")
    def _check(self) -> "Settings":
        codes = [s.code for s in self.stages]
        if len(set(codes)) != len(codes):
            raise ValueError("stage codes must be unique")
        if "LOST" in codes:
            raise ValueError("LOST is reserved for closed projects")
        known = set(codes)
        for name in ("approach_stages", "active_stages"):
            bad = set(getattr(self.customer_status, name)) - known
            if bad:
                raise ValueError(f"customer_status.{name} has unknown stages: {sorted(bad)}")
        fields = BUILTIN_PROJECT_FIELDS | {f.key for f in self.project_fields}
        acts = set(self.activity_types)
        for st in self.stages:
            for r in st.gate:
                if r.field and r.field not in fields:
                    raise ValueError(f"stage {st.code}: unknown field '{r.field}'")
                if r.activity and r.activity not in acts:
                    raise ValueError(f"stage {st.code}: unknown activity type '{r.activity}'")
        if self.company.base_currency not in self.company.fx_rates:
            raise ValueError("fx_rates must include the base currency")
        return self

    # helpers -----------------------------------------------------------
    @property
    def stage_codes(self) -> list[str]:
        return [s.code for s in self.stages]

    def stage(self, code: str) -> Stage | None:
        return next((s for s in self.stages if s.code == code), None)

    def next_stage(self, code: str) -> Stage | None:
        codes = self.stage_codes
        if code not in codes or codes.index(code) == len(codes) - 1:
            return None
        return self.stages[codes.index(code) + 1]

    @property
    def final_stage(self) -> str:
        return self.stages[-1].code

    def to_base(self, amount: float | None, currency: str | None) -> float:
        if not amount:
            return 0.0
        rate = self.company.fx_rates.get((currency or self.company.base_currency).upper())
        if rate is None:
            raise ValueError(f"no fx rate for currency {currency}")
        return float(amount) * rate

    def field_label(self, key: str, lang: str = "en") -> str:
        for f in self.project_fields:
            if f.key == key:
                return f.label.get(lang)
        return BUILTIN_LABELS.get(key, {}).get(lang) or BUILTIN_LABELS.get(key, {}).get("en") or key


BUILTIN_LABELS = {
    "name": {"en": "Project name", "zh": "项目名称"},
    "need": {"en": "Customer need", "zh": "客户需求"},
    "contact_id": {"en": "Customer contact", "zh": "客户联系人"},
    "source": {"en": "Lead source", "zh": "线索来源"},
    "value_amount": {"en": "Estimated value", "zh": "预估金额"},
    "currency": {"en": "Currency", "zh": "币种"},
    "expected_close": {"en": "Expected close date", "zh": "预计成交日"},
    "competitor": {"en": "Competitor", "zh": "竞争对手"},
    "annual_volume": {"en": "Annual volume", "zh": "年用量"},
    "decision_process": {"en": "Decision process", "zh": "决策流程"},
    "payment_terms": {"en": "Payment terms", "zh": "付款条件"},
    "test_result": {"en": "Test result (PASS/FAIL)", "zh": "测试结论"},
    "quote_ref": {"en": "Confirmed quote reference", "zh": "已确认报价单号"},
}


def config_path() -> Path:
    env = os.getenv("AISALES_CONFIG")
    if env:
        return Path(env)
    own = ROOT / "config" / "company.yaml"
    return own if own.exists() else ROOT / "config" / "company.example.yaml"


@lru_cache
def get_settings() -> Settings:
    with open(config_path(), encoding="utf-8") as f:
        return Settings.model_validate(yaml.safe_load(f))
