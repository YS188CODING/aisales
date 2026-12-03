"""Dashboard numbers: revenue, forecast and the three-stream score.

Definitions (shown on the dashboard so nobody has to guess):
- Revenue: ERP orders dated in the year, converted to the base currency.
  An order linked to a project takes that project's stream; an unlinked
  order is current business (stream A).
- Weighted pipeline: open project value x stage probability.
- Latest estimate (LE): revenue + weighted pipeline expected to close this year.
- Stream score: weight x min(LE / target, 1.5), summed over A, B, C, x 100.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date

from sqlmodel import Session, select

from aisales.config import Settings
from aisales.models import Account, ErpOrder, Project, Target, User

STREAMS = ("A", "B", "C")
CAP = 1.5


def _in_year(p: Project, year: int) -> bool:
    return p.expected_close is None or p.expected_close.year == year


def dashboard(s: Session, cfg: Settings, users: list[User], year: int | None = None) -> dict:
    year = year or date.today().year
    uids = [u.id for u in users]
    projects = s.exec(select(Project).where(Project.owner_id.in_(uids))).all()
    pid_stream = {p.id: p.stream for p in projects}
    pid_owner = {p.id: p.owner_id for p in projects}
    acc_owner = {p.account_id: p.owner_id for p in projects}

    for a in s.exec(select(Account).where(Account.owner_id.in_(uids))).all():
        acc_owner[a.id] = a.owner_id

    orders = s.exec(select(ErpOrder).where(ErpOrder.order_date >= date(year, 1, 1),
                                           ErpOrder.order_date <= date(year, 12, 31))).all()
    revenue = defaultdict(lambda: defaultdict(float))     # uid -> stream -> amount
    for o in orders:
        owner = pid_owner.get(o.project_id) if o.project_id else acc_owner.get(o.account_id)
        if owner not in uids:
            continue
        stream = pid_stream.get(o.project_id, "A") if o.project_id else "A"
        revenue[owner][stream] += cfg.to_base(o.amount, o.currency)

    weighted = defaultdict(lambda: defaultdict(float))
    funnel = {st.code: {"count": 0, "value": 0.0} for st in cfg.stages}
    for p in projects:
        if p.status == "LOST":
            continue
        val = cfg.to_base(p.value_amount, p.currency)
        funnel[p.stage]["count"] += 1
        funnel[p.stage]["value"] += val
        if p.status == "OPEN" and _in_year(p, year):
            weighted[p.owner_id][p.stream] += val * cfg.stage(p.stage).probability

    targets = defaultdict(dict)
    for t in s.exec(select(Target).where(Target.year == year)).all():
        if t.user_id in uids:
            targets[t.user_id][t.stream] = t.amount

    weights = cfg.performance.score_weights
    reps = []
    for u in users:
        if u.role != "SALES":
            continue
        row = {"user_id": u.id, "name": u.name, "team": u.team, "streams": {}, "score": 0.0}
        for st in STREAMS:
            rev = revenue[u.id][st]
            wp = weighted[u.id][st]
            tgt = targets[u.id].get(st)
            le = rev + wp
            ach = (le / tgt) if tgt else None
            row["streams"][st] = {"revenue": round(rev, 2), "weighted": round(wp, 2),
                                  "le": round(le, 2), "target": tgt,
                                  "achievement": round(ach, 3) if ach is not None else None}
            if ach is not None:
                row["score"] += weights.get(st, 0) * min(ach, CAP) * 100
        row["score"] = round(row["score"], 1)
        row["revenue"] = round(sum(v["revenue"] for v in row["streams"].values()), 2)
        row["le"] = round(sum(v["le"] for v in row["streams"].values()), 2)
        reps.append(row)
    reps.sort(key=lambda r: -r["score"])

    totals = {st: {k: round(sum(r["streams"][st][k] or 0 for r in reps), 2)
                   for k in ("revenue", "weighted", "le", "target")} for st in STREAMS}
    open_p = [p for p in projects if p.status == "OPEN"]
    closed = [p for p in projects if p.status in ("WON", "LOST")]
    won = sum(1 for p in closed if p.status == "WON")
    return {
        "year": year, "currency": cfg.company.base_currency, "weights": weights,
        "reps": reps, "totals": totals,
        "funnel": [{"stage": st.code, "name": st.name.en, "name_zh": st.name.zh,
                    "probability": st.probability, **funnel[st.code]} for st in cfg.stages],
        "open_projects": len(open_p),
        "win_rate": round(won / len(closed), 3) if closed else None,
        "lost_by_reason": _count(p.lost_reason for p in projects if p.status == "LOST"),
    }


def _count(values) -> dict:
    out: dict[str, int] = {}
    for v in values:
        out[v or "?"] = out.get(v or "?", 0) + 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))
