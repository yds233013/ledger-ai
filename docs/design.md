# Design notes

The reasoning behind Ledger AI's architecture, moved out of the README so the
README can stay short. Diagrams are in [architecture.md](architecture.md).

## The core constraint

Most "AI finance app" demos hand a prompt to a language model and print whatever
comes back. If the model says you spent $4,182 on groceries, there is nothing to
check. Often the model cannot check it either — it produced the figure by
predicting text, not by adding anything up.

That is a bad property for a toy. It is a disqualifying one for money.

So Ledger AI is built so that failure mode is structurally impossible, and the
architecture is the argument:

- **A question becomes a validated plan, not SQL and not an answer.** The planner
  emits an `AnalysisPlan` — a small, closed, Pydantic-validated struct
  (`services/analysis/plan.py`). Anything outside that vocabulary fails
  validation loudly rather than reaching the database.
- **The plan compiles to a parameterized SQL aggregate.** Every number a user
  sees is computed by Postgres (`services/analysis/executor.py`). No
  model-authored SQL is ever executed — there is no code path that could, and a
  test asserts the executor cannot even *import* an AI client.
- **The explanation is verified before it is shown.** Every numeric token in the
  narration is matched against the computed result set. A figure that is not in
  the result set causes the whole narration to be discarded and the deterministic
  template used instead (`services/analysis/narrate.py`).
- **The process is streamed and openable.** Five steps — understand, select,
  aggregate, visualize, explain — arrive over SSE as they complete, each
  expandable to show the resolved plan, the filters, the rows and the chart spec.

With no API key configured, Ledger AI is **fully functional**: a rules engine
plans the question, seeded merchant patterns and your own corrections do the
categorization, and template narration writes the prose. Adding a key changes
who *proposes* a plan and who *words* an answer — never who does the arithmetic.

### The user problem

Anyone with more than one account has the same three annoyances, and none of
them is "I need a chatbot":

| Problem | What Ledger AI does |
|---|---|
| Statements are inconsistent, and importing twice duplicates everything | Column layouts are detected, merchants normalized, and idempotency enforced by **database constraints** — not by an application check that a retry can race |
| Categorization is wrong often enough not to be trusted | Every category carries a confidence and a reason; correcting one row teaches every future import, and can be applied retroactively with the blast radius shown first |
| "Did I get charged twice?" is tedious to answer and easy to get wrong | Duplicate, near-duplicate and outlier detection, each alert opening to show the statistics behind it — as observations, never as fraud claims |

---

## The demo

The sign-in page's primary action is **Try the demo**. It provisions a private,
fully-populated account in a couple of seconds: three synthetic accounts, about
250 transactions across eight months, and a populated alerts surface.

| Property | How |
|---|---|
| Isolated | A demo visitor is an **ordinary user row**, so every `user_id` predicate that protects a real account protects them. There is no second, weaker path. |
| Private | The account is created server-side. The browser never receives an address or password for it, so it cannot be re-entered, shared or guessed at. |
| Temporary | `demo_expires_at` is a **column**, checked on every request. The browser mints fresh tokens as old ones expire, so a token-borne deadline could be renewed by leaving a tab open — a column cannot. |
| Cleaned up | An hourly sweep deletes expired accounts and everything they own: rows, stored files, cached analyses, the Redis index and queued jobs. |
| Safe | The sweep selects on `is_demo AND demo_expires_at IS NOT NULL AND demo_expires_at < now()`. A real account has neither column set. |
| Honest | Every account name is prefixed `SANDBOX —`, every description ends `[SYNTHETIC]`, and a standing banner counts down to deletion. |

Provisioning is idempotent per request key (`UNIQUE` on `users`), and the user,
accounts, transactions and alerts are written in **one transaction** — so a
failure half-way leaves no user at all, rather than an empty shell someone then
signs into.

## Architecture in detail

```mermaid
flowchart LR
    B["Browser"]
    subgraph app["Ledger AI"]
        W["web · Next.js"]
        A["api · FastAPI"]
        K["worker · RQ"]
    end
    subgraph data["State"]
        P[("Postgres")]
        R[("Redis")]
        S[("Object storage")]
    end
    B -->|"session cookie"| W
    B -->|"Bearer · REST + SSE"| A
    W -->|"sign-in · demo"| A
    A --> P & R & S
    K --> P & R & S
    R -.->|"dequeue"| K
```

