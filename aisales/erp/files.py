"""ERP data exchange by file (Excel .xlsx or .csv). ERP = back office, CRM = frontline.

The ERP owns customer codes, orders and payments; the CRM owns potential customers,
leads, contacts and visits.

Import (ERP -> CRM), always preview first, then commit; all-or-nothing:
  customers: erp_code, name, country, industry
  orders:    order_no, customer_code (or customer_name), order_date, amount,
             currency, paid_amount, due_date, lead_code (optional)
Export (CRM -> ERP):
  new_customers: trading (ACTIVE) customers without an ERP code yet
  orders_to_create: leads at 90 / 100, to create sales orders from
Re-importing the same file is safe: customers match on ERP code or normalized name,
orders on order_no.
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from datetime import date, datetime

from sqlmodel import Session, select

from aisales.config import Settings
from aisales.domain.customers import customer_code, norm_name, statuses
from aisales.models import Customer, ErpOrder, Lead

CUSTOMER_COLS = ["erp_code", "name", "country", "industry"]
ORDER_COLS = ["order_no", "customer_code", "customer_name", "order_date", "amount", "currency",
              "paid_amount", "due_date", "lead_code"]


def read_rows(filename: str, data: bytes) -> list[dict]:
    if filename.lower().endswith(".xlsx"):
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        rows = list(wb.worksheets[0].iter_rows(values_only=True))
        if not rows:
            return []
        head = [str(h or "").strip().lower() for h in rows[0]]
        return [dict(zip(head, r)) for r in rows[1:] if any(v not in (None, "") for v in r)]
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig")))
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
    raise ValueError(f"日期看不懂 unreadable date '{v}'")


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
                "created": self.created, "updated": self.updated,
                "errors": self.errors[:50], "error_count": len(self.errors)}


def _find_customer(s: Session, code: str | None, name: str | None) -> Customer | None:
    c = s.exec(select(Customer).where(Customer.erp_code == code)).first() if code else None
    if not c and name:
        c = s.exec(select(Customer).where(Customer.name_norm == norm_name(name))).first()
    return c


def import_customers(s: Session, rows: list[dict], commit: bool) -> ImportReport:
    rep = ImportReport("customers", commit)
    for i, r in enumerate(rows, start=2):
        name = str(r.get("name") or "").strip()
        code = str(r.get("erp_code") or r.get("code") or "").strip() or None
        if not name:
            rep.errors.append(f"第 {i} 行 row {i}: 客户名为空 name is empty")
            continue
        c = _find_customer(s, code, name)
        if c:
            rep.updated += 1
        else:
            c = Customer(name=name, name_norm=norm_name(name), code=customer_code(s), source="ERP")
            rep.created += 1
        c.erp_code = code or c.erp_code
        c.country = r.get("country") or c.country
        c.industry = r.get("industry") or c.industry
        s.add(c)
        s.flush()
    _finish(s, rep)
    return rep


def import_orders(s: Session, cfg: Settings, rows: list[dict], commit: bool) -> ImportReport:
    rep = ImportReport("orders", commit)
    for i, r in enumerate(rows, start=2):
        try:
            order_no = str(r.get("order_no") or "").strip()
            if not order_no:
                raise ValueError("order_no 为空")
            c = _find_customer(s, str(r.get("customer_code") or "").strip() or None,
                               str(r.get("customer_name") or "").strip() or None)
            if not c:
                raise ValueError("找不到客户，请先导入客户 customer not found; import customers first")
            currency = str(r.get("currency") or cfg.company.base_currency).upper()
            cfg.to_base(1, currency)
            lead = None
            if r.get("lead_code"):
                lead = s.exec(select(Lead).where(Lead.code == str(r["lead_code"]).strip())).first()
                if not lead or lead.customer_id != c.id:
                    raise ValueError(f"商机 {r['lead_code']} 不属于这家客户")
            o = s.exec(select(ErpOrder).where(ErpOrder.order_no == order_no)).first()
            if o:
                rep.updated += 1
            else:
                o = ErpOrder(order_no=order_no, customer_id=c.id, order_date=date.today(), amount=0,
                             currency=currency)
                rep.created += 1
            o.customer_id = c.id
            o.lead_id = lead.id if lead else o.lead_id
            o.order_date = _date(r.get("order_date")) or o.order_date
            o.amount = _num(r.get("amount"))
            o.currency = currency
            o.paid_amount = _num(r.get("paid_amount"))
            o.due_date = _date(r.get("due_date"))
            if o.amount <= 0:
                raise ValueError("金额必须大于 0 amount must be positive")
            s.add(o)
            s.flush()
        except (ValueError, TypeError) as e:
            rep.errors.append(f"第 {i} 行 row {i}: {e}")
    _finish(s, rep)
    return rep


def _finish(s: Session, rep: ImportReport) -> None:
    if rep.commit and not rep.errors:
        s.commit()
    else:
        s.rollback()


def export_new_customers(s: Session, cfg: Settings) -> list[dict]:
    cs = s.exec(select(Customer).where(Customer.erp_code == None)).all()  # noqa: E711
    st = statuses(s, cfg, cs)
    return [{"crm_code": c.code, "name": c.name, "country": c.country or "", "industry": c.industry or ""}
            for c in cs if st[c.id] == "ACTIVE"]


def export_orders_to_create(s: Session, cfg: Settings) -> list[dict]:
    rows = []
    for lead in s.exec(select(Lead).where(Lead.status == "OPEN",
                                          Lead.stage.in_(cfg.customer_status.active_stages))).all():
        c = s.get(Customer, lead.customer_id)
        f = lead.fields()
        rows.append({"lead_code": lead.code, "customer_code": c.erp_code or "", "customer_name": c.name,
                     "lead": lead.name, "business_unit": lead.business_unit, "stage": lead.stage,
                     "amount": lead.amount or "", "currency": lead.currency,
                     "payment_terms": f.get("payment_terms", ""), "invoice_type": f.get("invoice_type", ""),
                     "prepayment": f.get("prepayment", ""), "lead_time": f.get("lead_time", ""),
                     "logistics": f.get("logistics", "")})
    return rows


def to_csv(rows: list[dict]) -> str:
    if not rows:
        return ""
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()
