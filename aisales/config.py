"""Company settings, loaded once from YAML and validated.

The process (stages, gate fields, exits, reasons) lives in config/company.yaml,
so another B2B company adapts AISales by editing YAML, not code.
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, Field, model_validator

ROOT = Path(__file__).resolve().parent.parent
CORE_LEAD_FIELDS = {"detail", "contact_name", "amount"}
CORE_LABELS = {
    "detail": {"zh": "商机详情（需求）", "en": "Lead details (need)"},
    "contact_name": {"zh": "联系人", "en": "Contact"},
    "amount": {"zh": "预估金额", "en": "Estimated amount"},
}


class Label(BaseModel):
    zh: str
    en: str

    def get(self, lang: str) -> str:
        return self.en if lang == "en" else self.zh


class Company(BaseModel):
    name: str
    base_currency: str = "CNY"
    default_language: str = "zh"
    fx_rates: dict[str, float] = Field(default_factory=lambda: {"CNY": 1.0})


class BusinessUnit(BaseModel):
    code: str
    letter: str
    name: Label


class LeadField(BaseModel):
    key: str
    label: Label
    type: str = "text"                  # text | number | yesno | choice
    options: list[str] = Field(default_factory=list)


class Stage(BaseModel):
    code: str
    name: Label
    color: str
    probability: float
    next_step: Label
    gate: list[str] = Field(default_factory=list)


class CustomerStatusRules(BaseModel):
    approach_stages: list[str]
    active_stages: list[str]
    active_order_months: int = 12


class Coded(BaseModel):
    code: str
    name: Label


class Settings(BaseModel):
    company: Company
    business_units: list[BusinessUnit]
    countries: list[str] = Field(default_factory=list)
    lead_fields: list[LeadField] = Field(default_factory=list)
    stages: list[Stage]
    stuck_days: int = 45
    customer_status: CustomerStatusRules
    invalid_reasons: list[str]
    lost_reasons: list[str]
    churn_reasons: list[str]
    support_types: list[Coded] = Field(default_factory=list)
    checkin_radius_m: int = 500

    @model_validator(mode="after")
    def _check(self) -> "Settings":
        codes = [s.code for s in self.stages]
        if len(set(codes)) != len(codes):
            raise ValueError("stage codes must be unique")
        if "LOST" in codes:
            raise ValueError("LOST is reserved for lost leads")
        for name in ("approach_stages", "active_stages"):
            bad = set(getattr(self.customer_status, name)) - set(codes)
            if bad:
                raise ValueError(f"customer_status.{name} has unknown stages: {sorted(bad)}")
        known = CORE_LEAD_FIELDS | {f.key for f in self.lead_fields}
        for st in self.stages:
            bad = set(st.gate) - known
            if bad:
                raise ValueError(f"stage {st.code}: unknown gate fields {sorted(bad)}")
        if self.company.base_currency not in self.company.fx_rates:
            raise ValueError("fx_rates must include the base currency")
        return self

    # --- helpers -----------------------------------------------------------
    @property
    def stage_codes(self) -> list[str]:
        return [s.code for s in self.stages]

    def stage(self, code: str) -> Stage | None:
        return next((s for s in self.stages if s.code == code), None)

    def stage_index(self, code: str) -> int:
        return self.stage_codes.index(code) if code in self.stage_codes else -1

    def next_stage(self, code: str) -> Stage | None:
        i = self.stage_index(code)
        return self.stages[i + 1] if 0 <= i < len(self.stages) - 1 else None

    def bu(self, code: str) -> BusinessUnit | None:
        return next((b for b in self.business_units if b.code == code), None)

    def lead_field(self, key: str) -> LeadField | None:
        return next((f for f in self.lead_fields if f.key == key), None)

    def field_label(self, key: str, lang: str = "zh") -> str:
        f = self.lead_field(key)
        if f:
            return f.label.get(lang)
        return CORE_LABELS.get(key, {}).get(lang, key)

    def to_base(self, amount: float | None, currency: str | None) -> float:
        if not amount:
            return 0.0
        rate = self.company.fx_rates.get((currency or self.company.base_currency).upper())
        if rate is None:
            raise ValueError(f"no fx rate for currency {currency}")
        return float(amount) * rate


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
