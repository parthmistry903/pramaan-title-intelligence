<div align="center">

<img src="frontend/src/app/icon.svg" width="72" alt="">

# Pramaan

**Title-risk intelligence for Indian land records.**

Rules rebuild a parcel's 30-year chain of ownership. A calibrated XGBoost model gives the chance of a dispute and the
five facts behind it. An options engine prices the bayana from that risk, and a double-entry escrow ledger settles the
deal.

[![CI](https://github.com/parthmistry903/pramaan-title-intelligence/actions/workflows/ci.yml/badge.svg)](https://github.com/parthmistry903/pramaan-title-intelligence/actions/workflows/ci.yml)
[![Live demo](https://img.shields.io/badge/live%20demo-pramaan.parthmistry.me-D33822)](https://pramaan.parthmistry.me)
[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/parthmistry903/pramaan-title-intelligence?quickstart=1)

**[Open the live demo](https://pramaan.parthmistry.me)** · **[Watch it run](https://pramaan.parthmistry.me/under-the-hood/#video)** ·
**[Run it yourself](#run-it)** · **[Architecture](#architecture)** · **[Results](#results)**

</div>

<a href="https://pramaan.parthmistry.me"><img src="docs/hero.png" alt="A parcel's dossier in Pramaan: a calibrated dispute risk with the five facts that moved it most"></a>

## The problem

In India a land deal starts with the bayana, earnest money that locks an Agreement to Sell, often before anyone reads
30 years of records. Those records disagree more often than buyers expect: the revenue record (7/12) lags the deeds,
loans filed with CERSAI never reach the Encumbrance Certificate, and heirs drop out of partitions. A manual Title
Search Report costs ₹4,000 to ₹40,000+ and takes one to four weeks.

## What Pramaan answers

| Question | How Pramaan answers it | Code |
| --- | --- | --- |
| Is the title chain clean? | 7 chain rules and 5 record-gap rules, deterministic, each flag tied to the registration number or charge ID that proves it | `engines/chain.py` `engines/gaps.py` |
| How likely is a dispute? | XGBoost with Platt scaling and a label-noise correction, the five biggest TreeSHAP reasons, and **UNCLEAR, escalate** when the evidence is thin | `engines/risk.py` `ml/train.py` |
| What should the bayana cost? | A call option on the risk-adjusted value: a 1,000-step CRR lattice, checked by 200,000-path Monte Carlo | `engines/pricing.py` |
| Can the money move twice? | No: every escrow move is one idempotent, double-entry transaction under row locks | `engines/escrow.py` `routes/options.py` |
| What if the seller cures it? | Tick a document the seller could obtain and read the new risk and bayana in about 57 ms | `engines/whatif.py` |
| Do these plots make one site? | PostGIS contiguity, the parcels that could hold the deal up, and a basket option on the whole site | `engines/assembly.py` |

Four roles see the product their own way: an **analyst** audits the evidence and the model, a **buyer** reads a
plain-language verdict and runs a bayana sandbox, a **developer** assembles sites, an **admin** watches latency, queues,
failed jobs and drift.

## See it

<table>
<tr>
<td width="50%"><img src="docs/map.png" alt="Map of 10,000 parcels coloured by dispute risk, with a parcel's summary open"><br><b>Map.</b> 10,000 parcels on PostGIS and MapLibre, coloured by risk; zoomed out, a heatmap of expected disputes.</td>
<td width="50%"><img src="docs/chain.png" alt="A parcel's title chain drawn deed by deed, with the flagged deed marked"><br><b>Title chain.</b> Every deed oldest first, the owners between them, each finding linked to its record.</td>
</tr>
<tr>
<td><img src="docs/whatif-price.png" alt="What-if cures lowering the risk, and the bayana priced by lattice and Monte Carlo"><br><b>Cure and price.</b> Two documents take this parcel from 29% to 7%; a lattice and Monte Carlo price the bayana and check each other.</td>
<td><img src="docs/ledger.png" alt="An option's lifecycle and its balanced ledger legs"><br><b>Escrow.</b> Pay the bayana, exercise, and read every balanced ledger leg.</td>
</tr>
</table>

## Results

Measured on the default world: SEED 42, 10,000 parcels, model `v1-8e40ce03`. The gold set is 400 parcels with clean
labels that no training, calibration or design choice ever saw. `make reset` rebuilds the same world and the same model.

| Area | Target | Result |
| --- | --- | --- |
| Title rules | catch every planted defect, flag no clean parcel | **100%** of 4,852 defects in 3,870 parcels; **0** flags on the 6,130 clean ones |
| Risk ranking, PR-AUC | beat both baselines | **0.632** against 0.611 (logistic regression) and 0.417 (rule checklist) |
| Recall at 90% precision | beat both baselines | **25.0%** against 21.1% and 3.9% |
| Calibration, 15-bin ECE | 0.05 or less | **0.046** (0.094 before calibration) |
| Abstention | fewer false "clear" calls | **20 → 15** at 93.8% coverage |
| Option pricing | lattice and Monte Carlo within 2% | **every** option worth 0.1% of its parcel or more, over 9,413 parcels; worst gap 1.75% |
| Map viewport p95, 100 users (k6) | 200 ms or less | **74–127 ms** on a quiet laptop, 192 ms under memory pressure; 0 failed requests |
| Duplicate ledger writes | none under concurrency | **0**: 50 clients paying one bayana at once make one payment; 50 racing moves get 1 win and 49 × 409 |
| What-if | under 1 s | **57 ms** median, 84 ms p95 |
| Tests | all green in CI | **499** backend tests (engines 100% covered), **87** browser tests, axe WCAG 2.2 AA on every screen |

<img src="docs/model.png" alt="The model card: PR-AUC, recall, calibration error and false clears on the gold set">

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

Three rules hold the design together:

- **Engines are pure functions.** Routes load a parcel's bundle of records, hand it to an engine and save what comes
  back, so every rule is tested in milliseconds without a database.
- **Rules before ML.** Rules find fatal defects in the records themselves; the model weighs what the rules cannot decide.
- **Slow work goes to Celery.** Scoring, Monte Carlo pricing and retraining run on the worker with retries and a
  dead-letter list; the browser polls the job.

### The live demo is a recording of this stack

The public link runs on Cloudflare Pages with no server, database or keys, and every number on it came from the
backend above. `make snapshot` calls the real API in process and lets the real worker price every quote, then writes
the answers to JSON. The static build looks them up. The escrow ledger runs in the visitor's tab on rules exported from
`escrow.transition` itself, so no engine, model or price exists twice. Codespaces boots the full stack in one click.

```mermaid
flowchart LR
    STACK["running stack<br/>api · worker · db · redis"] -->|"make snapshot"| FILES[("recorded answers<br/>JSON, in the repo")]
    FILES -->|"npm run build:snapshot"| PAGES["Cloudflare Pages<br/>static site"]
    PAGES --> V([Browser])
```

## Engineering highlights

- **A model that knows when not to answer.** Training labels carry 8% noise, like court records matched imperfectly
  to parcels. Platt scaling learns the noisy rate, and one closed-form correction, *p* = (*q* − 0.08) / 0.84, recovers
  the real one. When two of six evidence checks are missing, the API returns UNCLEAR and the parcel goes to an advocate.
- **Two pricing methods that must agree.** The textbook settings (200 lattice steps, 20,000 paths) agreed within 2% on
  only 58% of parcels, because risk pushes most options out of the money. 1,000 steps and moment-matched Monte Carlo
  bring every one within 2%, in about 2 ms each.
- **A ledger that cannot pay twice.** Each move claims its Idempotency-Key, locks the option row, checks its version,
  locks the holder's wallet and writes balanced legs in one transaction. A concurrency test found a deadlock under
  `FOR UPDATE`; the fix is `FOR NO KEY UPDATE`, explained in `routes/options.py`.
- **Reproducible to the byte.** The same SEED gives the same records, the same model version and an evidence report
  with the same SHA-256, so anyone can check any number in this README.
- **Fast where it counts.** PostgreSQL builds the map's GeoJSON in one query on a GiST index; the zoomed-out heatmap
  loads once, so panning costs nothing.
- **Secure by default.** A nonce Content-Security-Policy, an httpOnly session cookie, per-IP limits on sign-ins and
  writes, bare 500s, and pip-audit plus npm audit in CI.

## Run it

**In the cloud, one click.** [Open in GitHub Codespaces](https://codespaces.new/parthmistry903/pramaan-title-intelligence?quickstart=1):
it builds all six services in your account and opens the app (a few minutes the first time).

**On your machine,** with Docker:

```bash
git clone https://github.com/parthmistry903/pramaan-title-intelligence.git
cd pramaan-title-intelligence
make up
```

`make up` builds the services, generates 10,000 parcels, trains the model and scores every parcel in about a minute.
Open http://localhost:3000 and pick a role (demo password `pramaan-demo`); the Overview's guided demo walks one parcel
in five steps.

| Command | What it does |
| --- | --- |
| `make test` | 499 backend tests in the api container; fails under 80% engine coverage |
| `make e2e` | 87 Playwright tests: every role's guided demo, axe accessibility on every screen |
| `make loadtest` | k6: the map at 100 users, then 50 clients paying one bayana at the same instant |
| `make lint` | ruff, ESLint and `tsc --noEmit` |
| `make reset` | wipe the database and rebuild the same world from SEED |
| `make snapshot` | record the API's answers for the static demo site |

API docs (OpenAPI) are at http://localhost:3000/api/v1/docs.

## Tech stack

| Layer | Tools |
| --- | --- |
| Frontend | Next.js 16, React 19, TypeScript (strict), SWR, MapLibre GL JS with OpenFreeMap |
| API | FastAPI, Pydantic, SQLAlchemy 2, JWT in an httpOnly cookie |
| Data | PostgreSQL 19 with PostGIS 3.7, Redis 8 |
| Jobs | Celery 5 with retries, backoff and a dead-letter list |
| ML and pricing | pandas, scikit-learn, XGBoost with TreeSHAP, NumPy |
| Quality | pytest, Playwright, axe, k6, ruff, ESLint, GitHub Actions |
| Delivery | Docker Compose, Caddy, Cloudflare Pages, GitHub Codespaces |

<details>
<summary><b>Repository layout</b></summary>

```
backend/app/
  engines/      pure domain logic: chain, gaps, features, risk, pricing, escrow, whatif, assembly
  routes/       FastAPI endpoints: validate → load → engine → save → respond
  ml/train.py   baselines, XGBoost, calibration, gold-set metrics, model card
  data/         the synthetic world's generator, the seed, and the snapshot recorder
  worker.py     Celery tasks: score, quote, retrain
backend/tests/  pytest: one file per engine and per route
frontend/src/   Next.js pages, components, lib/api.ts (typed client) and lib/snapshot.ts (the recorded demo)
frontend/e2e/   Playwright on the live stack · e2e-snapshot/ on the static site
loadtest/       k6 scripts · docker-compose.prod.yml and Caddyfile for production · .devcontainer for Codespaces
```

</details>

<details>
<summary><b>Design decisions</b></summary>

| Choice | Over | Why |
| --- | --- | --- |
| Rules first, ML second | One model for everything | Records prove a broken chain; the model weighs only what rules cannot decide |
| A calibrated probability with abstention | A raw score | A 20% score should mean about 1 in 5, and thin evidence should reach a person |
| Flags computed on read | A flags table | Derived data that is never stored cannot go stale |
| A same-origin proxy and an httpOnly cookie | Tokens in localStorage | No CORS, and page scripts can never read the session |
| Polling `/jobs/{id}` | WebSockets | Jobs take milliseconds to seconds; polling is simpler and enough |
| A recorded snapshot for the public link | An always-on server, or the engines rewritten in TypeScript | Free and always up, and every number stays the backend's own |

</details>

## Scope and roadmap

- **A synthetic world, built to be checked.** A deterministic generator plants defects at documented rates (CAG's
  7.77% failed transfers among them), so the rules can be scored against ground truth. Real court and registry data is
  the next step for the model.
- **Monotone cures.** Applying every cure lowers the score on 94.8% of curable parcels; on 4.8% it rises slightly,
  because XGBoost is free to learn interactions. The model card measures this after every training and the what-if
  panel says so on the spot. Monotone constraints on the flag counts, with a fresh gold-set evaluation, are the next
  model version.
- **Calibration at the sampling floor.** On 375 scored gold parcels a perfectly calibrated model would average an ECE
  of 0.051; 0.046 is as tight as this sample can show. A larger gold set will tighten it.
- **To 10 million parcels.** Vector tiles in place of per-view GeoJSON, parcels partitioned by district, read replicas
  for the map. The engines stay as they are: they are pure functions of one parcel's records.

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

---

<div align="center">

**Parth Mistry** · [GitHub](https://github.com/parthmistry903) · [LinkedIn](https://www.linkedin.com/in/parth-mistry-771064329) · [Portfolio](https://code.parthmistry.me)

</div>
