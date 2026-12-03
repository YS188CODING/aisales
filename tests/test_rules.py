"""The business rules: stage gates, streams, customer status, permissions."""
from datetime import date

from conftest import find_account, find_project


def new_customer_with_contact(client, name="Test Customer Ltd"):
    aid = client.post("/api/accounts", json={"name": name}).json()["id"]
    cid = client.post(f"/api/accounts/{aid}/contacts", json={"name": "Ms. Test"}).json()["id"]
    return aid, cid


# --- stage gates ---------------------------------------------------------------

def test_new_project_always_starts_at_first_stage(anna):
    aid, _ = new_customer_with_contact(anna)
    r = anna.post("/api/projects", json={"account_id": aid, "name": "P", "business_unit": "MATERIALS",
                                         "stage": "100"})
    assert r.status_code == 200
    assert r.json()["stage"] == "START" and r.json()["status"] == "OPEN"


def test_stage_cannot_be_patched(anna):
    p = find_project(anna, "Freezer labels for seafood packs")
    for key in ("stage", "status", "stream"):
        r = anna.patch(f"/api/projects/{p['id']}", json={key: "100"})
        assert r.status_code == 400


def test_full_walk_through_all_gates(anna, grace):
    aid, cid = new_customer_with_contact(anna)
    pid = anna.post("/api/projects", json={"account_id": aid, "name": "Walk", "business_unit": "MATERIALS"}).json()["id"]

    r = anna.post(f"/api/projects/{pid}/advance", json={})
    assert r.status_code == 409
    missing = {m["key"] for m in r.json()["detail"]["missing"]}
    assert missing == {"need", "contact_id", "source"}

    anna.patch(f"/api/projects/{pid}", json={"need": "labels", "contact_id": cid, "source": "WEBSITE"})
    assert anna.post(f"/api/projects/{pid}/advance", json={}).json()["stage"] == "30"

    anna.patch(f"/api/projects/{pid}", json={"application": "x", "sample_sent": "yes",
                                             "annual_volume": "1000", "decision_process": "x"})
    assert anna.post(f"/api/projects/{pid}/advance", json={}).json()["stage"] == "60"

    # 90 needs test PASS: FAIL is not enough
    anna.patch(f"/api/projects/{pid}", json={"test_result": "FAIL", "payment_terms": "net 30",
                                             "quote_ref": "Q-1", "value_amount": 5000})
    r = anna.post(f"/api/projects/{pid}/advance", json={})
    assert r.status_code == 409
    assert [m["key"] for m in r.json()["detail"]["missing"]] == ["test_result"]
    anna.patch(f"/api/projects/{pid}", json={"test_result": "pass"})
    assert anna.post(f"/api/projects/{pid}/advance", json={}).json()["stage"] == "90"

    # 100 needs a real ERP order linked to the project
    r = anna.post(f"/api/projects/{pid}/advance", json={})
    assert r.status_code == 409 and r.json()["detail"]["missing"][0]["key"] == "erp_orders"
    grace.patch(f"/api/accounts/{aid}", json={})  # no-op, admin can reach it
    csv = f"order_no,customer_name,order_date,amount,currency,project_id\nSO-T1,Test Customer Ltd,{date.today()},5000,USD,{pid}\n"
    r = grace.post("/api/erp/import/orders?commit=true", files={"file": ("o.csv", csv)})
    assert r.json()["committed"], r.json()
    p = anna.post(f"/api/projects/{pid}/advance", json={}).json()
    assert p["stage"] == "100" and p["status"] == "WON"
    assert anna.post(f"/api/projects/{pid}/advance", json={}).status_code == 409

    # every move was logged with the logged-in user
    assert all(entry["actor_name"] == "Anna Chen" for entry in p["log"])
    assert [e["to_stage"] for e in p["log"]] == ["START", "30", "60", "90", "100"]


def test_lost_needs_valid_reason(anna):
    p = find_project(anna, "Freezer labels for seafood packs")
    assert anna.post(f"/api/projects/{p['id']}/lost", json={"reason": "BORED"}).status_code == 400
    assert anna.post(f"/api/projects/{p['id']}/lost", json={"reason": "OTHER"}).status_code == 400
    r = anna.post(f"/api/projects/{p['id']}/lost", json={"reason": "PRICE", "note": "too high"})
    assert r.json()["status"] == "LOST"
    assert anna.post(f"/api/projects/{p['id']}/advance", json={}).status_code == 409


