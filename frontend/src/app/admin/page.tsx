"use client";
// Admin console (NFR-12, NFR-6, FR-12): how the system is doing (API latency, the job queue, failed jobs, score drift),
// what it holds, a retrain button and everyone who can sign in. The numbers refresh every ten seconds.
import { useState } from "react";
import { Icon } from "@/components/Icon";
import { RiskChip } from "@/components/SeverityChip";
import { api, useApi, waitForJob, type AdminStats, type ApiError, type RiskTier, type User } from "@/lib/api";
import { moment, percent } from "@/lib/format";
import { ROLES } from "@/lib/roles";
import styles from "./admin.module.css";

const WHOLE = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });
const TIERS: RiskTier[] = ["LOW", "MEDIUM", "HIGH", "UNCLEAR"];
const RETRAIN_SECONDS = 180; // training and re-scoring 10,000 parcels takes about half a minute
// The usual reading of a population stability index
const DRIFT = (psi: number) =>
  psi < 0.1 ? "Stable" : psi < 0.25 ? "Moved: watch the next scores" : "Shifted: the model needs a look";

type Retrained = { model_version: string; scored: number; metrics: { xgboost: { pr_auc: number } } };

export default function AdminPage() {
  const stats = useApi<AdminStats>("/admin/stats", { refreshInterval: 10_000 });
  const users = useApi<User[]>("/admin/users");
  const error = stats.error ?? users.error;

  if (error) {
    return (
      <main className={styles.page}>
        <div role="alert" className={`panel ${styles.problem}`}>
          <p className="error">
            <Icon name="alert" size={16} />
            {error.status === 403 ? "The admin console is for admins." : error.message}
          </p>
          {error.status !== 403 && (
            <button type="button" className="btn" onClick={() => [stats, users].forEach((r) => r.mutate())}>
              Try again
            </button>
          )}
        </div>
      </main>
    );
  }

  if (!stats.data || !users.data) {
    return (
      <main className={styles.page} aria-busy="true">
        <div className={`skeleton ${styles.titleSkeleton}`} />
        <div className={`skeleton ${styles.panelSkeleton}`} />
      </main>
    );
  }

  const s = stats.data;
  return (
    <main className={styles.page}>
      <header className={`${styles.header} rise`}>
        <h1>Admin console</h1>
        <p className={styles.lede}>
          How Pramaan is running, what it holds and who can sign in. Model <span className="mono">{s.model_version}</span>.
        </p>
      </header>

      <dl className={`${styles.tiles} rise`}>
        <Tile
          hero
          label="API response time"
          value={s.latency.p95_ms === null ? "—" : `${WHOLE.format(s.latency.p95_ms)} ms`}
          note={
            s.latency.p50_ms === null
              ? "No requests yet"
              : `p95 · median ${WHOLE.format(s.latency.p50_ms)} ms, last ${WHOLE.format(s.latency.samples)} requests`
          }
        />
        <Tile label="Jobs waiting" value={WHOLE.format(s.queue_depth)} note="Scores, quotes and retraining in the queue" />
        <Tile
          label="Failed jobs"
          value={WHOLE.format(s.dead_letters)}
          note="Gave up after 3 retries (the dead-letter list)"
        />
        <Tile
          label="Score drift"
          value={s.drift ? `PSI ${s.drift.psi.toFixed(3)}` : "—"}
          note={s.drift ? DRIFT(s.drift.psi) : "Retrain to record the training scores"}
        />
      </dl>

      <section className={`panel ${styles.section} rise`} aria-labelledby="holds-title">
        <h2 id="holds-title">What Pramaan holds</h2>
        <dl className={styles.facts}>
          <div>
            <dt>Parcels</dt>
            <dd>{WHOLE.format(s.parcels)}</dd>
          </div>
          <div>
            <dt>Predictions logged</dt>
            <dd>{WHOLE.format(s.predictions)}</dd>
          </div>
          <div>
            <dt>Options</dt>
            <dd>{WHOLE.format(s.options)}</dd>
          </div>
          <div>
            <dt>Users</dt>
            <dd>{WHOLE.format(s.users)}</dd>
          </div>
        </dl>
        <ul className={styles.tiers} aria-label="Parcels by risk tier">
          {TIERS.map((tier) => (
            <li key={tier}>
              <RiskChip tier={tier} />
              <span className="mono">{WHOLE.format(s.tiers[tier] ?? 0)}</span>
            </li>
          ))}
        </ul>
      </section>

      {s.drift && <DriftChart drift={s.drift} />}

      <section className={`panel ${styles.section} rise`} aria-labelledby="failures-title">
        <h2 id="failures-title">Failed jobs</h2>
        {s.failures.length === 0 ? (
          <p className="muted">No job has failed its retries.</p>
        ) : (
          <ul className={styles.failures}>
            {s.failures.map((failure, i) => (
              <li key={i}>
                <strong className="mono">{failure.task.replace("app.worker.", "")}</strong>
                <span className="muted">{moment(failure.failed_at)}</span>
                <span className="mono">{failure.error}</span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <Retrain onDone={() => stats.mutate()} />

      <section className={`panel ${styles.section} rise`} aria-labelledby="users-title">
        <h2 id="users-title">Users</h2>
        <div className={styles.tableWrap} tabIndex={0} role="region" aria-labelledby="users-title">
          <table className={styles.table}>
            <thead>
              <tr>
                <th scope="col">Name</th>
                <th scope="col">Email</th>
                <th scope="col">Role</th>
              </tr>
            </thead>
            <tbody>
              {users.data.map((user) => (
                <tr key={user.id}>
                  <th scope="row">{user.name}</th>
                  <td className="mono">{user.email}</td>
                  <td>
                    <span className="badge">{ROLES[user.role].label}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </main>
  );
}

// The first tile is the screen's hero card (ARCHITECTURE §12)
function Tile({ label, value, note, hero }: { label: string; value: string; note: string; hero?: boolean }) {
  return (
    <div className={`panel ${hero ? "hero" : ""} ${styles.tile}`}>
      <dt>{label}</dt>
      <dd>
        <span className={styles.value}>{value}</span>
        <span className={styles.note}>{note}</span>
      </dd>
    </div>
  );
}

/** Today's share of scores in each tenth of the training scores. Drawn in the text colour: colour means risk here */
function DriftChart({ drift }: { drift: NonNullable<AdminStats["drift"]> }) {
  const [W, H, PAD] = [320, 120, 22];
  // Headroom over the tallest bar, but never so little that a tenth's small wobble looks like a shift
  const top = Math.max(0.15, 1.2 * Math.max(...drift.bins.map((bin) => Math.max(bin.actual, bin.expected))));
  const y = (share: number) => H - PAD - (share / top) * (H - 2 * PAD);
  const step = (W - 2 * PAD) / drift.bins.length;
  return (
    <section className={`panel ${styles.section} rise`} aria-labelledby="drift-title">
      <div>
        <h2 id="drift-title">Score drift</h2>
        <p className={styles.lede}>
          The scores parcels carry today, against the scores the model gave its training parcels. Each bar is one tenth of
          the training scores, so if nothing has changed every bar reaches the dashed line.
        </p>
      </div>
      <figure className={styles.figure}>
        <svg viewBox={`0 0 ${W} ${H}`} className={styles.chart} role="img" aria-label={`Score drift: PSI ${drift.psi}`}>
          {drift.bins.map((bin, i) => (
            <g key={i}>
              <rect
                className={styles.bar}
                x={PAD + i * step + 3}
                y={y(bin.actual)}
                width={step - 6}
                height={H - PAD - y(bin.actual)}
              />
              <line className={styles.expected} x1={PAD + i * step} x2={PAD + (i + 1) * step} y1={y(bin.expected)} y2={y(bin.expected)} />
            </g>
          ))}
          <line className={styles.axis} x1={PAD} x2={W - PAD} y1={H - PAD} y2={H - PAD} />
          <text className={styles.tick} x={PAD} y={H - 8}>
            Lowest scores
          </text>
          <text className={styles.tick} x={W - PAD} y={H - 8} textAnchor="end">
            Highest
          </text>
        </svg>
        <figcaption className={styles.note}>
          PSI {drift.psi.toFixed(3)} over {WHOLE.format(drift.scores)} parcels: {DRIFT(drift.psi).toLowerCase()}. Below 0.1
          is stable, above 0.25 is a shift.
        </figcaption>
        <details className={styles.numbers}>
          <summary>Show the numbers</summary>
          <div className={styles.tableWrap} tabIndex={0} role="region" aria-label="Score drift: the numbers">
            <table className={styles.table}>
              <thead>
                <tr>
                  <th scope="col">Training scores up to</th>
                  <th scope="col">Training</th>
                  <th scope="col">Today</th>
                </tr>
              </thead>
              <tbody>
                {drift.bins.map((bin, i) => (
                  <tr key={i}>
                    <th scope="row" className="mono">
                      {bin.upper === null ? "the highest" : percent(bin.upper)}
                    </th>
                    <td className="mono">{(100 * bin.expected).toFixed(1)}%</td>
                    <td className="mono">{(100 * bin.actual).toFixed(1)}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      </figure>
    </section>
  );
}

function Retrain({ onDone }: { onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<Retrained | null>(null);
  const [problem, setProblem] = useState("");

  async function retrain() {
    setBusy(true);
    setProblem("");
    setResult(null);
    try {
      const { job_id } = await api<{ job_id: string }>("/admin/retrain", { method: "POST" });
      setResult(await waitForJob<Retrained>(job_id, RETRAIN_SECONDS));
      onDone();
    } catch (error) {
      setProblem((error as ApiError).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className={`panel ${styles.section} rise`} aria-labelledby="retrain-title" aria-busy={busy}>
      <div className={styles.sectionHead}>
        <div>
          <h2 id="retrain-title">Retrain the model</h2>
          <p className={styles.lede}>
            Trains a new model from the labelled records on the worker, then scores every parcel with it: about half a
            minute, and one new row per parcel in the prediction log. The same records give the same model version. The
            demo allows one retrain every 10 minutes.
          </p>
        </div>
        <button type="button" className="btn" onClick={retrain} disabled={busy}>
          {busy ? "Retraining…" : "Retrain"}
        </button>
      </div>
      {result && (
        <p role="status">
          Model <span className="mono">{result.model_version}</span>: PR-AUC {result.metrics.xgboost.pr_auc.toFixed(3)} on
          the gold set; {WHOLE.format(result.scored)} parcels scored.
        </p>
      )}
      {problem && (
        <p role="alert" className="error">
          <Icon name="alert" size={16} />
          {problem}
        </p>
      )}
    </section>
  );
}
