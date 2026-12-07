"use client";
// The dossier's risk section (FR-6, NFR-13). Analysts see the calibrated probability, its tier and the TreeSHAP reasons
// with their evidence, and can re-score on the worker; buyers read the same score in plain words, with a clear cue to
// bring in an advocate when the title is high-risk or cannot be scored.
import { useState } from "react";
import { Icon } from "@/components/Icon";
import { RiskChip } from "@/components/SeverityChip";
import { api, waitForJob, type Flag, type Gaps, type Parcel, type Reason, type Role, type Score } from "@/lib/api";
import { moment, percent } from "@/lib/format";
import styles from "./dossier.module.css";

type Props = { parcel: Parcel; gaps: Gaps; flags: Flag[]; role: Role; onScored: () => Promise<unknown> };

export function RiskSection({ parcel, gaps, flags, role, onScored }: Props) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const risk = parcel.risk;
  const plain = role === "BUYER";

  async function score() {
    setBusy(true);
    setProblem("");
    try {
      const { job_id } = await api<{ job_id: string }>(`/parcels/${parcel.id}/score`, { method: "POST" });
      await waitForJob(job_id);
      await onScored();
    } catch (error) {
      setProblem((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className={`panel ${styles.section} rise`} aria-labelledby="risk-title" aria-busy={busy}>
      <div className={styles.sectionHead}>
        <div>
          <h2 id="risk-title">Dispute risk</h2>
          <p className={styles.lede}>
            {plain
              ? "How likely this title is to end in a dispute, and why."
              : "The calibrated chance of a dispute, and the facts that moved it most (TreeSHAP)."}
          </p>
        </div>
        {(role === "ANALYST" || role === "ADMIN") && (
          <button type="button" className="btn" onClick={score} disabled={busy}>
            {busy ? "Scoring…" : risk ? "Re-score" : "Score now"}
          </button>
        )}
      </div>
      {problem && (
        <p role="alert" className="error">
          <Icon name="alert" size={16} />
          {problem}
        </p>
      )}
      {!risk ? (
        <p className={styles.clean}>Not scored yet.</p>
      ) : plain ? (
        <PlainView risk={risk} gaps={gaps} flags={flags} ulpin={parcel.ulpin} />
      ) : (
        <AnalystView risk={risk} gaps={gaps} />
      )}
    </section>
  );
}

function AnalystView({ risk, gaps }: { risk: Score; gaps: Gaps }) {
  const largest = Math.max(...risk.reasons.map((reason) => Math.abs(reason.contribution)));
  return (
    <>
      {risk.probability === null ? (
        <Unclear missing={gaps.missing} />
      ) : (
        <>
          <div className={styles.verdict}>
            <p className={styles.figure}>{percent(risk.probability)}</p>
            <div className={styles.verdictText}>
              <RiskChip tier={risk.tier} />
              <p className="muted">chance of a dispute · low under 15%, high from 40%</p>
            </div>
          </div>
          <ul className={styles.reasons} aria-label="The facts that moved the score most">
            {risk.reasons.map((reason) => (
              <li key={reason.feature} className={styles.reason}>
                <div>
                  <p>{reason.text}</p>
                  <Evidence ids={reason.evidence_ids} />
                </div>
                <Bar value={reason.contribution} largest={largest} />
                <span className={`mono ${styles.push}`}>{signed(reason.contribution)}</span>
              </li>
            ))}
          </ul>
        </>
      )}
      <p className={styles.note}>
        {risk.probability !== null &&
          "Each bar is a fact's push on the log-odds of a dispute, measured from the average parcel. "}
        Model <span className="mono">{risk.model_version}</span>, scored {moment(risk.created_at)} from records with
        hash <span className="mono">{risk.input_hash.slice(0, 12)}…</span>
      </p>
    </>
  );
}

function PlainView({ risk, gaps, flags, ulpin }: { risk: Score; gaps: Gaps; flags: Flag[]; ulpin: string }) {
  const records = [...new Set([ulpin, ...flags.flatMap((flag) => flag.evidence_ids)])];
  const raises = risk.reasons.filter((reason) => reason.contribution > 0);
  const lowers = risk.reasons.filter((reason) => reason.contribution < 0);
  return (
    <>
      {risk.probability === null ? (
        <Unclear missing={gaps.missing} />
      ) : (
        <>
          <div className={styles.verdict}>
            <RiskChip tier={risk.tier} />
            <p className={styles.plain}>{inTen(risk.probability)}</p>
          </div>
          <div className={styles.sides}>
            <Side title="What raises the risk" reasons={raises} className={styles.raises} />
            <Side title="What lowers it" reasons={lowers} className={styles.lowers} />
          </div>
        </>
      )}
      {(risk.tier === "HIGH" || risk.tier === "UNCLEAR") && (
        <div className={styles.escalate}>
          <Icon name="alert" />
          <div>
            <h3>Escalate to an advocate</h3>
            <p>
              {risk.tier === "HIGH"
                ? "This title shows serious problems."
                : "The records leave too much out to judge this title."}{" "}
              Before you pay any bayana, ask an enrolled advocate to check it. Show them these records:
            </p>
            <Evidence ids={records} label="Records" />
          </div>
        </div>
      )}
    </>
  );
}

function Unclear({ missing }: { missing: string[] }) {
  return (
    <div className={styles.verdict}>
      <RiskChip tier="UNCLEAR" />
      <p className={styles.plain}>
        <strong>Escalate:</strong> too little evidence to score this parcel. Missing: {missing.join(", ")}.
      </p>
    </div>
  );
}

function Side({ title, reasons, className }: { title: string; reasons: Reason[]; className: string }) {
  return (
    <div className={`${styles.side} ${className}`}>
      <h3>{title}</h3>
      {reasons.length === 0 ? (
        <p className="muted">Nothing stands out.</p>
      ) : (
        <ul>
          {reasons.map((reason) => (
            <li key={reason.feature}>
              <p>{reason.text}</p>
              <Evidence ids={reason.evidence_ids} />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** A diverging bar from a zero line in the middle: right and orange raises the risk, left and green lowers it */
function Bar({ value, largest }: { value: number; largest: number }) {
  return (
    <span className={styles.track} role="img" aria-label={value > 0 ? "Raises the risk" : "Lowers the risk"}>
      <span
        className={value > 0 ? styles.raise : styles.lower}
        style={{ width: `${(Math.abs(value) / largest) * 50}%` }}
      />
    </span>
  );
}

/** The records that prove a statement: registration numbers, charge references, zone IDs, the ULPIN */
export function Evidence({ ids, label = "Evidence" }: { ids: string[]; label?: string }) {
  if (ids.length === 0) return null;
  return (
    <p className={styles.evidence}>
      <span className="muted">{label}</span>
      {ids.map((record) => (
        <span key={record} className="mono">
          {record}
        </span>
      ))}
    </p>
  );
}

/** A probability as a natural frequency, which people read more reliably than a percentage */
function inTen(p: number) {
  const n = Math.round(p * 10);
  if (n === 0) return "Fewer than 1 in 10 parcels with records like these end in a dispute.";
  if (n === 10) return "Nearly every parcel with records like these ends in a dispute.";
  return `About ${n} in 10 parcels with records like these end in a dispute.`;
}

function signed(contribution: number) {
  return `${contribution > 0 ? "+" : "−"}${Math.abs(contribution).toFixed(2)}`;
}