Full diagrams — processing lifecycle, Ask Ledger lifecycle, demo lifecycle and
deletion/retention — are in **[architecture.md](architecture.md)**.

```
apps/
├─ api/                     FastAPI · SQLAlchemy 2.0 · Alembic · RQ
│  └─ ledgerai/
│     ├─ models/            12 tables · integer-cent money · DB-enforced idempotency
│     ├─ routers/           auth · uploads · transactions · dashboard · analysis
│     │                     · receipts · alerts · settings
│     ├─ security/          JWT · rate limiting · filenames · validators · log redaction
│     ├─ jobs/              RQ queue · upload pipeline · retention · demo cleanup
│     └─ services/
│        ├─ categorize/     deterministic engine + optional LLM stage
│        ├─ analysis/       plan · planner · executor · charts · narrate · cache
│        ├─ alerts/         detectors + persistence
│        ├─ ocr/            preprocess · engine · parse
│        ├─ demo.py         ephemeral account provisioning and cleanup
│        └─ lifecycle.py    export · deletion · retention
└─ web/                     Next.js 15 App Router · TanStack Query · Recharts
```

### The data model

Twelve tables. The conventions matter more than the count:

- **Money is integer cents, everywhere.** `amount_cents BIGINT`, `Decimal` for
  parsing, never a float. Negative is outflow, positive inflow — including a
  confirmed receipt, whose total becomes a **negative** transaction so it
  increases spending rather than reducing it.
- **Every user-owned row carries `user_id` and is indexed on it**, and the
  predicate is applied in one shared selectable so no route can forget it.
- **Idempotency is a constraint, not a check.** `uploads(user_id, content_hash)`
  is unique, so identical bytes ingest once. `transactions.dedupe_hash` is unique
  and inserts use `ON CONFLICT DO NOTHING`, so a retried or half-failed job
  converges instead of duplicating spend. Two identical coffees on the same day
  survive as two rows, because the source row index is part of the hash.
- **Enums are `VARCHAR`, not native Postgres enums**, so adding a value later is
  a code change rather than a migration that locks the table.

See **[data-model.md](data-model.md)**.

### Ingestion

CSV column layouts are detected case-insensitively (`Date`/`Posted Date`,
`Description`/`Memo`, a signed `Amount` or separate `Debit`/`Credit`). Merchants
are normalized to a stable `merchant_key`, which is what makes "apply to all
matching" an exact indexed predicate rather than a `LIKE` over a display string.

### Categorization and correction memory

Four stages, highest priority first: **your own corrections** → seeded merchant
patterns → optional LLM → uncategorized. Anything below a 0.60 confidence
threshold lands in a manual-review queue rather than being asserted.

Correcting a row writes to `transaction_corrections`, which is both the audit
trail and the highest-priority categorization signal — so a correction teaches
every future import about that merchant. Applied retroactively, it updates every
row sharing the merchant key **except** rows the user previously corrected
individually, which are protected and reported. The count shown before you
confirm is produced by the same code that performs the write.

### Receipt matching

Candidates are scored on amount proximity, date distance and merchant
similarity, each contribution shown. A rejected candidate is persisted, so a
dismissed suggestion does not reappear after a reload.

### Alerts

Unusual-amount detection uses the **median and median absolute deviation**, not
mean and standard deviation — the outlier being hunted inflates a standard
deviation and hides itself. An amount normal *for its own merchant* is never
reported as unusual; without that rule a $59.99 subscription is flagged every
month for costing more than the typical $15.99 one.

### Ask Ledger

