# Pramaan

**Evidence-linked land title-risk intelligence → risk-priced acquisition structuring.**

Pramaan ("proof") reads every record of a land parcel: the revenue record (RoR / 7/12), the deed chain from the
Sub-Registrar, bank charges in the EC and CERSAI, and the parcel's map polygon. Then it answers three questions:

1. **Is the title chain clean?** Deterministic rules rebuild who owned the parcel and when, and flag broken links,
   rapid flips, left-out heirs, unreleased loans and record gaps, each tied to the record that proves it.
2. **How risky is the parcel?** A calibrated XGBoost model turns those facts into a dispute probability with its five
   biggest reasons. When the evidence is too thin it refuses to guess: **UNCLEAR — ESCALATE**.
3. **What is a fair price to lock it?** The bayana (earnest money) of an Agreement to Sell is priced as a call option
   whose value falls as risk rises, and a double-entry escrow ledger runs the deal to completion.

All data is synthetic, all money is virtual and nothing here is legal advice (see the disclaimers below).

![Parcel dossier: dispute risk with its TreeSHAP reasons](docs/dossier.png)

<table><tr>
<td><img src="docs/overview.png" alt="Overview with the five-step guided demo"></td>
<td><img src="docs/map.png" alt="Map of expected disputes across Maharashtra"></td>
</tr></table>

Run it locally in one command (below), sign in with a one-click demo role, and the Overview's guided demo walks you
through one parcel in five steps.

## What is inside

| | |
| --- | --- |
| Title-chain engine | 7 chain rules and 5 record-gap rules as pure functions, each flag with its value and evidence IDs |
| Risk model | XGBoost + Platt scaling + a label-noise correction, TreeSHAP reasons, abstention on thin evidence, a model card |
| Options | CRR binomial lattice (1,000 steps) and antithetic, moment-matched Monte Carlo (200,000 paths), a basket option for land assembly |
| Escrow | ISSUED → ESCROW_LOCKED → CURE_PENDING → EXERCISED / REFUNDED / EXPIRED as idempotent, double-entry, row-locked transactions |
| Map | 10,000 parcels on MapLibre GL + PostGIS: risk colours, an expected-disputes heatmap, restricted zones, search, multi-select |
| What-if | Tick a cure ("discharge the CERSAI lien") and see the new risk and bayana in tens of milliseconds |
| Assembly | Are the selected parcels one contiguous site, which ones can hold it up, and what an option on the site is worth |
| Evidence report | A printable dossier and canonical JSON whose SHA-256 regenerates identically for the same records |
| Roles | Analyst, Developer, Buyer and Admin, each seeing only its screens; every restricted endpoint answers 403 to the others |
| Admin | p50/p95 latency, queue depth, dead letters, score drift (PSI) and retraining |

## Architecture

```mermaid
flowchart LR
    U([Browser]) -->|HTTPS| C["caddy (production)<br/>TLS · compression"]
    C --> WEB["web<br/>Next.js · React · TypeScript"]
    WEB -->|"/api/v1/* same-origin proxy"| API["api<br/>FastAPI"]
    API -->|"SQL + PostGIS"| DB[("db<br/>PostgreSQL + PostGIS")]
    API -->|"cache · rate limits · enqueue"| RD[("redis")]
    RD -->|jobs| WK["worker<br/>Celery"]
    WK --> DB
    SEED["seed (runs once)<br/>generate · load · train · score"] --> DB
```

- **Engines are pure functions** (`backend/app/engines/`): routes and tasks load a parcel's *bundle* of records, hand it
  to an engine and save what comes back, so every rule is unit-tested without a database.
- **Rules before ML:** fatal defects are caught by deterministic rules, never estimated; the model ranks what the rules
  cannot decide.
- **Slow work goes to Celery:** scoring, Monte Carlo pricing and retraining run on the worker; the browser polls
  `/jobs/{id}`.
- **One origin:** Next.js forwards `/api/v1/*` to the API, so the session is an httpOnly cookie and there is no CORS. In
  production Caddy sits in front for HTTPS.

**Stack:** Next.js 16, React 19, TypeScript 6 · FastAPI, SQLAlchemy 2, Pydantic · PostgreSQL 19 + PostGIS 3.7 · Redis 8
· Celery 5 · pandas, scikit-learn, XGBoost · MapLibre GL JS + OpenFreeMap · Docker Compose · Caddy · Playwright, pytest,
k6, axe · GitHub Actions.

## Run it locally

Needs Docker, plus Node 26 for the browser tests.

```bash
make up
```

This builds and starts all six services, generates 10,000 synthetic parcels, trains the model and scores every parcel
(about a minute the first time). Open http://localhost:3000 and click a demo role (password `pramaan-demo`).

| Command | What it does |
| --- | --- |
| `make test` | pytest inside the api container; fails under 80% engine coverage |
| `make lint` | ruff (check and format), ESLint and `tsc --noEmit` |
| `make e2e` | the Playwright suite against the running stack: every role's guided demo, axe accessibility checks and more |
| `make loadtest` | k6: the map's viewport API at 100 users, then 50 clients paying one bayana at the same instant |
| `make reset` | wipe the database and boot again from the seed |

API docs (OpenAPI) are at http://localhost:3000/api/v1/docs. The production stack (`docker-compose.prod.yml`, with Caddy
for HTTPS) runs the same code; `.env.example` lists every setting.

## Results (measured)

