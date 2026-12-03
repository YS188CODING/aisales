"""Create a demo company that shows every feature with a realistic story.

    python -m scripts.seed_demo          # adds demo data to an empty database
    python -m scripts.seed_demo --reset  # wipes the database first

All people and companies are fictional. Dates are relative to today, so the
demo always looks current. Every login uses the password: demo1234

Cast
  Grace Lee     grace@demo.com    ADMIN    Sales director, sees everything
  Daniel Wu     daniel@demo.com   MANAGER  Team East manager
  Anna Chen     anna@demo.com     SALES    Team East. Strong in current business, few new customers
  Ben Park      ben@demo.com      SALES    Team East. Hunter: many new customers, little revenue yet
  Carlos Silva  carlos@demo.com   SALES    Team West. Balanced, but some deals are stuck
"""
from __future__ import annotations

import json
import sys
from datetime import date, datetime, timedelta, timezone

from sqlmodel import Session, SQLModel, select

from aisales.auth import hash_password
from aisales.config import get_settings
from aisales.db import engine, init_db
from aisales.erp.files import norm_name
from aisales.models import (Account, Activity, Contact, ErpOrder, Project, StageLog, Target,
                            User)

PASSWORD = "demo1234"
TODAY = date.today()
NOW = datetime.now(timezone.utc).replace(microsecond=0)
YEAR = TODAY.year


def ago(days: int) -> datetime:
    return NOW - timedelta(days=days)


def dago(days: int) -> date:
    return TODAY - timedelta(days=days)


USERS = [
    ("grace@demo.com", "Grace Lee", "ADMIN", None),
    ("daniel@demo.com", "Daniel Wu", "MANAGER", "East"),
    ("anna@demo.com", "Anna Chen", "SALES", "East"),
    ("ben@demo.com", "Ben Park", "SALES", "East"),
    ("carlos@demo.com", "Carlos Silva", "SALES", "West"),
]

# name, owner, country, industry, ERP code, notes, contacts [(name, title, role)]
ACCOUNTS = [
    ("Northwind Electronics", "anna", "China", "Electronics", "C-1001",
     "Largest customer. Buys heat-resistant PCB labels for 3 factories.",
     [("Liu Yang", "Purchasing Manager", "DECISION"), ("Zhou Min", "Process Engineer", "INFLUENCER")]),
    ("BluePeak Automotive", "anna", "Germany", "Automotive", "C-1002",
     "Tier-1 supplier. Tyre and engine-bay labels. Strict quality audits.",
     [("Jonas Weber", "Quality Lead", "DECISION")]),
    ("Sunrise Medical Devices", "anna", "Thailand", "Medical", "C-1003",
     "Sterilisation-proof labels. Opening a second plant next year.",
     [("Somchai P.", "Plant Manager", "DECISION"), ("Nok K.", "Buyer", "USER")]),
    ("Harbor Foods", "anna", "Vietnam", "Food", None,
     "Met at Food Pack Expo. Freezer labels for seafood packaging.",
     [("Tran Thi Lan", "Packaging Engineer", "INFLUENCER")]),
    ("Apex Battery Systems", "ben", "China", "Energy", None,
     "Fast-growing EV battery maker. Needs flame-retardant labels and UV curing line.",
     [("Wang Lei", "R&D Director", "DECISION"), ("Chen Hui", "Buyer", "USER")]),
    ("Greenfield Packaging", "ben", "Malaysia", "Packaging", None,
     "Referral from Northwind. Evaluating a UV curing system for their print line.",
     [("Aisha Rahman", "Operations Manager", "DECISION")]),
    ("Orion Cable & Wire", "ben", "Vietnam", "Cables", None,
     "Cable marking labels. Price-sensitive; current supplier is a local brand.",
     [("Nguyen Van Minh", "Purchasing", "DECISION")]),
    ("Lotus Cosmetics", "ben", "Thailand", "Cosmetics", None,
     "Premium cosmetics brand. Wants metallic labels that survive oils.",
     [("Ploy S.", "Brand Manager", "INFLUENCER")]),
    ("Pacific Solar Panels", "ben", "USA", "Energy", None,
     "Outdoor labels for solar panels, 25-year UV resistance required.",
     [("Mike Turner", "Engineering Manager", "DECISION")]),
    ("Summit Steel Works", "carlos", "Brazil", "Steel", "C-2001",
     "High-temperature steel coil tags. Long-time customer of the West team.",
     [("Rafael Costa", "Plant Director", "DECISION")]),
    ("Vertex Printing", "carlos", "Mexico", "Printing", "C-2002",
     "Bought one UV curing line two years ago. Consumables customer.",
     [("Lucia Ramos", "Production Manager", "DECISION")]),
    ("Redwood Logistics", "carlos", "USA", "Logistics", None,
     "Warehouse asset tags. Decision keeps slipping.",
     [("Sarah Kim", "Warehouse Ops Lead", "INFLUENCER")]),
    ("Crystal Glassworks", "carlos", "Mexico", "Glass", "C-2003",
     "Lost to a cheaper competitor last spring. Marked churned.",
     [("Diego Herrera", "Buyer", "DECISION")]),
    # unowned: the public pool (SUSPECT), e.g. names from a trade show
    ("Maple Furniture Group", None, "Canada", "Furniture", None,
     "Business card from Interzum trade show. Not contacted yet.", []),
    ("Delta Pharma Labs", None, "India", "Pharma", None,
     "Website enquiry: needs labels for cold-chain vials.", []),
]