Structured plans, parameterized SQL, and numeric verification, as described
[above](#the-core-constraint). Results are cached under a key that folds in the
user's **data watermark** (latest `updated_at` + row count), so a correction
invalidates every cached answer automatically. There is no manual cache-busting
anywhere in the codebase and no way to serve a stale number after an edit.

Follow-ups carry no hidden state. A refinement chip is a named, deterministic
transform of the validated plan that produced the current answer, identified by
`(run_id, refinement_key)`. A typed follow-up ("what about November?", "only on
my Amex", "by merchant instead") is read against that same previous plan:
whatever the new text names — period, category or merchant, account, question
shape — replaces that part, and everything else is kept
(`services/analysis/follow_up.py`). The only context is the earlier run's stored
plan, looked up by id and scoped to the user, and the understanding step lists
what changed and what was kept. Text that names nothing recognisable, or reads
like a complete new question, is planned fresh.

### Authentication and isolation

Next.js owns the browser session (httpOnly cookie) and mints a 15-minute HS256
bearer token; FastAPI verifies it with the shared `AUTH_SECRET`, requiring `exp`,
`sub`, `iss` and `aud`. Three providers — credentials, demo, and optional GitHub
— converge on that one contract.

A GitHub identity resolves by GitHub's **immutable account id** and never by
email address, *even a verified one*: "the provider verified this mailbox" says
nothing about who owns the Ledger AI account already using it, and linking on it
would let anyone able to set their GitHub address to a known user's address
inherit that user's data.

Cross-user access returns **404, never 403** — a 403 confirms the row exists.

### Rate limiting

Redis fixed-window counters: login 10/5min, demo sessions 5/hour, uploads
30/hour, analyses 60/hour, exports and destructive operations 5/hour.

Failure behaviour is **deliberately asymmetric**, because "fail open" and "fail
closed" are each wrong in one of the two situations the limiter runs in:

| Limit | Store down, development | Store down, production |
|---|---|---|
| login · demo · upload · analysis | allow | **refuse, 503** |
| export · deletion | allow | allow |

The top row is what an anonymous caller reaches, and is exactly where an
uncounted request is the thing being defended against. The bottom row is a
signed-in user acting on their own data; refusing those protects nobody.

The counter and its expiry are set in a single Lua `EVAL`. `INCR` followed by a
separate `EXPIRE` can be interrupted between the two, stranding a counter with no
TTL that nothing re-arms — turning a brief Redis blip into a permanent lockout.

### Decisions worth explaining

**RQ, not Celery.** Redis is already required for the analysis cache, the
pipeline is a single linear function rather than a routing graph, and RQ's
`job.meta` maps one-to-one onto the stage/progress model the UI renders. Celery's
strengths buy nothing here. The trade-off is accepted: RQ is Redis-only with no
built-in scheduler.

**Two authentication paths, chosen per audience.** The public demo runs on
Auth.js with HS256, because anyone cloning this repository would otherwise need
a third-party account before the demo would start, and the build must run
offline. The invite-only private beta runs on Clerk with RS256/JWKS, which is
the correct choice once real accounts and a hosted identity provider exist.
Invitations are enforced twice over: the Clerk instance is restricted, so it
refuses to create an account for an uninvited address, and the API independently
requires a local invitation bound to that address. See
[security.md](security.md) for the full model.

**Currencies are never added together.** FX is out of scope, so aggregates are
restricted to the base currency by a predicate in the same shared builder as the
user-id check, and anything excluded is *named*.

**Chart colour follows the data's job.** Category, trend and comparison charts
are a single measure — the axis labels already carry identity, so they use one
colour rather than spending a categorical palette on redundant encoding.

---

## Testing strategy

```bash
make test      # 1,215 backend tests (pytest) · 341 frontend tests (vitest)
make lint      # ruff · mypy · eslint · tsc --noEmit
```

The strategy is to test **properties, not implementations**, and to make failure
modes reproducible without network access:

- **Isolation is tested adversarially.** A second user cannot reach the first's
  data through any endpoint — asserted per operation, generated from the live
  OpenAPI document so a new route cannot quietly skip the check.
- **Preview matches reality.** The deletion preview is asserted to equal the rows
  actually deleted, table by table, with a positive control proving the fixture
  populates every table so no comparison passes vacuously.
- **Security regressions are pinned to the attack.** A forged `X-Forwarded-For`
  rotating on every request must not buy extra login attempts; a counter
  stranded without a TTL must heal on next use.
- **The AI path never touches the network.** Timeout, rate limit, malformed JSON,
  schema violation and fabricated figures are all exercised with injected fake
  clients, so the suite needs no API key.
- **OCR runs through a fake engine** for parsing tests, so no Tesseract binary is
  needed — while preprocessing tests rasterize real files.

CI runs backend, frontend, migrations (including `downgrade base` and back, and a
model-drift check) and Docker builds — verifying non-root execution, that the
worker builds with **no API image present**, and that both Compose files parse.

