"""The frontline process: gates, exits, customer status, codes. Each test names the rule it guards."""
from conftest import customer_id, lead_id


# --- lead gates (DECISIONS 11-25) ---------------------------------------------

def test_gate_lists_exactly_what_is_missing_for_the_next_stage(zhou):
    d = zhou.get(f"/api/leads/{lead_id('光谷线路板标签')}").json()
    assert d["gate"]["target"] == "90"
    assert [m["key"] for m in d["gate"]["missing"]] == ["logistics", "invoice_type", "prepayment", "lead_time", "test_report"]


def test_submit_saves_first_then_refuses_with_the_missing_list(zhou):
    lid = lead_id("光谷线路板标签")
    r = zhou.post(f"/api/leads/{lid}/submit", json={"fields": {"logistics": "客户自提", "lead_time": "10 天"}})
    assert r.status_code == 400
    assert [m["key"] for m in r.json()["detail"]["missing"]] == ["invoice_type", "prepayment", "test_report"]
    d = zhou.get(f"/api/leads/{lid}").json()                      # what was typed is not lost
    assert d["lead"]["fields"]["logistics"] == "客户自提" and d["lead"]["stage"] == "60"


def test_submit_with_all_gate_fields_moves_one_stage_and_logs_the_real_user(zhou):
    lid = lead_id("光谷线路板标签")
    r = zhou.post(f"/api/leads/{lid}/submit", json={"note": "首单确认", "fields": {
        "logistics": "送货上门", "invoice_type": "增值税专票 VAT special", "prepayment": "30%",
        "lead_time": "10 天", "test_report": "TR-01"}})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["lead"]["stage"] == "90"
    assert d["timeline"][0]["who"] == "周磊" and d["timeline"][0]["to"] == "90"


def test_stage_30_needs_a_contact(lin):
    lid = lead_id("海达 FPC 保护膜")
    r = lin.post(f"/api/leads/{lid}/submit", json={})
    assert [m["key"] for m in r.json()["detail"]["missing"]] == ["contact_name"]
    assert lin.post(f"/api/leads/{lid}/submit", json={"contact_name": "陈采购"}).json()["lead"]["stage"] == "30"


def test_repurchase_no_counts_as_answered(admin):
    """AICRM bug: answering 'No' to repurchase was treated as missing."""
    lid = lead_id("瑞和耐高温标签首单")
    r = admin.post(f"/api/leads/{lid}/submit", json={"fields": {"is_repurchase": "no", "consumables_order": "无"}})
    assert r.status_code == 200, r.text
    assert r.json()["lead"]["stage"] == "100"


def test_choice_fields_only_accept_configured_options(zhou):
    r = zhou.patch(f"/api/leads/{lead_id('光谷线路板标签')}", json={"fields": {"invoice_type": "随便"}})
    assert r.status_code == 400


def test_lost_needs_a_reason_and_other_needs_a_note(zhou):
    lid = lead_id("永联 UV 固化灯替换")
    assert zhou.post(f"/api/leads/{lid}/lost", json={"reason": "随便"}).status_code == 400
    assert zhou.post(f"/api/leads/{lid}/lost", json={"reason": "其他 OTHER"}).status_code == 400
    d = zhou.post(f"/api/leads/{lid}/lost", json={"reason": "价格 PRICE", "note": "贵 10%"}).json()
    assert d["lead"]["stage"] == "LOST"
    assert zhou.post(f"/api/leads/{lid}/submit", json={}).status_code == 400   # lost leads do not move


def test_next_step_is_computed_never_typed(zhou, lin):
    # no visit next step -> the stage default (PROCESS R2)
    assert zhou.get(f"/api/leads/{lead_id('光谷线路板标签')}").json()["lead"]["next_step"] == "谈价格与交期"
    # an open next step from a visit record wins
    assert lin.get(f"/api/leads/{lead_id('晶科新产线防伪标签')}").json()["lead"]["next_step"].startswith("商务按 2 万㎡")


