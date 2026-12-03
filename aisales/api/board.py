"""看板, 排行榜, 我的 (me / language / settings for the app)."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlmodel import Session

from aisales.ai.gateway import llm
from aisales.api.common import scope_ids
from aisales.auth import current_user, visible_users
from aisales.config import CORE_LABELS, get_settings
from aisales.db import get_session
from aisales.domain import board as db_
from aisales.domain import rank as dr
from aisales.domain.customers import BUCKET_LABELS, BUCKETS
from aisales.models import User

router = APIRouter(prefix="/api")


@router.get("/board")
def board(scope: str = "me", user: User = Depends(current_user), s: Session = Depends(get_session)):
    ids = scope_ids(s, user, scope)
    return db_.build(s, get_settings(), ids, company_scope=(scope == "team" and user.role == "ADMIN"),
                     lang=user.lang)


@router.get("/rank")
def rank(period: str = "month", user: User = Depends(current_user), s: Session = Depends(get_session)):
    return dr.build(s, get_settings(), user, period if period in ("week", "month", "quarter", "year") else "month")


@router.get("/me")
def me(user: User = Depends(current_user)):
    return {"id": user.id, "name": user.name, "email": user.email, "role": user.role, "team": user.team,
            "lang": user.lang, "ai": "ai" if llm.available else "rules"}


class LangIn(BaseModel):
    lang: str


@router.post("/me/lang")
def set_lang(body: LangIn, user: User = Depends(current_user), s: Session = Depends(get_session)):
    if body.lang in ("zh", "en"):
        user.lang = body.lang
        s.add(user)
        s.commit()
    return {"lang": user.lang}


@router.get("/config")
def config(user: User = Depends(current_user)):
    cfg = get_settings()
    lang = user.lang
    return {
        "company": cfg.company.name, "currency": cfg.company.base_currency,
        "currencies": list(cfg.company.fx_rates),
        "business_units": [{"code": b.code, "name": b.name.get(lang)} for b in cfg.business_units],
        "countries": cfg.countries,
        "stages": [{"code": s.code, "name": s.name.get(lang), "color": s.color,
                    "next_step": s.next_step.get(lang),
                    "gate": [cfg.field_label(k, lang) for k in s.gate]} for s in cfg.stages],
        "buckets": [{"code": b, "name": BUCKET_LABELS[b]["en" if lang == "en" else "zh"]} for b in BUCKETS],
        "invalid_reasons": cfg.invalid_reasons, "lost_reasons": cfg.lost_reasons,
        "churn_reasons": cfg.churn_reasons,
        "support_types": [{"code": t.code, "name": t.name.get(lang)} for t in cfg.support_types],
        "field_labels": {**{k: v["en" if lang == "en" else "zh"] for k, v in CORE_LABELS.items()},
                         **{f.key: f.label.get(lang) for f in cfg.lead_fields}},
        "stuck_days": cfg.stuck_days,
    }


@router.get("/users")
def users(user: User = Depends(current_user), s: Session = Depends(get_session)):
    return [{"id": u.id, "name": u.name, "role": u.role, "team": u.team} for u in visible_users(s, user)]
