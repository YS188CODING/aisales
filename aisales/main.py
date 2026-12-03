"""AISales web app. Run: uvicorn aisales.main:app"""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Form, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlmodel import Session, select
from starlette.middleware.sessions import SessionMiddleware

from aisales import auth
from aisales.api import admin, board, customers, leads, visits
from aisales.config import get_settings
from aisales.db import get_session, init_db
from aisales.models import User

WEB = Path(__file__).parent / "web"
DEMO = os.getenv("DEMO_MODE", "").lower() in ("1", "true", "yes")
PAGES = {"board", "customers", "customer", "leads", "lead", "visits", "rank", "me", "admin"}


@asynccontextmanager
async def lifespan(app: FastAPI):
    get_settings()          # fail fast on a broken company.yaml
    init_db()
    yield


app = FastAPI(title="AISales", lifespan=lifespan)
app.add_middleware(SessionMiddleware, secret_key=auth.secret_key(), max_age=12 * 3600,
                   same_site="lax", https_only=os.getenv("HTTPS_ONLY", "").lower() in ("1", "true"))
for r in (board.router, customers.router, leads.router, visits.router, admin.router):
    app.include_router(r)
app.mount("/static", StaticFiles(directory=WEB), name="static")


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/login")
def login_page():
    return FileResponse(WEB / "login.html")


@app.get("/api/login-info")
def login_info():
    return {"company": get_settings().company.name, "demo": DEMO}


@app.post("/auth/login")
def login(request: Request, email: str = Form(...), password: str = Form(...),
          s: Session = Depends(get_session)):
    email = email.strip().lower()
    key = f"{email}|{request.client.host if request.client else '-'}"
    if auth.rate_limited(key):
        return JSONResponse({"detail": "失败次数太多，10 分钟后再试 Too many attempts, try again in 10 minutes"}, 429)
    user = s.exec(select(User).where(User.email == email)).first()
    if not user or not user.active or not auth.verify_password(password, user.password_hash):
        auth.record_fail(key)
        return JSONResponse({"detail": "邮箱或密码不对 Wrong email or password"}, 401)
    auth.clear_fails(key)
    request.session.clear()
    request.session["uid"] = user.id
    return {"ok": True}


@app.post("/auth/logout")
def logout(request: Request):
    request.session.clear()
    return {"ok": True}


@app.get("/")
def root(request: Request):
    return RedirectResponse("/board.html" if request.session.get("uid") else "/login")


@app.get("/{page}.html")
def page(page: str, request: Request):
    if page not in PAGES:
        return JSONResponse({"detail": "Not found"}, 404)
    if not request.session.get("uid"):
        return RedirectResponse(f"/login?next=/{page}.html")
    return FileResponse(WEB / f"{page}.html", headers={"Cache-Control": "no-store"})
