# AISales

A mobile CRM for B2B frontline sales, built on a sales leader's own method from years on the
front line. Reps use it on their phone between visits: see today's work, move customers and leads
forward one step at a time, write the visit record, and know exactly what is still missing.
Everything company-specific (stages, gate fields, reasons, product lines, currencies) lives in one
settings file, so another B2B company adopts it by editing YAML, not code.

> 中文简介：AISales 是给 B2B 一线销售用的手机 CRM，按一线销售管理者自己的方法论设计。
> 客户按「公海 → 潜在 → 接触谈判 → 交易 → 流失」自动分池；一个客户可以有多条商机，按 START → 30 → 60 → 90 → 100
> 逐格推进，每一格都有门禁字段；三个出口（无效 / 丢单 / 流失）都要写原因。业绩来自三块：现有客户现有项目 + 新项目 + 新客户商机。
> ERP 是后台（客户编号、订单、回款），CRM 是前线（潜在客户、商机、拜访）。

## The method

**Customer pipeline** (computed from leads, never typed):

| 公海 Pool | 潜在 Potential | 接触谈判 Approach | 交易 Active | 流失 Churned |
|---|---|---|---|---|
| no owner yet, anyone can claim | has an owner, no lead yet | a lead at START / 30 / 60 | a lead at 90 / 100, or an ERP order in 12 months | marked with a reason |

**Leads cycle**: one customer can have several leads. A lead moves one stage at a time; entering a stage needs its gate fields.

| Stage | Name | To enter, fill | Default next step |
|---|---|---|---|
| START | 需求 Need | customer + lead details (the rep's own words) | 确认需求，找到对接人 |
| 30 | 测试送样 Sample | need + contact | 等测试结果 |
| 60 | 谈判 Negotiate | annual volume, decision process, payment terms, installed quantity, drawing, test conclusion | 谈价格与交期 |
| 90 | 订单 Order | logistics, invoice type, prepayment, lead time, test report | 跟首单回款 |
| 100 | 复购 Repeat | repurchase (No is a valid answer), consumables order | 跟复购与耗材 |

**Three exits, each needs a reason**: 无效 INVALID (potential customer), 丢单 LOST (lead), 流失 CHURNED (customer after 90).

**Performance comes from three sources**: current customer + current project (leads at 90/100),
new projects (new leads at trading customers), and new-customer leads. The board shows all three,
so a rep who only farms existing accounts sees it every morning.

**Screen rules**: a stage bar on every detail page; the next step is computed, never typed; at most
3 buttons per card; every empty list says what to do; the new-lead form has at most 6 fields.

## Screens (bottom nav)

| Screen | What a rep does there |
|---|---|
| 看板 Board | MTD/YTD vs target, the three sources, my customers and leads, today's visits, today's follow-ups (collect overdue payments, next steps due, leads stuck > 45 days) |
| 客户 Customers | Buckets 公海 / 潜在 / 接触谈判 / 交易 / 流失 / 无效; claim, assign, start a lead, plan a visit, mark invalid or churned |
| 商机 Leads | KPIs, cumulative funnel (count and amount), WIN RATE / LOST / 30→90 days, stage grid, frequent words, lead cards sorted by days waiting |
| Lead detail | Stage bar; the fields the next gate needs appear right below it; Submit saves first, then moves one stage or lists what is missing |
| 拜访 Visits | Weekly plan and record side by side; check-in with distance; record = A/B/C updates, consensus, next step (who / when / what), support needed |
| 我的 Me | Language, ranking, add to home screen, admin tools |

## Try it in your browser (no install)

1. Open <https://github.com/YS188CODING/aisales> while logged in to GitHub.
2. **Code** → **Codespaces** → **Create codespace on main**. Wait 2–3 minutes; the login page opens by itself
   (if not: **Ports** tab → globe icon next to port 8000).
3. Log in with a demo account, password `demo1234`.

## Run it on your own computer (Python 3.10+)

```bash
bash start.sh
```

Or step by step:

```bash
pip install -r requirements.txt
python -m scripts.seed_demo --reset
DEMO_MODE=true uvicorn aisales.main:app --port 8000
```

On a phone, open the address and "Add to Home Screen": it then opens like an app.

### Demo people (all fictional, password `demo1234`)

| Login | Role | Their story |
|---|---|---|
| `lin@demo.com` 林晓 | Sales, East China | Strong current business and an overdue payment; only one new-customer lead |
| `zhou@demo.com` 周磊 | Sales, East China | Hunter: five new-customer leads, nothing at 90 yet, one lead stuck 52 days at 30 |
| `nguyen@demo.com` 阮文海 | Sales, South-East Asia | USD deals converted to CNY, a lead stuck at 60, one churned customer |
| `chen@demo.com` 陈主管 | Manager, East China | Switches every screen to the team view |
| `admin@demo.com` 王总 | Sales director, admin | Sees everyone; ERP import/export, targets, users |

## Adapting it to your company

Copy `config/company.example.yaml` to `config/company.yaml` and edit: company name and base currency,
exchange rates, business lines, gate fields per stage, reasons for the three exits, support types,
stuck days, check-in radius. The app checks the file at start-up and refuses to run with a mistake in it.

## ERP link

ERP is the back office, the CRM the frontline. Version 1 exchanges Excel/CSV files from the admin page:

- **Import** customers (ERP code, name) and orders/payments. Preview first; nothing is saved unless every row is valid.
- **Export** new trading customers that still need an ERP code, and leads at 90/100 with logistics, invoice,
  prepayment and lead time, to create sales orders from.

`aisales/erp/connector.py` is the plug-in point for a live API link.

## AI

With an API key (`ANTHROPIC_API_KEY`, or any OpenAI-compatible `AI_API_KEY` + `AI_BASE_URL` + `AI_MODEL`),
a rep can say the visit once and AI fills the record form. Without a key, simple rules do the same job.
AI only drafts: the rep checks and submits; lead fields are written only when ticked, each with the
sentence it came from; AI never moves a stage, never contacts a customer, never writes to the ERP.

## Production

Set `SECRET_KEY`, `DATABASE_URL` (Postgres recommended) and `HTTPS_ONLY=true`; leave `DEMO_MODE` off.
Create users with `python -m scripts.create_user`. `Dockerfile` included.

## Code map

```
config/company.example.yaml   the process: stages, gate fields, reasons, lines, currencies
aisales/models.py             tables: Customer, Contact, Lead, StageLog, Visit, ErpOrder, Target
aisales/domain/gates.py       the ONLY place a lead's stage changes (one step, gate check, real user in the log)
aisales/domain/customers.py   customer status (computed), codes C-26-0001 / OPP-L-2612-0001, invalid & churn exits
aisales/domain/leads.py       leads page: KPIs, cumulative funnel, rates, cards
aisales/domain/visits.py      weekly plan / record, check-in distance, next steps
aisales/domain/board.py       the board: three sources, follow-ups
aisales/domain/rank.py        ranking: stage moves x10 + new leads x6 + weighted pipeline/10k + won/5k
aisales/domain/keywords.py    rule-based keywords and possible field values from the rep's words
aisales/api/                  one module per screen: board, customers, leads, visits, admin
aisales/web/                  the mobile pages (plain HTML/JS, Chinese and English)
scripts/seed_demo.py          the demo company
tests/                        30 tests: the process rules and each screen
```

```bash
python -m pytest -q
```
