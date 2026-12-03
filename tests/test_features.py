"""Dashboard, daily list, AI drafts and ERP exchange."""
from datetime import date, timedelta

import pytest
from pydantic import ValidationError

from aisales.ai.visit_note import draft_visit_note
from aisales.config import Settings, get_settings
from conftest import find_project


def test_example_config_is_valid():
    cfg = get_settings()
    assert cfg.stage_codes == ["START", "30", "60", "90", "100"]


def test_config_rejects_unknown_gate_field():
    data = get_settings().model_dump()
    data["stages"][1]["gate"] = [{"field": "nonexistent"}]
    with pytest.raises(ValidationError):
        Settings.model_validate(data)


def test_today_list_tells_each_reps_story(anna, ben, carlos, daniel):
    kinds = lambda c: {i["kind"] for i in c.get("/api/today").json()}  # noqa: E731
    assert {"payment", "next_step", "low_c"} <= kinds(anna)     # overdue payment, few new customers
    assert {"overdue", "silent"} <= kinds(ben)                  # stalled cosmetics lead
    assert "low_c" not in kinds(ben)                            # the hunter has enough C projects
    assert {"overdue", "payment"} <= kinds(carlos)
    team = daniel.get("/api/today?scope=team").json()
    assert {i["owner"] for i in team} == {"Anna Chen", "Ben Park"}


def test_dashboard_three_streams(grace, daniel, anna):
    d = grace.get("/api/dashboard").json()
    assert {r["name"] for r in d["reps"]} == {"Anna Chen", "Ben Park", "Carlos Silva"}
    anna_row = next(r for r in d["reps"] if r["name"] == "Anna Chen")
    ben_row = next(r for r in d["reps"] if r["name"] == "Ben Park")
    assert anna_row["streams"]["A"]["revenue"] > 0 and ben_row["streams"]["A"]["revenue"] == 0
    assert ben_row["streams"]["C"]["le"] > anna_row["streams"]["C"]["le"]
    assert d["lost_by_reason"] == {"COMPETITOR": 1, "PRICE": 1}
    # a manager sees only their team; a rep only themselves
    assert {r["name"] for r in daniel.get("/api/dashboard").json()["reps"]} == {"Anna Chen", "Ben Park"}
    assert [r["name"] for r in anna.get("/api/dashboard").json()["reps"]] == ["Anna Chen"]


def test_ai_rule_fallback_extracts_fields_with_evidence():
    today = date(2026, 12, 3)  # a Thursday
    out = draft_visit_note(
        "Visited Mr. Li today. They need labels for 300 C reflow. The sample test passed. "
        "Brady quoted a cheaper price. Next week we will send the final quote.",
        today=today, known_competitors=["Brady"])
    assert out["mode"] == "rules"
    assert out["fields"]["test_result"] == "PASS"
    assert out["fields"]["competitor"] == "Brady"
    assert "passed" in out["evidence"]["test_result"]
    assert out["next_date"] == (today + timedelta(days=4)).isoformat()   # next Monday
    assert any("Price" in r for r in out["risks"])


def test_ai_draft_is_only_saved_when_rep_saves(anna):
    p = find_project(anna, "Freezer labels for seafood packs")
    r = anna.post("/api/ai/visit-note", json={"text": "Customer agreed to test. Next we will send samples tomorrow."}).json()
    assert anna.get("/api/ai/stats").json()["accepted"] == 0
    anna.post("/api/activities", json={"account_id": p["account_id"], "project_id": p["id"], "type": "VISIT",
                                       "summary": r["summary"], "ai_draft_id": r["draft_id"]})
    assert anna.get("/api/ai/stats").json()["accepted"] == 1


def test_erp_import_preview_commit_and_rollback(grace):
    csv = "code,name,country,industry\nC-9001,New ERP Customer,Japan,Electronics\n"
    r = grace.post("/api/erp/import/customers?commit=false", files={"file": ("c.csv", csv)}).json()
    assert r["created"] == 1 and not r["committed"]
    assert not grace.get("/api/accounts", params={"q": "New ERP"}).json()["rows"]
    r = grace.post("/api/erp/import/customers?commit=true", files={"file": ("c.csv", csv)}).json()
    assert r["committed"]
    r = grace.post("/api/erp/import/customers?commit=true", files={"file": ("c.csv", csv)}).json()
    assert (r["created"], r["updated"]) == (0, 1)                        # re-import is safe

    bad = "order_no,customer_code,order_date,amount,currency\nSO-X1,C-9001,2026-01-10,100,USD\nSO-X2,NOPE,2026-01-10,100,USD\n"
    r = grace.post("/api/erp/import/orders?commit=true", files={"file": ("o.csv", bad)}).json()
    assert r["error_count"] == 1 and not r["committed"]
    assert "SO-X1" not in grace.get("/api/erp/export/won_projects.csv").text


def test_erp_export_new_customers(grace):
    rows = grace.get("/api/erp/export/new_customers.csv").text.splitlines()
    names = {line.split(",")[1] for line in rows[1:]}
    # active customers without an ERP code yet (reached stage 90)
    assert names == {"Greenfield Packaging", "Redwood Logistics"}