# account, owner, business unit, name, stage, stream, value, currency, days in stage,
# extra overrides, [activities: (days ago, type, summary, consensus, next step, next date offset)]
PROJECTS = [
    # --- Anna: strong current business (A), one expansion (B), one new customer (C)
    ("Northwind Electronics", "anna", "MATERIALS", "2026 PCB label annual contract", "100", "A", 480000, "USD", 120,
     {}, [(110, "MEETING", "Annual contract signed for 3 factories.", "Price fixed for 12 months", None, None)]),
    ("Northwind Electronics", "anna", "EQUIPMENT", "UV curing line for Factory 3", "60", "B", 210000, "USD", 25,
     {"competitor": "CureTech"},
     [(6, "VISIT", "Demo on site went well. Zhou Min will compare curing speed with their current line.",
       "Engineering likes the speed", "Send energy-use comparison and meet the plant director", -1)]),
    ("BluePeak Automotive", "anna", "MATERIALS", "Tyre labels 2026 renewal", "90", "A", 260000, "EUR", 20,
     {}, [(4, "CALL", "Jonas confirmed the audit passed. Waiting for PO after budget release.",
           "Audit passed", "Follow up on PO date", 5)]),
    ("Sunrise Medical Devices", "anna", "MATERIALS", "Sterilisation labels - Plant 1", "100", "A", 3500000, "THB", 200,
     {}, [(190, "VISIT", "Signed. Monthly orders.", None, None, None)]),
    ("Harbor Foods", "anna", "MATERIALS", "Freezer labels for seafood packs", "30", "C", 1200000000, "VND", 10,
     {}, [(10, "VISIT", "Visited the Hai Phong plant. They need labels that stick at -40 C on wet film.",
           "Will test our samples", "Send 3 sample rolls of freezer grade", 2)]),
    # --- Ben: hunter, many C projects, little revenue
    ("Apex Battery Systems", "ben", "MATERIALS", "Flame-retardant cell labels", "60", "C", 350000, "USD", 30,
     {"competitor": "LabelPro", "sample_sent": "Yes, 5 rolls on " + dago(28).isoformat()},
     [(9, "VISIT", "Wang Lei says the samples passed the UL burn test internally. Competitor LabelPro is also testing.",
       "Our sample passed first round", "Get the written test report and ask for decision process", 3)]),
    ("Apex Battery Systems", "ben", "EQUIPMENT", "UV curing for battery pack line", "30", "C", 420000, "USD", 12,
     {}, [(12, "MEETING", "Intro meeting with R&D. Line starts in Q3.", None, "Prepare layout proposal", 10)]),
    ("Greenfield Packaging", "ben", "EQUIPMENT", "UV curing system for print line 2", "90", "C", 950000, "CNY", 15,
     {}, [(3, "VISIT", "Final price agreed. Aisha needs board sign-off next week.", "Price and 30% deposit agreed",
           "Send final quote v3 for board", 4)]),
    ("Orion Cable & Wire", "ben", "MATERIALS", "Cable marking labels", "START", "C", 90000, "USD", 5,
     {"competitor": "TagMaster"}, [(5, "CALL", "First call. They buy 2 million labels a year from a local supplier.", None,
           "Book a visit", 7)]),
    ("Lotus Cosmetics", "ben", "MATERIALS", "Metallic labels for new serum line", "30", "C", 1500000, "THB", 52,
     {}, [(50, "EMAIL", "Sent catalogue and price range.", None, "Call Ploy for feedback", -40)]),
    ("Pacific Solar Panels", "ben", "MATERIALS", "25-year outdoor panel labels", "START", "C", 160000, "USD", 3,
     {}, []),
    # --- Carlos: balanced, but stuck deals
    ("Summit Steel Works", "carlos", "MATERIALS", "Coil tags 2026", "100", "A", 300000, "USD", 150,
     {}, [(140, "MEETING", "Renewed for the year.", None, None, None)]),
    ("Summit Steel Works", "carlos", "MATERIALS", "Tags for new galvanizing line", "60", "B", 140000, "USD", 75,
     {}, [(70, "VISIT", "Tested at 650 C. Rafael is happy but the budget owner is not known.", "Tag survives 650 C",
           "Find out who approves the budget", -60)]),
    ("Vertex Printing", "carlos", "EQUIPMENT", "UV lamp consumables 2026", "100", "A", 85000, "USD", 90,
     {}, [(85, "CALL", "Blanket order for lamps confirmed.", None, None, None)]),
    ("Vertex Printing", "carlos", "EQUIPMENT", "Second UV curing line", "30", "B", 230000, "USD", 20,
     {}, [(18, "VISIT", "Lucia plans a second line next year. Needs ROI calculation.", None,
           "Send ROI model", -3)]),
    ("Redwood Logistics", "carlos", "MATERIALS", "Warehouse asset tags", "90", "C", 120000, "USD", 95,
     {}, [(60, "CALL", "Sarah says the decision moved to next quarter again.", None, "Call again", -30)]),
]

