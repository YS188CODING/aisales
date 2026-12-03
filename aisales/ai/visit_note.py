"""Visit note helper: the rep types or dictates freely, AI drafts the visit record form.

Rules every AI feature in AISales follows:
1. Output is a DRAFT shown in the form; nothing is saved until the rep taps Save.
2. Every suggested lead field carries the exact sentence it came from.
3. AI never moves a stage, never contacts a customer, never writes to the ERP.
Without an AI key, simple rules fill what they can.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from aisales.ai.gateway import llm
from aisales.domain.keywords import extract_facts

RECORD_KEYS = ("company_update", "people_update", "price_update", "cust_commit", "our_commit",
               "next_who", "next_date", "next_what", "support_type", "support_what")
LEAD_KEYS = ("annual_volume", "decision_process", "payment_terms", "lead_time", "prepayment")

SYSTEM = """You help a B2B sales rep write a visit record. The rep's note may mix Chinese
and English. Fill the form below in {lang}. Never invent facts: anything not said stays null.
Return one JSON object only:
{
 "company_update": "A. company / industry changes (lines, expansion, orders), or null",
 "people_update": "B. changes in decision maker / supporter / opponent, purchasing, engineering, or null",
 "price_update": "C. price or payment changes, or null",
 "cust_commit": "what the customer promised, or null",
 "our_commit": "what we promised, or null",
 "next_who": "who on our side does the next step, or null",
 "next_date": "YYYY-MM-DD if stated or implied (tomorrow, next week...), else null",
 "next_what": "the next step, concrete deliverable, or null",
 "support_type": "PRODUCT | QUOTE | SOLUTION | PRODUCTION | AFTER_SALES if another department must help, else null",
 "support_what": "what help is needed, or null",
 "lead_fields": {"annual_volume": null, "decision_process": null, "payment_terms": null,
                 "lead_time": null, "prepayment": null},
 "evidence": {"<lead field>": "shortest exact quote from the note"}
}
Today is {today}."""


def draft(text: str, lang: str = "zh", today: date | None = None) -> dict:
    today = today or date.today()
    text = (text or "").strip()
    if not text:
        raise ValueError("先写一句，几个字也行")
    out = llm.json_chat(SYSTEM.replace("{lang}", "English" if lang == "en" else "Chinese")
                        .replace("{today}", today.isoformat()), text)
    if out:
        rec = {k: out.get(k) for k in RECORD_KEYS}
        fields = {k: (out.get("lead_fields") or {}).get(k) for k in LEAD_KEYS}
        ev = out.get("evidence") or {}
        return {"record": rec, "lead_fields": {k: v for k, v in fields.items() if v},
                "evidence": {k: ev.get(k) for k in fields if fields[k]}, "mode": "ai", "model": llm.model}
    return _rules(text, today)


# --- rule fallback ------------------------------------------------------------

def _sentences(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"(?<=[.!?。！？；;\n])\s*", text) if p.strip()]


def _pick(sents: list[str], words: tuple[str, ...]) -> str | None:
    hits = [s for s in sents if any(w in s.lower() for w in words)]
    return "；".join(hits) if hits else None


def _date(text: str, today: date) -> str | None:
    m = re.search(r"(20\d\d)[-/.](\d{1,2})[-/.](\d{1,2})", text)
    if m:
        try:
            return date(int(m[1]), int(m[2]), int(m[3])).isoformat()
        except ValueError:
            return None
    m = re.search(r"(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]", text)
    if m:
        try:
            d = date(today.year, int(m[1]), int(m[2]))
            return (d if d >= today else d.replace(year=today.year + 1)).isoformat()
        except ValueError:
            return None
    low = text.lower()
    if "明天" in text or "tomorrow" in low:
        return (today + timedelta(days=1)).isoformat()
    m = re.search(r"(下周|next week)", low)
    if m:
        return (today + timedelta(days=7 - today.weekday())).isoformat()
    for i, w in enumerate("一二三四五六日"):
        if f"周{w}" in text:
            return (today + timedelta(days=(i - today.weekday()) % 7 or 7)).isoformat()
    m = re.search(r"(\d+)\s*天[后内]|in (\d+) days", low)
    if m:
        return (today + timedelta(days=int(m[1] or m[2]))).isoformat()
    return None


SUPPORT_WORDS = {"QUOTE": ("报价", "quote"), "SOLUTION": ("方案", "solution"),
                 "PRODUCTION": ("排产", "生产", "production"), "AFTER_SALES": ("售后", "投诉", "after-sales"),
                 "PRODUCT": ("样品", "产品", "技术", "sample")}


def _rules(text: str, today: date) -> dict:
    sents = _sentences(text)
    cust = _pick(sents, ("客户答应", "客户同意", "客户确认", "他们会", "对方", "customer will", "agreed"))
    ours = _pick(sents, ("我们", "我方", "我会", "we will", "i will"))
    nxt = _pick(sents, ("下一步", "下周", "明天", "跟进", "安排", "next", "follow up"))
    support = None
    need_help = _pick(sents, ("需要", "支持", "配合", "need", "help"))
    if need_help:
        support = next((k for k, ws in SUPPORT_WORDS.items() if any(w in need_help.lower() for w in ws)), None)
    facts = extract_facts(text)
    fields, evidence = {}, {}
    mapping = {"年用量": "annual_volume", "账期": "payment_terms", "交期": "lead_time"}
    for cn, key in mapping.items():
        if cn in facts:
            fields[key] = facts[cn]
            evidence[key] = next((s for s in sents if facts[cn] in s), facts[cn])
    dec = _pick(sents, ("拍板", "决策", "审批", "签字", "decide", "approve"))
    if dec:
        fields["decision_process"] = dec
        evidence["decision_process"] = dec
    rec = {
        "company_update": _pick(sents, ("产线", "扩产", "投产", "工厂", "订单", "行业", "new line", "plant")),
        "people_update": _pick(sents, ("经理", "采购", "工程", "老板", "换人", "支持", "反对", "manager", "buyer")),
        "price_update": _pick(sents, ("单价", "价格", "降价", "账期", "预付", "price", "payment")),
        "cust_commit": cust, "our_commit": ours if ours != cust else None,
        "next_who": None, "next_date": _date(nxt or text, today), "next_what": nxt,
        "support_type": support, "support_what": need_help if support else None,
    }
    return {"record": rec, "lead_fields": fields, "evidence": evidence, "mode": "rules", "model": "rules"}
