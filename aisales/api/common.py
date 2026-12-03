"""Shared helpers for the API modules."""
from __future__ import annotations

from fastapi import HTTPException
from sqlmodel import Session, select

from aisales.auth import visible_users
from aisales.models import User


def names(s: Session) -> dict[int, str]:
    return {u.id: u.name for u in s.exec(select(User)).all()}


def scope_ids(s: Session, user: User, scope: str = "me", owner_id: int | None = None) -> list[int]:
    """Whose records to show: me (default), my team, or one person I may see."""
    allowed = [u.id for u in visible_users(s, user)]
    if owner_id:
        if owner_id not in allowed:
            raise HTTPException(403, "看不到这个人的数据")
        return [owner_id]
    return allowed if scope == "team" else [user.id]


def bad(message: str, missing: list | None = None) -> HTTPException:
    return HTTPException(400, {"message": message, "missing": missing or []})


def clean(v):
    return (v.strip() or None) if isinstance(v, str) else v