LOST = [  # account, owner, bu, name, stage reached, stream, value, currency, reason, note
    ("Crystal Glassworks", "carlos", "MATERIALS", "Kiln labels 2026 renewal", "60", "A", 70000, "USD",
     "COMPETITOR", "Local competitor offered 25% lower price."),
    ("Orion Cable & Wire", "ben", "MATERIALS", "Heat-shrink sleeve labels", "30", "C", 40000, "USD",
     "PRICE", "Target price below our cost."),
]

# ERP orders this year: (order_no, account, project name or None, days ago, amount, currency, paid, due offset)
ORDERS = [
    ("SO-1001", "Northwind Electronics", "2026 PCB label annual contract", 100, 120000, "USD", 120000, -70),
    ("SO-1002", "Northwind Electronics", "2026 PCB label annual contract", 40, 125000, "USD", 0, -10),
    ("SO-1003", "BluePeak Automotive", None, 150, 90000, "EUR", 90000, -120),
    ("SO-1004", "Sunrise Medical Devices", "Sterilisation labels - Plant 1", 60, 900000, "THB", 900000, -30),
    ("SO-1005", "Sunrise Medical Devices", "Sterilisation labels - Plant 1", 20, 950000, "THB", 0, 10),
    ("SO-2001", "Summit Steel Works", "Coil tags 2026", 130, 80000, "USD", 80000, -100),
    ("SO-2002", "Summit Steel Works", "Coil tags 2026", 45, 85000, "USD", 40000, -15),
    ("SO-2003", "Vertex Printing", "UV lamp consumables 2026", 80, 30000, "USD", 30000, -50),
]

# yearly targets per rep and stream (base currency, USD)
TARGETS = {
    "anna": {"A": 900000, "B": 300000, "C": 150000},
    "ben": {"A": 50000, "B": 100000, "C": 600000},
    "carlos": {"A": 450000, "B": 250000, "C": 200000},
}

FILL = {  # values used to satisfy gates up to a project's stage
    "need": "Labels / equipment as described in the project name",
    "source": "EXISTING_CUSTOMER",
    "application": "As described in the project name",
    "sample_sent": "Yes",
    "annual_volume": "See quote",
    "decision_process": "Engineering recommends, purchasing approves",
    "test_result": "PASS",
    "payment_terms": "30% deposit, balance net 30",
    "quote_ref": "Q-{pid}",
}


def reset() -> None:
    SQLModel.metadata.drop_all(engine)


