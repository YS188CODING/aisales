"""ERP data exchange by file (Excel .xlsx or .csv).

The ERP is the system of record for customer codes, orders and payments.
The CRM is the system of record for leads, contacts, activities and projects.

Import (ERP -> CRM), always preview first, then commit:
  customers: code, name, country, industry
  orders:    order_no, customer_code (or customer_name), order_date, amount,
             currency, paid_amount, due_date, project_id (optional)
Export (CRM -> ERP):
  new_customers: customers that reached ACTIVE but have no ERP code yet
  won_projects:  projects at the final stage, to create sales orders from

Re-importing the same file is safe: customers match on code or normalized
name, orders on order_no.
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime

from sqlmodel import Session, select

from aisales.config import Settings
from aisales.domain.status import compute_statuses
from aisales.models import Account, ErpOrder, Project

CUSTOMER_COLS = ["code", "name", "country", "industry"]
ORDER_COLS = ["order_no", "customer_code", "customer_name", "order_date", "amount", "currency",
              "paid_amount", "due_date", "project_id"]


def norm_name(name: str) -> str:
    n = (name or "").lower()
    n = re.sub(r"\b(co|ltd|limited|inc|llc|corp|corporation|company|gmbh)\b\.?", "", n)
    n = re.sub(r"(有限公司|股份|集团|公司)", "", n)
    return re.sub(r"[\s.,()（）\-_&]+", "", n)


def read_rows(filename: str, data: bytes) -> list[dict]:
    if filename.lower().endswith(".xlsx"):
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        ws = wb.worksheets[0]
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            return []
        head = [str(h or "").strip().lower() for h in rows[0]]
        return [dict(zip(head, r)) for r in rows[1:] if any(v not in (None, "") for v in r)]
    text = data.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    return [{(k or "").strip().lower(): v for k, v in row.items()} for row in reader]


def _date(v) -> date | None:
    if v in (None, ""):
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d.%m.%Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(str(v).strip(), fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unreadable date '{v}'")


def _num(v) -> float:
    if v in (None, ""):
        return 0.0
    return float(str(v).replace(",", "").strip())


@dataclass
class ImportReport:
    kind: str
    commit: bool
    created: int = 0
    updated: int = 0
    errors: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"kind": self.kind, "committed": self.commit and not self.errors,
                "created": self.created, "updated": self.updated, "errors": self.errors[:50],
                "error_count": len(self.errors)}


def import_customers(s: Session, rows: list[dict], commit: bool) -> ImportReport:
    rep = ImportReport("customers", commit)
    for i, r in enumerate(rows, start=2):
        name = str(r.get("name") or "").strip()
        code = str(r.get("code") or "").strip() or None
        if not name:
            rep.errors.append(f"row {i}: name is empty")
            continue
        acc = (s.exec(select(Account).where(Account.code == code)).first() if code else None) \
            or s.exec(select(Account).where(Account.name_norm == norm_name(name))).first()
        if acc:
            rep.updated += 1
        else:
            acc = Account(name=name, name_norm=norm_name(name))
            rep.created += 1
        acc.code = code or acc.code
        acc.country = r.get("country") or acc.country
        acc.industry = r.get("industry") or acc.industry
        s.add(acc)
        s.flush()
    _finish(s, rep)
    return rep


def import_orders(s: Session, cfg: Settings, rows: list[dict], commit: bool) -> ImportReport:
    rep = ImportReport("orders", commit)
    for i, r in enumerate(rows, start=2):
        try:
            order_no = str(r.get("order_no") or "").strip()
            if not order_no:
                raise ValueError("order_no is empty")
            code = str(r.get("customer_code") or "").strip()
            cname = str(r.get("customer_name") or "").strip()
            acc = (s.exec(select(Account).where(Account.code == code)).first() if code else None) \
                or (s.exec(select(Account).where(Account.name_norm == norm_name(cname))).first() if cname else None)
            if not acc:
                raise ValueError(f"customer '{code or cname}' not found; import customers first")
            currency = str(r.get("currency") or cfg.company.base_currency).upper()
            cfg.to_base(1, currency)            # raises if currency has no rate
            pid = r.get("project_id")
            project = None
            if pid not in (None, ""):
                project = s.get(Project, int(_num(pid)))
                if not project or project.account_id != acc.id:
                    raise ValueError(f"project {pid} does not belong to this customer")
            o = s.exec(select(ErpOrder).where(ErpOrder.order_no == order_no)).first()
            if o:
                rep.updated += 1
            else:
                o = ErpOrder(order_no=order_no, account_id=acc.id, order_date=date.today(),
                             amount=0, currency=currency)
                rep.created += 1
            o.account_id = acc.id
            o.project_id = project.id if project else o.project_id
            o.order_date = _date(r.get("order_date")) or o.order_date
            o.amount = _num(r.get("amount"))
            o.currency = currency
            o.paid_amount = _num(r.get("paid_amount"))
            o.due_date = _date(r.get("due_date"))
            if o.amount <= 0:
                raise ValueError("amount must be positive")
            s.add(o)
            s.flush()
        except (ValueError, TypeError) as e:
            rep.errors.append(f"row {i}: {e}")
    _finish(s, rep)
    return rep


def _finish(s: Session, rep: ImportReport) -> None:
    # all-or-nothing: any error, or preview mode, discards the changes
    if rep.commit and not rep.errors:
        s.commit()
    else:
        s.rollback()


def export_new_customers(s: Session, cfg: Settings) -> list[dict]:
    accs = s.exec(select(Account).where(Account.code == None)).all()  # noqa: E711
    st = compute_statuses(s, cfg, accs)
    return [{"crm_id": a.id, "name": a.name, "country": a.country or "", "industry": a.industry or ""}
            for a in accs if st[a.id] == "ACTIVE"]


def export_won_projects(s: Session, cfg: Settings) -> list[dict]:
    rows = []
    for p in s.exec(select(Project).where(Project.status == "WON")).all():
        acc = s.get(Account, p.account_id)
        rows.append({"project_id": p.id, "customer_code": acc.code or "", "customer_name": acc.name,
                     "project": p.name, "business_unit": p.business_unit,
                     "value": p.value_amount or 0, "currency": p.currency or cfg.company.base_currency,
                     "payment_terms": p.payment_terms or "", "quote_ref": p.quote_ref or ""})
    return rows


def to_csv(rows: list[dict]) -> str:
    if not rows:
        return ""
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()
