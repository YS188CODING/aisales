"""Login, sessions, and who may see or change what.

- Personal accounts only. Passwords stored as PBKDF2 hashes; failed logins rate limited.
- SALES see their own customers and leads plus the 公海 pool;
  MANAGER sees their team; ADMIN sees everything.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time
from collections import defaultdict

from fastapi import Depends, HTTPException, Request
from sqlmodel import Session, select

from aisales.db import get_session
from aisales.models import Customer, Lead, User, Visit

_ITER = 200_000
_FAILS: dict[str, list[float]] = defaultdict(list)
MAX_FAILS, WINDOW_S = 5, 600


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), _ITER).hex()
    return f"pbkdf2${_ITER}${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, it, salt, digest = stored.split("$")
    except ValueError:
        return False
    calc = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(it)).hex()
    return hmac.compare_digest(calc, digest)


def rate_limited(key: str) -> bool:
    now = time.time()
    _FAILS[key] = [t for t in _FAILS[key] if now - t < WINDOW_S]
    return len(_FAILS[key]) >= MAX_FAILS


def record_fail(key: str) -> None:
    _FAILS[key].append(time.time())


def clear_fails(key: str) -> None:
    _FAILS.pop(key, None)


def secret_key() -> str:
    key = os.getenv("SECRET_KEY")
    if key:
        return key
    if os.getenv("DEMO_MODE", "").lower() in ("1", "true", "yes"):
        return "demo-only-secret-change-me"
    raise RuntimeError("Set SECRET_KEY (a long random string) before starting the server")


def current_user(request: Request, s: Session = Depends(get_session)) -> User:
    uid = request.session.get("uid")
    user = s.get(User, uid) if uid else None
    if not user or not user.active:
        raise HTTPException(401, "请先登录 Please log in")
    return user


def require_admin(user: User = Depends(current_user)) -> User:
    if user.role != "ADMIN":
        raise HTTPException(403, "只有管理员可以操作 Admins only")
    return user


# --- data scope --------------------------------------------------------------

def visible_users(s: Session, user: User) -> list[User]:
    """People whose records this user may see."""
    if user.role == "ADMIN":
        return s.exec(select(User).where(User.active == True)).all()  # noqa: E712
    if user.role == "MANAGER":
        return s.exec(select(User).where(User.team == user.team, User.active == True)).all()  # noqa: E712
    return [user]


def _sees_owner(s: Session, user: User, owner_id: int | None) -> bool:
    if user.role == "ADMIN" or owner_id == user.id:
        return True
    if user.role == "MANAGER" and owner_id:
        owner = s.get(User, owner_id)
        return bool(owner and owner.team == user.team)
    return False


def can_view_customer(s: Session, user: User, c: Customer) -> bool:
    return c.owner_id is None or _sees_owner(s, user, c.owner_id)


def can_edit_customer(s: Session, user: User, c: Customer) -> bool:
    if c.owner_id is None:                       # 公海: claim first, or a manager assigns
        return user.role in ("ADMIN", "MANAGER")
    return _sees_owner(s, user, c.owner_id)


def can_edit_lead(s: Session, user: User, lead: Lead) -> bool:
    return _sees_owner(s, user, lead.owner_id)


def can_edit_visit(s: Session, user: User, v: Visit) -> bool:
    return _sees_owner(s, user, v.owner_id)
