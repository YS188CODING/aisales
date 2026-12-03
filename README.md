# AISales

An AI-assisted CRM for B2B sales teams. It helps each rep run current business
professionally while continuously opening new projects and new customers.
Everything company-specific (stages, gates, currencies, product lines,
performance weights) lives in one settings file, so any B2B company can adopt it
without changing code.

> 中文简介：AISales 是一个面向 B2B 销售团队的 AI 辅助 CRM。客户按「公海 → 潜在 → 接洽 → 交易 → 流失」自动分池；
> 每个客户下可有多个项目，按 START → 30 → 60 → 90 → 100 推进，每一步都要证据；业绩按「现有业务 A / 新项目 B / 新客户 C」
> 三类考核。ERP 作为后台系统（订单、回款、客户编码），CRM 作为前台系统。所有公司差异写在 `config/company.yaml`。

## Try it in your browser (no install)

1. Open <https://github.com/YS188CODING/aisales> while logged in to GitHub.
2. Click the green **Code** button → **Codespaces** tab → **Create codespace on main**.
3. Wait 2–3 minutes while it installs. A browser tab with the login page opens by itself
   (if not: open the **Ports** tab at the bottom and click the globe icon next to port 8000).
4. Log in with a demo account, password `demo1234`.

Codespaces is free for personal GitHub accounts up to a monthly limit. Stop the codespace when you finish
(github.com/codespaces → ⋯ → Stop) so it doesn't use up free hours.

## Try the demo on your own computer (needs Python 3.10+)

```bash
pip install -r requirements.txt
python -m scripts.seed_demo --reset
DEMO_MODE=true uvicorn aisales.main:app --port 8000
```

Open <http://localhost:8000>. The login page lists the demo accounts; the password for all of them is `demo1234`.

The demo company, **Demo Industrial Co.** (fictional), sells industrial materials and equipment:

| Login | Role | Their story |
|---|---|---|
| `anna@demo.com` | Sales rep, team East | Strong current business, but almost no new customers and a $125k overdue payment |
| `ben@demo.com` | Sales rep, team East | A hunter: six new-customer projects, no revenue yet, one lead going cold |
| `carlos@demo.com` | Sales rep, team West | Balanced, but two deals are stuck past their time limit |
| `daniel@demo.com` | Manager, team East | Sees Anna and Ben, their to-do lists and ranking |
| `grace@demo.com` | Sales director / admin | Sees everything, imports ERP data, sets targets |

Things to try: log in as each rep and compare their **Today** list; open *Northwind Electronics → UV curing line
for Factory 3*, see what is missing for stage 90, then **Log activity** and paste a visit note to get an AI draft;
compare the three-stream **Dashboard** as Grace and as Daniel.

## How it works

**Customer status is computed, never typed** (from projects and ERP orders):

| Status | Rule |
|---|---|
| Suspect | No owner yet (public pool, e.g. trade-show cards) |
| Potential | Has an owner, no open project |
| Approach | Has an open project at an early stage (START, 30, 60) |
| Active | Has a project at 90 or 100, or an ERP order in the last 12 months |
| Churned | Marked churned with a reason (only when no project is open) |

**Leads cycle per project.** One customer can have many projects. A project moves one stage at a time and only when
the gate of the next stage is met. The server checks the database, not the browser. Example gates (configurable):

| Stage | Meaning | Required to enter |
|---|---|---|
| START | Lead opened | — |
| 30 | Need qualified | Customer need, contact, lead source |
| 60 | Solution proven | Application, sample/demo given, annual volume, decision process |
| 90 | Commercially committed | Test result = PASS, payment terms, confirmed quote, value |
| 100 | Won | At least one ERP order linked to the project |

Lost projects need a reason. Every move is logged with who did it and when.

**Three performance streams**, set by the server when a project is created:

- **A, current business**: repeat business at an Active customer
- **B, new project**: a new project at an Active customer (account expansion)
- **C, new customer**: any project at a customer that is not Active yet

Each rep gets a yearly target per stream. Score = Σ weight × min(latest estimate ÷ target, 150%) × 100, where latest
estimate = ERP revenue this year + weighted pipeline expected to close this year. Default weights 50 / 25 / 25.

**Today list.** Every morning each rep sees what needs attention, highest priority first: follow-ups due, deals over
their stage time limit, overdue payments, projects ready to advance, missing evidence, silent customers, too few
new-customer projects, and no new B/C project in 30 days. Managers can switch to their whole team.

**AI assistant.** A rep dictates or pastes visit notes; the AI drafts the activity (summary, what the customer agreed,
next step and date), suggests project fields with the exact sentence each came from, and flags risks. Nothing is
saved until the rep confirms. AI never changes a stage, never contacts a customer, never writes to the ERP. The admin
page shows how often drafts are accepted. Works with Anthropic Claude (`ANTHROPIC_API_KEY`) or any OpenAI-compatible
API (`AI_API_KEY`, `AI_BASE_URL`, `AI_MODEL`). With no key, simple rules are used so the CRM still works.

**ERP: backend system; CRM: frontline system.**

| Data | Owner | Direction |
|---|---|---|
| Leads, contacts, activities, projects, stages | CRM | stays in CRM |
| Customer codes, orders, invoices, payments | ERP | ERP → CRM (import) |
| New customers to create in ERP, won projects to turn into orders | CRM | CRM → ERP (export) |

Version 1 exchanges Excel/CSV files from the Admin page (preview first, all-or-nothing, safe to re-import).
To connect an ERP API, implement `aisales/erp/connector.py`.

## Set it up for your company

1. Copy `config/company.example.yaml` to `config/company.yaml` and edit it: company name and currency, exchange
   rates, product lines, lead sources, extra project fields, stages with their gates and probabilities, lost and churn
   reasons, stream weights. The app refuses to start if the file is inconsistent (for example a gate that names an
   unknown field) and says what is wrong.
2. Copy `.env.example` to `.env`, set `SECRET_KEY` to a long random string, choose the database.
3. Create the first admin: `python -m scripts.create_user you@company.com "Your Name" ADMIN`
4. Start: `uvicorn aisales.main:app --host 0.0.0.0 --port 8000`, or `docker build -t aisales . && docker run -p 8000:8000 --env-file .env aisales`.
5. As admin: add users, set targets, import ERP customers and orders.

Put it behind HTTPS (for example Caddy or Nginx) and set `HTTPS_ONLY=true` in production.

## Project layout

```
config/company.example.yaml   all company-specific settings
aisales/config.py             loads and validates the settings
aisales/models.py             database tables
aisales/domain/status.py      customer status and A/B/C stream rules
aisales/domain/stages.py      the only code that changes a stage (gates, log, lost)
aisales/domain/today.py       the daily to-do list
aisales/domain/metrics.py     dashboard, forecast and three-stream score
aisales/ai/                   model gateway and visit-note assistant
aisales/erp/                  file import/export and the ERP connector interface
aisales/api/routes.py         JSON API with permission checks
aisales/web/                  mobile-first web pages (English / 中文)
scripts/seed_demo.py          the demo company
tests/                        automated tests (python -m pytest)
```

## Permissions

Sales reps see and edit their own customers plus the public pool. Managers see and edit their team. Admins see
everything and manage users, targets and ERP data. Logins are personal (no shared password), passwords are hashed,
and repeated failed logins are blocked for 10 minutes.