Every number below was measured on the default seed (SEED 42, 10,000 parcels, model `v1-8e40ce03`). The risk metrics come
from a gold set of 400 parcels with clean labels that was never used for training, calibration or any design choice.

| Area | Target | Result |
| --- | --- | --- |
| Title rules | catch every injected defect, no false flags | 4,852 injected defects in 3,870 parcels: **100% caught, 0 false flags** |
| Risk ranking (PR-AUC) | beat both baselines | **0.632** vs logistic regression 0.611 and a rule checklist 0.417 |
| Recall at 90% precision | beat both baselines | **25.0%** vs 21.1% and 3.9% |
| Calibration (15-bin ECE) | ≤ 0.05 | **0.046** (uncalibrated 0.094) |
| Abstention | fewer false "clear" results at ≥ 85% coverage | false clears **20 → 15** at 93.8% coverage |
| Option pricing | lattice and Monte Carlo within 2% | every option worth ≥ 0.1% of its parcel agrees within 2% (worst 1.75%) |
| Map viewport | p95 ≤ 200 ms at 100 users | **84 ms** straight to the API, **87–112 ms** through HTTPS (production stack on a laptop; 200–297 ms while it was under memory pressure) |
| Duplicate ledger writes | 0 under concurrency | **0**: 50 clients paying one bayana at once with one key get one ledger entry; 50 racing moves get 1 win and 49 refusals |
| Engine test coverage | ≥ 80% | **100%** (499 backend tests; 87 browser tests, every role's guided demo included) |

Each number is reproducible: `make reset` rebuilds the same world and the same model version from `SEED`.

## Repository layout

```
backend/app/
  engines/      pure domain logic: chain.py, gaps.py, features.py, risk.py, pricing.py, escrow.py, whatif.py, assembly.py
  routes/       FastAPI endpoints: validate → load → engine → save → respond
  ml/train.py   baselines, XGBoost, calibration, gold-set metrics, model card
  data/         synthetic world generator and the seed
  worker.py     Celery tasks: score, quote, retrain
  models.py     every table · schemas.py every request/response · bundle.py rows ↔ bundles
backend/tests/  pytest: one file per engine and per route
frontend/src/   Next.js pages (app/), components/, lib/api.ts (typed client + job polling)
frontend/e2e/   Playwright: every role's guided demo, axe accessibility on every screen
loadtest/       k6 scripts · db/ PostGIS image · Caddyfile + docker-compose.prod.yml for production
```

## Deploy

The production stack is `docker-compose.prod.yml`: the same six services plus Caddy for automatic HTTPS. Any Linux VM
with 2+ GB of RAM and Docker runs it (every image is multi-arch, so an Arm VM such as Oracle Cloud's Always Free
Ampere A1 works):

```bash
git clone <this repo> && cd <this repo>
cp .env.example .env   # then set strong secrets and SITE_ADDRESS=<your domain>
docker compose -f docker-compose.prod.yml up --build --detach --wait
```

Point your domain's A record at the server and open ports 80 and 443; Caddy fetches the certificate by itself.

## Known limitations

- **The model is not monotone in the flags.** Curing a defect should never raise a title's risk, but XGBoost is not
  forced to respect that. On the default seed, doing every cure that applies lowers the score of 2,758 of the 2,910
  scored parcels with a curable flag, leaves 12 unchanged and **raises it slightly on 140 (4.8%)**. The what-if panel
  says so when it happens, and the model card measures it after every training. The fix is XGBoost's
  `monotone_constraints` on the flag counts, but changing the model means re-running the gold-set evaluation, so it is
  left as a deliberate decision rather than a quiet change.
- **Synthetic world.** Records and outcomes come from a documented simulation, so the model's lead over logistic
  regression (2.0 points of PR-AUC) says the pipeline works, not how it would do on real court data.
- **Calibration sits at the sampling floor.** On 375 scored gold parcels a perfectly calibrated model would show an ECE
  of 0.051 on average, so 0.046 is as good as this sample can show.
- **Value pushes the score up a little even on flag-free land** (the 13–20% reliability bin: predicted 17%, observed
  11%).
- **Public demo accounts** can write: sign-ins (10 a minute), writes (120 a minute per IP) and retraining (one every 10
  minutes) are limited, and a reset restores the demo data from the seed.
- A site's basket option is priced but not issued; co-owners share one seller account; a quote stays issuable for 24
  hours even if the parcel is re-scored meanwhile.

## Disclaimers

1. **Not legal advice.** Pramaan is an academic decision-support prototype, not a Title Search Report or legal opinion
   (Advocates Act 1961, ss. 29, 33). Any real transaction needs an enrolled advocate.
2. **Simulated finance.** The options sandbox uses virtual funds. It offers no exchange-traded derivative (SCRA s. 18A),
   collective investment scheme or REIT unit. An ATS transfers no title (TPA s. 54).
3. **Synthetic data.** Ownership chains, mutations and liens are synthetic and pseudonymized. No portal was scraped, and
   no Aadhaar/PAN is stored (IT Act s. 43, DPDP Act 2023).
4. **Presumptive records.** Indian land records give presumptive, not guaranteed, title (Samiullah v. State of Bihar,
   2025). Map overlays are indicative and not valid for boundary measurement.
5. **AI uncertainty.** Scores are probabilistic estimates trained on noisy labels. Parcels with thin evidence always go
   to human review, in line with RBI's FREE-AI principles.

Basemap © OpenStreetMap contributors, served by OpenFreeMap.
