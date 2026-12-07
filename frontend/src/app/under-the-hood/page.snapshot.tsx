// Under the hood (P9): the snapshot site's page about the live system behind it: the demo video, the architecture, the
// measured proof, what this snapshot recorded and how to run the real stack. Built into the snapshot only.
import { readFileSync } from "node:fs";
import type { Metadata } from "next";
import type { CSSProperties } from "react";
import { Icon } from "@/components/Icon";
import type { ModelCard } from "@/lib/api";
import { day } from "@/lib/format";
import { CODESPACES, GITHUB, RECORDED } from "@/lib/snapshot";
import styles from "./under-the-hood.module.css";

// Read while the page is built (it is static): the recorded model card, as GET /model/card answered
const card: ModelCard = JSON.parse(readFileSync("public/snapshot/model-card.json", "utf8"));

export const metadata: Metadata = { title: "Under the hood" };

// Measured on the stack this snapshot was recorded from (an 8 GB Apple Silicon laptop, Docker Desktop), 7 Dec 2026:
// `make test`, `make e2e` and `make loadtest` (P9); the quiet-laptop p95 is P7's. ARCHITECTURE §16 has every run.
const MEASURED = {
  backendTests: 499,
  browserTests: 87,
  defects: "4,852",
};

const m = card.metrics;
const PROOF: [value: string, label: string, how: string][] = [
  [
    `${MEASURED.backendTests} + ${MEASURED.browserTests}`,
    "tests, all green",
    `${MEASURED.backendTests} pytest (engines 100% covered) and ${MEASURED.browserTests} Playwright journeys, every role's guided demo and axe WCAG 2.2 AA on every screen`,
  ],
  [
    "100%",
    "of injected title defects caught",
    `${MEASURED.defects} defects planted by the generator, every one flagged, and no flag on a clean parcel`,
  ],
  [
    m.xgboost.pr_auc.toFixed(3),
    "PR-AUC on the gold set",
    `Against ${m.logistic_regression.pr_auc.toFixed(3)} for logistic regression and ${m.rule_checklist.pr_auc.toFixed(3)} for a rule checklist, on ${card.data.gold} parcels never used to train`,
  ],
  [
    m.xgboost.ece!.toFixed(3),
    "calibration error (ECE)",
    `A 20% score means about 1 in 5. Uncalibrated, the same model reads ${m.xgboost_uncalibrated.ece!.toFixed(3)}`,
  ],
  [
    "< 200 ms",
    "map p95 at 100 users",
    "k6, random views over 10,000 parcels: 84 ms on a quiet laptop, 192 ms under memory pressure, 0 of 6,245 requests failed",
  ],
  [
    "0",
    "duplicate ledger writes",
    "50 clients pay one bayana at the same instant with one Idempotency-Key: one payment, two balanced legs",
  ],
];

const SNAPSHOT_VS_LIVE: [what: string, here: string, live: string][] = [
  ["Map", `All ${RECORDED.parcels.toLocaleString("en-IN")} parcels, their risk and the heatmap`, "The same, per viewport from PostGIS"],
  [
    "Dossiers",
    `${RECORDED.search.length} showcase parcels: every tier in every village`,
    "Every parcel, chain and gaps computed on read",
  ],
  ["What-if", "Every combination of each parcel's cures, recorded", "Re-scored and re-priced per click, in about 57 ms"],
  [
    "Price & lock",
    `${RECORDED.strike_percents.length} strikes × ${RECORDED.terms.length} terms a parcel, priced by the worker`,
    "Any strike and last day, queued on Celery",
  ],
  [
    "Escrow ledger",
    "Runs in this tab on the lifecycle and money moves exported from escrow.py",
    "PostgreSQL transactions, row locks and Idempotency-Keys",
  ],
  ["Re-score", "Replays the recorded score: the model is deterministic", "Scores again on the worker, with TreeSHAP"],
  ["Assembly", "One site in Jejuri and every selection from it", "Any 2 to 20 parcels, contiguity from PostGIS"],
  ["Retrain", "Live only", `Trains, calibrates and re-scores every parcel in about 30 s`],
];