# --- new lead (PROCESS R6) ----------------------------------------------------

def test_new_lead_needs_only_customer_and_details_and_gets_a_server_code(lin):
    cid = customer_id("杭州景明包装")
    assert lin.post("/api/leads", json={"customer_id": cid, "detail": " "}).status_code == 400
    r = lin.post("/api/leads", json={"customer_id": cid, "detail": "医药瓶标，年用量 200 万片，本周寄样"})
    assert r.status_code == 200, r.text
    assert r.json()["code"].startswith("OPP-L-") and "年用量" in r.json()["keywords"]
    d = lin.get(f"/api/leads/{r.json()['id']}").json()
    assert d["lead"]["name"] == "医药瓶标" and d["lead"]["stage"] == "START" and d["lead"]["kind"] == "NEW_CUSTOMER"


def test_lead_at_a_trading_customer_is_a_new_project(lin):
    r = lin.post("/api/leads", json={"customer_id": customer_id("苏州瑞和标签"), "detail": "第二条线也要耐高温标签"})
    assert lin.get(f"/api/leads/{r.json()['id']}").json()["lead"]["kind"] == "NEW_PROJECT"


# --- customer status and exits --------------------------------------------------

def test_customer_status_follows_the_leads(lin):
    cid = customer_id("杭州景明包装")
    bucket = lambda: lin.get(f"/api/customers/{cid}").json()["bucket"]  # noqa: E731
    assert bucket() == "POTENTIAL"
    lid = lin.post("/api/leads", json={"customer_id": cid, "detail": "医药瓶标", "contact_name": "吴经理"}).json()["id"]
    assert bucket() == "APPROACH"
    lin.post(f"/api/leads/{lid}/submit", json={})                         # -> 30
    lin.post(f"/api/leads/{lid}/submit", json={"fields": {                # -> 60
        "annual_volume": "200 万片", "decision_process": "厂长拍板", "payment_terms": "月结 30", "installed_qty": 2,
        "drawing": "yes", "test_conclusion": "通过 PASS"}})
    r = lin.post(f"/api/leads/{lid}/submit", json={"fields": {            # -> 90
        "logistics": "快递", "invoice_type": "普票 VAT normal", "prepayment": "无", "lead_time": "7 天", "test_report": "TR"}})
    assert r.json()["lead"]["stage"] == "90"
    assert bucket() == "ACTIVE"


def test_claim_from_pool_then_invalid_needs_reason(zhou):
    cid = customer_id("佛山美标印务")
    assert zhou.post(f"/api/customers/{cid}/claim").status_code == 200
    assert zhou.get(f"/api/customers/{cid}").json()["bucket"] == "POTENTIAL"
    assert zhou.post(f"/api/customers/{cid}/invalid", json={"reason": "x"}).status_code == 400
    assert zhou.post(f"/api/customers/{cid}/invalid", json={"reason": "无需求 NO_NEED"}).status_code == 200
    assert zhou.get(f"/api/customers/{cid}").json()["bucket"] == "INVALID"


def test_only_trading_customers_can_churn(lin):
    assert lin.post(f"/api/customers/{customer_id('杭州景明包装')}/churn", json={"reason": "价格 PRICE"}).status_code == 400
    cid = customer_id("苏州瑞和标签")
    assert lin.post(f"/api/customers/{cid}/churn", json={"reason": "价格 PRICE"}).status_code == 200
    assert lin.get(f"/api/customers/{cid}").json()["bucket"] == "CHURNED"


def test_customers_with_leads_cannot_be_marked_invalid(lin):
    r = lin.post(f"/api/customers/{customer_id('宁波海达电子')}/invalid", json={"reason": "无需求 NO_NEED"})
    assert r.status_code == 400


def test_duplicate_customer_names_are_caught(lin):
    r = lin.post("/api/customers", json={"name": "上海晶科标签"})
    assert r.status_code == 409 and r.json()["detail"]["id"] == customer_id("上海晶科标签有限公司")
