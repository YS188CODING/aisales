"""What each screen shows, permissions, visits, ERP. Numbers come from the demo data."""
from conftest import customer_id, lead_id


def test_leads_funnel_is_cumulative_and_potential_sales_skips_start(zhou):
    d = zhou.get("/api/leads").json()
    counts = [f["count"] for f in d["funnel"]]
    assert counts == sorted(counts, reverse=True)                 # bars always narrow
    assert d["funnel"][0]["count"] == d["kpi"]["leads"]
    assert d["kpi"]["potential_sales"] == 420_000 + 180_000 + 90_000   # 60 + 30 + 30; START not counted
    assert d["rates"]["lost"] is not None and d["counts"]["LOST"] == 1


def test_missing_amount_shows_dash_not_zero(zhou):
    cards = zhou.get("/api/leads?stage=START").json()["cards"]
    assert any(c["amount"] is None for c in cards)


def test_stuck_leads_are_flagged_after_45_days(zhou):
    cards = zhou.get("/api/leads?stage=30").json()["cards"]
    stuck = next(c for c in cards if c["name"] == "科达线缆标识")
    assert stuck["stuck"] and cards[0]["name"] == "科达线缆标识"   # longest waiting first


def test_amounts_convert_to_cny(nguyen):
    c = next(c for c in nguyen.get("/api/leads?stage=100").json()["cards"])
    assert c["currency"] == "USD" and c["amount"] == 95_000 * 7.2


def test_board_shows_three_businesses_and_todays_followups(lin):
    d = lin.get("/api/board").json()
    assert d["business"]["CURRENT"]["count"] == 2 and d["business"]["NEW_CUSTOMER"]["count"] == 1
    kinds = {x["kind"] for x in d["todo"]}
    assert "collect" in kinds                                      # 苏州瑞和 overdue payment
    assert any(p["customer"] == "宁波海达电子" for p in d["plans"])


def test_sales_see_only_their_own_records(lin, zhou):
    assert lin.get(f"/api/leads/{lead_id('光谷线路板标签')}").status_code == 404
    assert lin.get(f"/api/customers/{customer_id('深圳光谷电子')}").status_code == 404
    assert lin.get("/api/leads?scope=team").json()["kpi"]["leads"] == 4    # a rep's team scope is still just them
    assert lin.get(f"/api/leads?owner_id=2").status_code == 403


def test_manager_sees_the_team_not_other_teams(chen):
    assert chen.get(f"/api/leads/{lead_id('光谷线路板标签')}").status_code == 200
    assert chen.get(f"/api/leads/{lead_id('Hanoi Light UV 系统')}").status_code == 404
    assert chen.get("/api/leads?scope=team").json()["kpi"]["leads"] == 4 + 5


def test_ranking_hides_other_peoples_amounts_from_sales(lin, admin):
    rows = lin.get("/api/rank?period=year").json()["rows"]
    assert all((r["weighted"] is None) != r["me"] for r in rows)
    assert all(r["weighted"] is not None for r in admin.get("/api/rank?period=year").json()["rows"])


def test_visit_week_shows_plan_record_and_previous_next_step(lin):
    d = lin.get("/api/visits").json()
    assert d["stats"]["plans"] == 4 and d["stats"]["records"] == 2
    second = next(v for v in d["visits"] if v["purpose"] == "新产线防伪标签谈价")
    assert second["previous"]["what"] == "出年度框架报价"


def test_record_needs_consensus_or_next_step_and_closes_the_old_next_step(zhou):
    w = zhou.get("/api/visits").json()["visits"]
    v = next(v for v in w if v["customer"] == "深圳光谷电子")
    assert zhou.post(f"/api/visits/{v['id']}/record", json={"company_update": "扩产"}).status_code == 400
    r = zhou.post(f"/api/visits/{v['id']}/record", json={
        "cust_commit": "接受 0.19 元", "next_what": "出正式报价", "next_date": "2026-12-10",
        "lead_fields": {"payment_terms": "月结 30 天"}})
    assert r.status_code == 200, r.text
    assert zhou.get(f"/api/leads/{lead_id('光谷线路板标签')}").json()["lead"]["fields"]["payment_terms"] == "月结 30 天"


def test_checkin_far_away_is_kept_as_a_warning_not_blocked(lin):
    v = next(v for v in lin.get("/api/visits").json()["visits"] if v["customer"] == "宁波海达电子")
    # 宁波海达 has no coordinates: check-in works without distance
    assert lin.post(f"/api/visits/{v['id']}/checkin", json={"lat": 30.0, "lng": 121.0}).json()["distance_m"] is None
    jk = next(v for v in lin.get("/api/visits").json()["visits"] if v["purpose"] == "确认年用量与预付比例")
    r = lin.post(f"/api/visits/{jk['id']}/checkin", json={"lat": 31.30, "lng": 121.47}).json()
    assert r["distance_m"] > 500 and r["warning"]


def test_ai_visit_note_falls_back_to_rules_and_stays_a_draft(lin):
    r = lin.post("/api/ai/visit-note", json={"text": "见了王经理，客户同意年用量 30 万张。下周三我们出报价。需要商务支持报价。"}).json()
    assert r["mode"] == "rules" and r["draft_id"]
    assert r["record"]["next_what"] and r["record"]["support_type"] == "QUOTE"
    assert "annual_volume" in r["lead_fields"]


def test_erp_import_preview_changes_nothing_and_errors_block_commit(admin):
    csv_ok = "erp_code,name,country,industry\nK-001,新客户甲,CN,电子\n"
    r = admin.post("/api/erp/import/customers?commit=false", files={"file": ("c.csv", csv_ok)}).json()
    assert r["created"] == 1 and not r["committed"]
    csv_bad = "order_no,customer_name,order_date,amount,currency\nX1,不存在的客户,2026-12-01,100,CNY\n"
    r = admin.post("/api/erp/import/orders?commit=true", files={"file": ("o.csv", csv_bad)}).json()
    assert r["error_count"] == 1 and not r["committed"]
    r = admin.post("/api/erp/import/customers?commit=true", files={"file": ("c.csv", csv_ok)}).json()
    assert r["committed"]


def test_erp_export_lists_leads_ready_for_orders(admin, lin):
    text = admin.get("/api/erp/export/orders_to_create.csv").text
    assert "瑞和耐高温标签首单" in text and "光谷线路板标签" not in text
    assert lin.get("/api/erp/export/orders_to_create.csv").status_code == 403


def test_pages_require_login_and_load():
    from fastapi.testclient import TestClient
    from aisales.main import app
    c = TestClient(app)
    assert c.get("/board.html", follow_redirects=False).status_code in (302, 307)
    assert c.get("/static/manifest.json").status_code == 200