export default function UnderTheHood() {
  const { commit, model_version, recorded_on, seed } = RECORDED;
  return (
    <main className={styles.page}>
      <header className={`panel hero ${styles.intro} rise`}>
        <p className={styles.kicker}>Under the hood</p>
        <h1>A recording of the real system, replayed in your browser</h1>
        <p className={styles.lede}>
          Each score, flag, price and hash on this site came from Pramaan&apos;s Python backend: rules, an XGBoost model
          and an options engine behind FastAPI, PostgreSQL with PostGIS, Redis and a Celery worker.{" "}
          <span className="mono">make snapshot</span> recorded their answers, so this page loads instantly and never goes
          down. Open the live stack in one click to run them yourself.
        </p>
        <div className={styles.actions}>
          <a href={CODESPACES} className="btn btn-primary">
            Open in GitHub Codespaces
            <Icon name="arrowRight" size={16} />
          </a>
          <a href={GITHUB} className="btn">
            Read the code
          </a>
          {/* eslint-disable-next-line @next/next/no-img-element -- GitHub serves the live CI status as an SVG */}
          <img src={`${GITHUB}/actions/workflows/ci.yml/badge.svg`} alt="CI status" height={20} />
        </div>
        <p className={styles.meta}>
          <span>
            Model <span className="mono">{model_version}</span>
          </span>
          <span>SEED {seed}</span>
          <span>
            Commit{" "}
            <a className="mono" href={`${GITHUB}/tree/${commit}`}>
              {commit}
            </a>
          </span>
          <span>Recorded {day(recorded_on)}</span>
        </p>
      </header>

      <section className={`panel ${styles.section} rise`} style={{ "--i": 1 } as CSSProperties} aria-labelledby="video">
        <div>
          <h2 id="video">The live system, end to end</h2>
          <p className={styles.sectionLede}>
            Playwright drove the running stack and recorded it: search a parcel, read its title chain, score it, cure it,
            price the bayana and pay it into escrow.
          </p>
        </div>
        <video className={styles.video} controls preload="metadata" poster="/snapshot/demo.jpg" playsInline>
          <source src="/snapshot/demo.mp4" type="video/mp4" />
          <a href="/snapshot/demo.mp4">Download the demo video (MP4)</a>
        </video>
      </section>

      <section className={`panel ${styles.section} rise`} style={{ "--i": 2 } as CSSProperties} aria-labelledby="arch">
        <div>
          <h2 id="arch">Six services, one command</h2>
          <p className={styles.sectionLede}>
            <span className="mono">make up</span> builds and starts them, generates the world, trains the model and
            scores every parcel in about a minute. In production, Caddy sits in front for HTTPS.
          </p>
        </div>
        <div className={styles.diagram} tabIndex={0} role="region" aria-label="Architecture diagram, scrolls sideways">
          <Architecture />
        </div>
        <ul className={styles.ideas}>
          <li>
            <strong>Engines are pure functions.</strong> Routes load a parcel&apos;s records, hand them to an engine and
            save what comes back, so every rule is tested without a database.
          </li>
          <li>
            <strong>Rules before ML.</strong> Fatal defects are found by rules, never estimated; the model weighs what
            the rules cannot decide, and abstains when the evidence is thin.
          </li>
          <li>
            <strong>Slow work goes to Celery.</strong> Scoring, Monte Carlo pricing and retraining run on the worker with
            retries and a dead-letter list; the browser polls the job.
          </li>
        </ul>
      </section>

      <section aria-labelledby="proof" className={`${styles.proofWrap} rise`} style={{ "--i": 3 } as CSSProperties}>
        <h2 id="proof">Measured, not claimed</h2>
        <dl className={styles.proof}>
          {PROOF.map(([value, label, how]) => (
            <div key={label} className={`panel ${styles.tile}`}>
              <dt>{label}</dt>
              <dd>
                <span className={styles.value}>{value}</span>
                <span className={styles.how}>{how}</span>
              </dd>
            </div>
          ))}
        </dl>
      </section>

      <section className={`panel ${styles.section} rise`} style={{ "--i": 4 } as CSSProperties} aria-labelledby="how">
        <div>
          <h2 id="how">How this snapshot was made</h2>
          <p className={styles.sectionLede}>
            <span className="mono">make snapshot</span> starts a one-off container from the API&apos;s own image beside
            the running stack. It calls the real endpoints in process and lets the real worker price every quote, then
            writes the answers to files. This site looks them up and computes nothing itself.
          </p>
        </div>
        <div className={styles.tableWrap} tabIndex={0} role="region" aria-labelledby="how">
          <table className={styles.table}>
            <thead>
              <tr>
                <th scope="col">Feature</th>
                <th scope="col">In this snapshot</th>
                <th scope="col">On the live stack</th>
              </tr>
            </thead>
            <tbody>
              {SNAPSHOT_VS_LIVE.map(([what, here, live]) => (
                <tr key={what}>
                  <th scope="row">{what}</th>
                  <td>{here}</td>
                  <td>{live}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className={`panel ${styles.section} rise`} style={{ "--i": 5 } as CSSProperties} aria-labelledby="run">
        <div>
          <h2 id="run">Run the real stack</h2>
          <p className={styles.sectionLede}>
            In the cloud: Codespaces builds all six services in your own GitHub account, free, in about five minutes,
            and opens the app. On your machine, with Docker:
          </p>
        </div>
        <pre className={styles.code} tabIndex={0} role="region" aria-label="Commands to run the stack locally">
          <code>{`git clone ${GITHUB}.git
cd pramaan-title-intelligence
make up      # http://localhost:3000, demo password pramaan-demo
make test    # 499 backend tests
make e2e     # 87 browser tests
make loadtest`}</code>
        </pre>
      </section>
    </main>
  );
}

/** The six services and what flows between them (ARCHITECTURE §5), drawn in the text colour */
function Architecture() {
  const boxes: [x: number, y: number, w: number, title: string, sub: string][] = [
    [10, 132, 110, "Browser", "any device"],
    [160, 132, 150, "web", "Next.js · React"],
    [350, 132, 150, "api", "FastAPI · engines"],
    [560, 132, 150, "db", "PostgreSQL + PostGIS"],
    [350, 250, 150, "redis", "queue · cache · limits"],
    [560, 250, 150, "worker", "Celery · model · pricing"],
    [560, 14, 150, "seed", "runs once · trains"],
  ];
  const arrows: [x1: number, y1: number, x2: number, y2: number, label: string, lx: number, ly: number][] = [
    [120, 160, 158, 160, "", 0, 0],
    [310, 160, 348, 160, "/api/v1", 329, 150],
    [500, 160, 558, 160, "SQL", 529, 150],
    [425, 188, 425, 248, "jobs", 440, 222],
    [500, 278, 558, 278, "", 0, 0],
    [635, 250, 635, 190, "", 0, 0],
    [635, 70, 635, 130, "", 0, 0],
  ];
  return (
    <svg className={styles.svg} viewBox="0 0 720 320" role="img" aria-labelledby="arch-title">
      <title id="arch-title">
        The browser talks to web (Next.js), which forwards /api/v1 to api (FastAPI). The api reads and writes db
        (PostgreSQL with PostGIS) and queues jobs on redis for the Celery worker, which writes results to db. The seed
        runs once: it generates the parcels, trains the model and scores them.
      </title>
      <defs>
        <marker id="head" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">
          <path d="M0 0 10 5 0 10z" className={styles.head} />
        </marker>
      </defs>
      {arrows.map(([x1, y1, x2, y2, label, lx, ly]) => (
        <g key={`${x1}-${y1}`}>
          <line x1={x1} y1={y1} x2={x2} y2={y2} className={styles.arrow} markerEnd="url(#head)" />
          {label && (
            <text x={lx} y={ly} className={styles.arrowLabel} textAnchor="middle">
              {label}
            </text>
          )}
        </g>
      ))}
      {boxes.map(([x, y, w, title, sub]) => (
        <g key={title}>
          <rect x={x} y={y} width={w} height={56} rx={14} className={styles.box} />
          <text x={x + w / 2} y={y + 24} className={styles.boxTitle} textAnchor="middle">
            {title}
          </text>
          <text x={x + w / 2} y={y + 42} className={styles.boxSub} textAnchor="middle">
            {sub}
          </text>
        </g>
      ))}
    </svg>
  );
}
