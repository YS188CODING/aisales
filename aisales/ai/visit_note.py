"""Visit note assistant: free text (typed or dictated) -> a draft activity record.

Rules every AI feature in AISales follows:
1. Output is a DRAFT. A person reviews and saves it.
2. Every extracted field carries the sentence it came from ("evidence").
3. AI never changes a stage, sends anything to a customer or writes to the ERP.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from aisales.ai.gateway import llm

SYSTEM = """You are a B2B sales assistant. The user is a sales rep describing a customer
visit or call, possibly mixing languages. Extract a draft record. Never invent facts:
if something is not said, leave it null. Respond with a JSON object only:
{
 "summary": "2-3 sentence factual summary in {lang_name}",
 "consensus": "what the customer agreed or committed to, or null",
 "next_step": "the next action for our side, or null",
 "next_date": "YYYY-MM-DD if a date or relative day is stated, else null",
 "fields": {"need": null, "competitor": null, "annual_volume": null,
            "decision_process": null, "payment_terms": null, "test_result": null},
 "evidence": {"<field name>": "shortest exact quote from the text supporting it"},
 "risks": ["short risk statements, e.g. competitor offering lower price"]
}
Today is {today}. test_result must be PASS, FAIL or null."""

FIELDS = ("need", "competitor", "annual_volume", "decision_process", "payment_terms", "test_result")
WEEKDAYS = {"monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4,
            "saturday": 5, "sunday": 6}


def draft_visit_note(text: str, lang: str = "en", today: date | None = None,
                     known_competitors: list[str] | None = None) -> dict:
    today = today or date.today()
    text = (text or "").strip()
    if not text:
        raise ValueError("Empty note")
    out = llm.json_chat(SYSTEM.replace("{lang_name}", "Chinese" if lang == "zh" else "English")
                        .replace("{today}", today.isoformat()), text)
    if out:
        out.setdefault("fields", {})
        out["fields"] = {k: out["fields"].get(k) for k in FIELDS}
        out.setdefault("evidence", {})
        out.setdefault("risks", [])
        if out["fields"].get("test_result") not in (None, "PASS", "FAIL"):
            out["fields"]["test_result"] = None
        out["model"] = llm.model
        out["mode"] = "ai"
        return out
    return _rules(text, today, known_competitors or [])


# --- rule fallback (no model configured) -------------------------------------

def _sentences(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"(?<=[.!?。！？；;\n])\s*", text) if p.strip()]


def _find(sents: list[str], words: tuple[str, ...]) -> str | None:
    for s in sents:
        low = s.lower()
        if any(w in low for w in words):
            return s
    return None


def _date(text: str, today: date) -> str | None:
    low = text.lower()
    m = re.search(r"(20\d\d)[-/.](\d{1,2})[-/.](\d{1,2})", text)
    if m:
        try:
            return date(int(m[1]), int(m[2]), int(m[3])).isoformat()
        except ValueError:
            return None
    if "tomorrow" in low or "明天" in text:
        return (today + timedelta(days=1)).isoformat()
    if "next week" in low or "下周" in text:
        return (today + timedelta(days=7 - today.weekday())).isoformat()
    for name, wd in WEEKDAYS.items():
        if name in low:
            return (today + timedelta(days=(wd - today.weekday()) % 7 or 7)).isoformat()
    m = re.search(r"in (\d+) days|(\d+)\s*天后", low)
    if m:
        return (today + timedelta(days=int(m[1] or m[2]))).isoformat()
    return None


def _rules(text: str, today: date, competitors: list[str]) -> dict:
    sents = _sentences(text)
    fields: dict = {k: None for k in FIELDS}
    evidence: dict = {}

    def put(key: str, value, sentence: str | None):
        if value:
            fields[key] = value
            evidence[key] = sentence

    need = _find(sents, ("need", "looking for", "require", "want", "需要", "需求"))
    put("need", need, need)
    for c in competitors:
        s = _find(sents, (c.lower(),))
        if s:
            put("competitor", c, s)
            break
    vol = re.search(r"(\d[\d,.]*\s*(?:k|m)?\s*(?:pcs|units|rolls|kg|tons?|m2|㎡|sqm|件|卷|吨|台))(\s*(?:/|per|a|每)\s*(?:year|month|年|月))?",
                    text, re.I)
    if vol:
        put("annual_volume", vol.group(0).strip(), _find(sents, (vol.group(1).lower(),)))
    dec = _find(sents, ("decide", "decision", "approve", "sign off", "决策", "拍板", "审批"))
    put("decision_process", dec, dec)
    pay = _find(sents, ("payment", "net 30", "net 60", "deposit", "付款", "账期", "预付"))
    put("payment_terms", pay, pay)
    test = _find(sents, ("test", "trial", "测试", "试用"))
    if test:
        low = test.lower()
        if any(w in low for w in ("passed", "pass ", "ok", "通过", "合格")):
            put("test_result", "PASS", test)
        elif any(w in low for w in ("failed", "fail", "不通过", "不合格")):
            put("test_result", "FAIL", test)

    next_step = _find(sents, ("next", "will ", "follow up", "send", "下一步", "下周", "跟进", "安排"))
    consensus = _find(sents, ("agreed", "agree", "confirmed", "accept", "同意", "确认", "认可"))
    risks = []
    if fields["competitor"]:
        risks.append(f"Competitor involved: {fields['competitor']}")
    if _find(sents, ("expensive", "price too high", "cheaper", "太贵", "价格高")):
        risks.append("Price objection")
    return {
        "summary": " ".join(sents[:3])[:400],
        "consensus": consensus, "next_step": next_step,
        "next_date": _date(next_step or text, today),
        "fields": fields, "evidence": evidence, "risks": risks,
        "model": "rules", "mode": "rules",
    }
