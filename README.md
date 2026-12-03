# Ledger AI

[![CI](https://github.com/yds233013/ledger-ai/actions/workflows/ci.yml/badge.svg)](https://github.com/yds233013/ledger-ai/actions/workflows/ci.yml)

A personal finance workspace where every number it shows you can be checked:
upload a bank statement or a receipt, and ask questions in plain English that
are answered by SQL, not by a language model's guess.

**Live demo: [app.use-ledger-ai.com](https://app.use-ledger-ai.com) → Try the demo (no signup)**

The demo button provisions a private, temporary account with three synthetic
accounts and ~250 transactions; it is deleted automatically when it expires.
Demo runs on synthetic data — Ledger AI connects to no real bank.

![Dashboard showing spending, a category breakdown and an eight-month trend](docs/images/dashboard.jpg)

## What it does, end to end

1. **Ingest** — CSV statements (layout auto-detected: tested against Chase,
   Bank of America, Amex, Capital One, Wells Fargo, Discover and U.S. Bank
   exports, including headerless files and card exports that list purchases as
   positive), text-layer PDF statements in US or UK date order, and receipt
   photos read locally with Tesseract OCR.
2. **Normalize** — merchants mapped to a stable key; re-uploading the same file
   or row is a no-op, enforced by unique constraints.
3. **Categorize** — your own corrections, then seeded merchant rules, then an
   optional LLM; low-confidence rows go to a review queue. One correction can
   be applied to every matching row, with the count shown first.
4. **Flag** — exact and near duplicates and unusual charges (median/MAD), each
   alert opening to show the statistics behind it.
5. **Ask** — a question becomes a validated plan, compiled to a parameterized
   SQL aggregate; the five steps stream over SSE, and any number in the
   narration that is not in the result set causes it to be replaced by a
   template. Follow-ups like “what about November?” or “only on my Amex” keep
   the rest of the earlier question and say what changed. Export everything as a ZIP, or delete it with a preview.

## Architecture

- **web** — Next.js 15 App Router, TanStack Query, Recharts; owns the session cookie.
- **api** — FastAPI, SQLAlchemy 2.0, Alembic; verifies a short-lived bearer token, scopes every query by `user_id`.
- **worker** — RQ consumer for parsing, OCR, categorization, alert detection, plus the hourly maintenance sweeps.
- **State** — Postgres (integer-cent money, idempotency as unique constraints), Redis (queue, cache, rate limits), S3-compatible object storage.
- **Hosting** — five Railway services (web, api, worker, Postgres, Redis), redeployed on every push to `main`.

Works fully with no API key: rules plan the question and templates write the
answer. An OpenAI key changes who *proposes* a plan, never who does the arithmetic.

Stack: Python 3.12 · FastAPI · PostgreSQL 16 · Redis · RQ · Tesseract · Next.js 15 · TypeScript · Docker · GitHub Actions.

## Quick start

```bash
cp .env.example .env && cp apps/web/.env.example apps/web/.env.local
# set the same AUTH_SECRET (openssl rand -base64 32) in both files
make setup && make up && make migrate && make seed && make dev
```

Open <http://localhost:3000> and press **Try the demo**. Full steps are below.

## Tests

**1,543 tests** — 1,205 backend (pytest, against real Postgres and Redis) and
338 frontend (vitest) — plus ruff, mypy, eslint and `tsc`, migration round-trips
and Docker image builds, all in [CI](.github/workflows/ci.yml) on every push.

```bash
make test      # needs `make up` for Postgres and Redis
make lint      # ruff · mypy · eslint · tsc --noEmit
```

---

## Documentation

| Document | Contents |
|---|---|
| [docs/design.md](docs/design.md) | Why it is built this way: plans not SQL, verified narration, demo isolation, rate limiting, testing strategy |
| [docs/screens.md](docs/screens.md) | Every screen, with what it shows and why |
| [docs/architecture.md](docs/architecture.md) | System, processing, analysis, demo and deletion lifecycles |
| [docs/data-model.md](docs/data-model.md) | Tables, constraints, indexes |
| [docs/api.md](docs/api.md) | Every operation, what is public, and error semantics |
| [docs/ai-usage.md](docs/ai-usage.md) | What the model sees, what it never sees, and every fallback |
| [docs/security.md](docs/security.md) | Isolation, auth, demo expiry, OAuth linking, rate limiting, lifecycle |
| [docs/deployment.md](docs/deployment.md) | Railway shape, variables, storage, proxy trust, health checks, rollback, backups |
| [railway/README.md](railway/README.md) | Per-service deployment configuration and the settings that cannot live in it |


---

## Running it locally

### Prerequisites

Docker · Node 22+ · Python 3.12 · [uv](https://docs.astral.sh/uv/) · Tesseract
(`brew install tesseract`)

### Steps

```bash
git clone https://github.com/yds233013/ledger-ai.git && cd ledger-ai

# 1. Set the SAME secret in BOTH files — the API verifies the token the web app
#    mints, so a mismatch means sign-in works and every API call then 401s.
#      .env                 AUTH_SECRET=...
#      apps/web/.env.local  AUTH_SECRET=...
cp .env.example .env
cp apps/web/.env.example apps/web/.env.local
openssl rand -base64 32     # paste into both

make setup      # install backend + frontend dependencies
make up         # Postgres (5433), Redis (6379), MinIO (9000/9001)
make migrate    # apply migrations
make seed       # generate the synthetic development dataset
make dev        # api :8000 · worker · web :3000
```

Open <http://localhost:3000> and press **Try the demo** — no credentials needed.
To use the seeded development account instead, sign in with `DEMO_USER_EMAIL` /
`DEMO_USER_PASSWORD` from your `.env`.

Neither GitHub OAuth nor an OpenAI key is required. The app is fully functional
without both.

### Optional: enable the AI stages

```bash
# .env
AI_ENABLED=true
OPENAI_API_KEY=sk-...
```

This changes who proposes a plan and who words an explanation. Numbers stay
SQL-computed and verified either way. Every response is Pydantic-validated with
a deterministic fallback on timeout, rate limit, malformed JSON, schema
violation, or a fabricated figure.

### Optional: GitHub sign-in

Create an OAuth app at <https://github.com/settings/developers> with callback
`http://localhost:3000/api/auth/callback/github`, then set `AUTH_GITHUB_ID` and
`AUTH_GITHUB_SECRET` in `apps/web/.env.local`. Leave them blank and the button
is simply not rendered.

### Useful commands

| Command | What it does |
|---|---|
| `make dev` | api, worker and web together |
| `make test` | backend + frontend suites |
| `make lint` | ruff · mypy · eslint · tsc |
| `make seed RESET=1` | regenerate the development dataset |
| `make sweep` | retention sweep |
| `make demo-sweep` | delete expired demo accounts |
| `make prod-build` | build the three production images |
| `make prod-smoke` | verify the production containers |
| `make lock` | re-resolve `apps/api/uv.lock` |


Production images, Railway configuration, environment variables and operations are in
[docs/deployment.md](docs/deployment.md).

---

## Known limitations

- **OCR is English-only** (`eng` traineddata); handwritten receipts are out of
  scope. Fields it cannot read are marked *not found* rather than guessed.
- **No FX conversion.** Non-base-currency amounts are reported separately and
  never summed into a base-currency total.
- **Alerts are summarised, not browsed.** The dashboard shows the eight most
  serious open alerts and links to the flagged transactions; there is no
  dedicated alerts page.
- **Alerts are statistical observations** about your own uploaded data — not
  fraud detection, and not a claim that anything is wrong.
- **Receipt-to-transaction matching is a suggestion**, always confirmed by a
  human before anything is written.
- **Persistent accounts are invite-only.** Anyone can use the demo without an
  account; a saved account requires an invitation (Clerk, restricted mode, plus
  a local invitation row — see [docs/security.md](docs/security.md)).
- **Receipt images are stored unencrypted at rest.** Object storage encrypts
  the disk beneath them, but Ledger AI adds no envelope encryption of its own,
  so anyone with bucket credentials can read a receipt. Per-user encryption is
  real work, not a config flag, and it is not done.
- **Rate limits are per-visitor only once a proxy address is configured.**
  Behind a platform edge that no provider publishes a trustworthy IP range for,
  every caller resolves to the edge and shares one budget until
  `TRUSTED_PROXY_IPS` is set from an address the deployment reports. The limits
  hold either way; they are collective rather than individual in between. See
  [docs/deployment.md](docs/deployment.md#proxy-trust).

### Deliberately not built

**Connected bank accounts.** Ledger AI does not connect to any financial
institution. A real aggregator integration needs bank-grade credential handling
and is out of scope; Settings says so rather than showing a dead button.

**"Unused subscription" detection.** Transaction data proves only that a
subscription was *charged* — never that it went unused. Ledger AI reports
recurring charges and says exactly that. Detecting genuinely unused
subscriptions needs product-usage data from each provider, which is an
integration, not an inference available from a bank statement.


---

## A note on the data

Everything is fabricated by `scripts/seed_synthetic.py` and
`services/demo_data.py` from a seeded PRNG. Merchant names are real-world brands
used as plausible labels only — nothing is contacted, integrated or represented.
Accounts are prefixed `SANDBOX —` with `0000`-series masks, descriptions carry a
`[SYNTHETIC]` marker, and the sample receipts are generated images stamped
**NOT A REAL RECEIPT**.

---

## License

[MIT](LICENSE) © 2026 Yash Shah.

The synthetic sample data, generated receipt images and screenshots in `docs/`
are covered by the same licence. Merchant names appearing in them are
real-world brands used as plausible labels for fabricated transactions; no
affiliation, integration or endorsement is implied.