def seed() -> None:
    cfg = get_settings()
    codes = cfg.stage_codes
    init_db()
    with Session(engine) as s:
        if s.exec(select(User)).first():
            print("Database is not empty. Use --reset to wipe it first.")
            return
        users = {}
        for email, name, role, team in USERS:
            u = User(email=email, name=name, role=role, team=team, password_hash=hash_password(PASSWORD))
            s.add(u)
            users[email.split("@")[0]] = u
        s.flush()
        uid = {k: u.id for k, u in users.items()}

        accounts, contacts = {}, {}
        for name, owner, country, industry, code, notes, cts in ACCOUNTS:
            a = Account(name=name, name_norm=norm_name(name), country=country, industry=industry, code=code,
                        notes=notes, owner_id=uid.get(owner), team=users[owner].team if owner else None,
                        created_at=ago(400 if code else 60))
            s.add(a)
            s.flush()
            accounts[name] = a
            for cn, title, role in cts:
                c = Contact(account_id=a.id, name=cn, title=title, role_type=role)
                s.add(c)
                s.flush()
                contacts.setdefault(name, c)
        crystal = accounts["Crystal Glassworks"]
        crystal.churned_at, crystal.churn_reason = ago(200), "COMPETITOR"
        crystal.churn_note = "Lost the renewal on price; keep in touch for quality issues."

        projects = {}

        def make(acc_name, owner, bu, name, stage, stream, value, cur, days, overrides=None):
            acc = accounts[acc_name]
            created = ago(days + 30 * codes.index(stage) + 20)
            p = Project(account_id=acc.id, owner_id=uid[owner], business_unit=bu, stream=stream, stage=codes[0],
                        name=name, value_amount=value, currency=cur, created_by=uid[owner],
                        created_at=created, stage_entered_at=created,
                        expected_close=date(YEAR, 12, 15) if stage != codes[-1] else None)
            s.add(p)
            s.flush()
            extra = {}
            reached = codes[: codes.index(stage) + 1]
            for st_code in reached[1:]:
                for r in cfg.stage(st_code).gate:
                    if not r.field:
                        continue
                    if r.field == "contact_id":
                        p.contact_id = contacts[acc_name].id if acc_name in contacts else None
                    elif r.field == "value_amount":
                        continue
                    else:
                        v = FILL.get(r.field, "Yes")
                        v = v.format(pid=p.id) if isinstance(v, str) else v
                        if r.field in Project.model_fields:
                            setattr(p, r.field, v)
                        else:
                            extra[r.field] = v
            p.need = p.need or (FILL["need"] if len(reached) > 1 else None)
            for k, v in (overrides or {}).items():
                if k in Project.model_fields:
                    setattr(p, k, v)
                else:
                    extra[k] = v
            p.extra = json.dumps(extra, ensure_ascii=False)
            # stage history: evenly spaced, last move 'days' ago
            s.add(StageLog(project_id=p.id, from_stage="NEW", to_stage=codes[0], actor_id=uid[owner],
                           note=f"created, stream {stream}", at=created))
            for i in range(1, len(reached)):
                at = ago(days + 30 * (len(reached) - 1 - i))
                s.add(StageLog(project_id=p.id, from_stage=reached[i - 1], to_stage=reached[i],
                               actor_id=uid[owner], at=at))
            p.stage = stage
            p.stage_entered_at = ago(days)
            p.status = "WON" if stage == codes[-1] else "OPEN"
            s.add(p)
            projects[name] = p
            return p

        for (acc_name, owner, bu, name, stage, stream, value, cur, days, overrides, acts) in PROJECTS:
            p = make(acc_name, owner, bu, name, stage, stream, value, cur, days, overrides)
            for d, typ, summary, consensus, nxt, nxt_off in acts:
                s.add(Activity(account_id=p.account_id, project_id=p.id, type=typ, summary=summary,
                               consensus=consensus, next_step=nxt,
                               next_date=(TODAY + timedelta(days=nxt_off)) if nxt_off is not None else None,
                               author_id=uid[owner], occurred_at=ago(d)))

        for acc_name, owner, bu, name, stage, stream, value, cur, reason, note in LOST:
            p = make(acc_name, owner, bu, name, stage, stream, value, cur, 40)
            p.status, p.lost_reason, p.lost_note = "LOST", reason, note
            s.add(StageLog(project_id=p.id, from_stage=stage, to_stage="LOST", actor_id=uid[owner],
                           note=f"{reason}: {note}", at=ago(35)))
            s.add(p)

        for order_no, acc_name, proj, d, amount, cur, paid, due_off in ORDERS:
            od = dago(d)
            s.add(ErpOrder(order_no=order_no, account_id=accounts[acc_name].id,
                           project_id=projects[proj].id if proj else None, order_date=od if od.year == YEAR else date(YEAR, 1, 5),
                           amount=amount, currency=cur, paid_amount=paid, due_date=TODAY + timedelta(days=due_off)))

        for rep, by_stream in TARGETS.items():
            for stream, amount in by_stream.items():
                s.add(Target(year=YEAR, user_id=uid[rep], stream=stream, amount=amount))
        s.commit()
    print(f"Demo data created: {len(USERS)} users, {len(ACCOUNTS)} customers, "
          f"{len(PROJECTS) + len(LOST)} projects, {len(ORDERS)} ERP orders.")
    print(f"Log in with any demo email (e.g. anna@demo.com) and password: {PASSWORD}")


if __name__ == "__main__":
    if "--reset" in sys.argv:
        reset()
    seed()
