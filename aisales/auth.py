"""Login, sessions and who may see or change what.

- Personal accounts only (no shared password). Passwords stored as PBKDF2 hashes.
- Failed logins are rate limited per email + IP.
- SALES see their own customers plus the unowned pool; MANAGER sees their team;
  ADMIN sees everything.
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
from aisales.models import Account, Project, User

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
        raise HTTPException(401, "Please log in")
    return user


def require_admin(user: User = Depends(current_user)) -> User:
    if user.role != "ADMIN":
        raise HTTPException(403, "Admins only")
    return user


# --- data scope -------------------------------------------------------------

def visible_users(s: Session, user: User) -> list[User]:
    """People whose records this user may see (and report on)."""
    if user.role == "ADMIN":
        return s.exec(select(User).where(User.active == True)).all()  # noqa: E712
    if user.role == "MANAGER":
        return s.exec(select(User).where(User.team == user.team, User.active == True)).all()  # noqa: E712
    return [user]


def can_view_account(s: Session, user: User, acc: Account) -> bool:
    if user.role == "ADMIN" or acc.owner_id is None or acc.owner_id == user.id:
        return True
    if user.role == "MANAGER":
        owner = s.get(User, acc.owner_id)
        return bool(owner and owner.team == user.team)
    return False


def can_edit_account(s: Session, user: User, acc: Account) -> bool:
    if acc.owner_id is None:
        return user.role in ("ADMIN", "MANAGER")
    return can_view_account(s, user, acc)


def can_edit_project(s: Session, user: User, p: Project) -> bool:
    if user.role == "ADMIN" or p.owner_id == user.id:
        return True
    if user.role == "MANAGER":
        owner = s.get(User, p.owner_id) if p.owner_id else None
        return bool(owner and owner.team == user.team)
    return False