# --- streams and customer status ---------------------------------------------

def test_stream_and_status_follow_projects(anna):
    aid, _ = new_customer_with_contact(anna, "Fresh Lead Co")
    assert anna.get(f"/api/accounts/{aid}").json()["status"] == "POTENTIAL"
    r = anna.post("/api/projects", json={"account_id": aid, "name": "x", "business_unit": "MATERIALS",
                                         "repeat_business": True})
    assert r.status_code == 400                       # repeat business needs an active customer
    p = anna.post("/api/projects", json={"account_id": aid, "name": "x", "business_unit": "MATERIALS"}).json()
    assert p["stream"] == "C"
    assert anna.get(f"/api/accounts/{aid}").json()["status"] == "APPROACH"

    active = find_account(anna, "Northwind Electronics")
    assert active["status"] == "ACTIVE"
    b = anna.post("/api/projects", json={"account_id": active["id"], "name": "b", "business_unit": "MATERIALS"}).json()
    a = anna.post("/api/projects", json={"account_id": active["id"], "name": "a", "business_unit": "MATERIALS",
                                         "repeat_business": True}).json()
    assert (b["stream"], a["stream"]) == ("B", "A")


def test_suspect_pool_and_claim(ben):
    pool = ben.get("/api/accounts", params={"status": "SUSPECT"}).json()["rows"]
    assert {r["name"] for r in pool} == {"Maple Furniture Group", "Delta Pharma Labs"}
    aid = pool[0]["id"]
    assert ben.post(f"/api/accounts/{aid}/claim").json()["status"] == "POTENTIAL"
    assert ben.post(f"/api/accounts/{aid}/claim").status_code == 409


def test_churn_requires_closed_projects(anna):
    acc = find_account(anna, "Harbor Foods")
    assert anna.post(f"/api/accounts/{acc['id']}/churn", json={"reason": "PRICE"}).status_code == 409


# --- permissions --------------------------------------------------------------

def test_reps_cannot_touch_each_others_records(anna, ben, carlos, daniel):
    p = find_project(anna, "Freezer labels for seafood packs")
    acc = find_account(anna, "Harbor Foods")
    assert ben.get(f"/api/accounts/{acc['id']}").status_code == 404
    assert ben.patch(f"/api/projects/{p['id']}", json={"need": "hack"}).status_code in (403, 404)
    assert ben.post(f"/api/projects/{p['id']}/advance", json={}).status_code in (403, 404)
    assert ben.post("/api/projects", json={"account_id": acc["id"], "name": "steal",
                                           "business_unit": "MATERIALS"}).status_code in (403, 404)
    # manager of the same team may; manager rights do not cross teams
    assert daniel.patch(f"/api/projects/{p['id']}", json={"need": "frozen fish"}).status_code == 200
    assert carlos.get(f"/api/accounts/{acc['id']}").status_code == 404


def test_only_admin_imports_and_sets_targets(anna):
    assert anna.post("/api/erp/import/customers", files={"file": ("c.csv", "name\nX\n")}).status_code == 403
    assert anna.put("/api/targets", json={"year": 2026, "user_id": 3, "stream": "A", "amount": 1}).status_code == 403


def test_login_rate_limit():
    from fastapi.testclient import TestClient
    from aisales.main import app
    c = TestClient(app)
    for _ in range(5):
        assert c.post("/auth/login", data={"email": "anna@demo.com", "password": "wrong"}).status_code == 401
    assert c.post("/auth/login", data={"email": "anna@demo.com", "password": "demo1234"}).status_code == 429


def test_pages_need_login():
    from fastapi.testclient import TestClient
    from aisales.main import app
    c = TestClient(app)
    assert c.get("/api/accounts").status_code == 401
    r = c.get("/today.html", follow_redirects=False)
    assert r.status_code in (302, 307) and "/login" in r.headers["location"]
