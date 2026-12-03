"""Admin: ERP import / export by file, targets, users."""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from aisales.auth import current_user, hash_password, require_admin
from aisales.config import get_settings
from aisales.db import get_session
from aisales.erp import files
from aisales.models import Target, User

router = APIRouter(prefix="/api")


@router.post("/erp/import/{kind}")
async def erp_import(kind: str, commit: bool = False, file: UploadFile = File(...),
                     user: User = Depends(require_admin), s: Session = Depends(get_session)):
    data = await file.read()
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(413, "文件超过 10MB")
    try:
        rows = files.read_rows(file.filename or "", data)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"文件读不出来：{e}")
    if kind == "customers":
        rep = files.import_customers(s, rows, commit)
    elif kind == "orders":
        rep = files.import_orders(s, get_settings(), rows, commit)
    else:
        raise HTTPException(404, "kind must be customers or orders")
    return rep.as_dict()


@router.get("/erp/export/{kind}.csv", response_class=PlainTextResponse)
def erp_export(kind: str, user: User = Depends(require_admin), s: Session = Depends(get_session)):
    cfg = get_settings()
    if kind == "new_customers":
        rows = files.export_new_customers(s, cfg)
    elif kind == "orders_to_create":
        rows = files.export_orders_to_create(s, cfg)
    else:
        raise HTTPException(404, "kind must be new_customers or orders_to_create")
    return PlainTextResponse(files.to_csv(rows), media_type="text/csv",
                             headers={"Content-Disposition": f"attachment; filename={kind}.csv"})


@router.get("/erp/template/{kind}.csv", response_class=PlainTextResponse)
def erp_template(kind: str, user: User = Depends(current_user)):
    cols = {"customers": files.CUSTOMER_COLS, "orders": files.ORDER_COLS}.get(kind)
    if not cols:
        raise HTTPException(404, "unknown template")
    return PlainTextResponse(",".join(cols) + "\n", media_type="text/csv",
                             headers={"Content-Disposition": f"attachment; filename={kind}_template.csv"})


class TargetIn(BaseModel):
    year: int
    month: int | None = Field(default=None, ge=1, le=12)
    user_id: int | None = None
    amount: float = Field(ge=0)


@router.put("/targets")
def set_target(body: TargetIn, user: User = Depends(require_admin), s: Session = Depends(get_session)):
    t = s.exec(select(Target).where(Target.year == body.year, Target.month == body.month,
                                    Target.user_id == body.user_id)).first() or Target(**body.model_dump())
    t.amount = body.amount
    s.add(t)
    s.commit()
    return {"ok": True}


class UserIn(BaseModel):
    email: str
    name: str
    role: str = "SALES"
    team: str | None = None
    password: str = Field(min_length=8)


@router.post("/users")
def create_user(body: UserIn, user: User = Depends(require_admin), s: Session = Depends(get_session)):
    if body.role not in ("SALES", "MANAGER", "ADMIN"):
        raise HTTPException(400, "role must be SALES, MANAGER or ADMIN")
    email = body.email.strip().lower()
    if s.exec(select(User).where(User.email == email)).first():
        raise HTTPException(409, "这个邮箱已有账号")
    u = User(email=email, name=body.name.strip(), role=body.role, team=body.team,
             password_hash=hash_password(body.password))
    s.add(u)
    s.commit()
    return {"id": u.id}
