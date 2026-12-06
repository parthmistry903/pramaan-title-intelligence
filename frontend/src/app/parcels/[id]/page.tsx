"use client";
// Parcel dossier (FR-2–FR-4): reads top to bottom like an advocate's report: the parcel's record, its title chain,
// then the gaps between its records. Later phases add their sections in reading order: risk (P4), price and lock
// (P5), what-if (P6).
import Link from "next/link";
import { useParams } from "next/navigation";
import { ChainGraph } from "@/components/ChainGraph";
import { Icon } from "@/components/Icon";
import { SeverityChip } from "@/components/SeverityChip";
import { useApi, type Chain, type Flag, type FlagCode, type Gaps, type Parcel } from "@/lib/api";
import { rupees, sqm } from "@/lib/format";
import styles from "./dossier.module.css";

// Each flag in plain words, and how to read its value (ARCHITECTURE §9)
const FLAGS: Record<FlagCode, [title: string, value: (v: number) => string]> = {
  BROKEN_LINK: ["Broken link in the chain", (v) => count(v, "party differs", "parties differ")],
  EXCLUDED_HEIR: ["Legal heir left out", (v) => count(v, "heir", "heirs")],
  UNRELEASED_CHARGE: ["Sold while mortgaged", rupees],
  CIRCULAR_FLIP: ["Circular flip", (v) => `${v} years`],
  RAPID_FLIP: ["Rapid flip", (v) => count(v, "day", "days")],
  ACTIVE_CHARGE: ["Active loan", rupees],
  SHORT_HISTORY: ["Short history", (v) => `${v} years`],
  LIEN_MISMATCH: ["Loan missing from the EC", rupees],
  RESTRICTED_OVERLAP: ["Restricted land", (v) => `${v}% of the parcel`],
  MUTATION_LAG: ["Late mutation", (v) => `${v} months`],
  ROR_MISMATCH: ["RoR not updated", (v) => count(v, "holder differs", "holders differ")],
  AREA_VARIANCE: ["Area mismatch", (v) => `${v}%`],
};
const WORST_FIRST = { HIGH: 0, MEDIUM: 1, LOW: 2 };
const CHECKS = 6; // the evidence checks behind completeness (ARCHITECTURE §9)

export default function DossierPage() {
  const { id } = useParams<{ id: string }>();
  const parcel = useApi<Parcel>(`/parcels/${id}`);
  const chain = useApi<Chain>(`/parcels/${id}/chain`);
  const gaps = useApi<Gaps>(`/parcels/${id}/gaps`);
  const error = parcel.error ?? chain.error ?? gaps.error;

  if (error) {
    return (
      <main className={styles.page}>
        <Link href="/map" className={styles.back}>
          <Icon name="arrowLeft" size={16} />
          Map
        </Link>
        <div role="alert" className={`panel ${styles.problem}`}>
          <p className="error">
            <Icon name="alert" size={16} />
            {error.status === 404 ? "No parcel has this ID." : error.message}
          </p>
          <button type="button" className="btn" onClick={() => [parcel, chain, gaps].forEach((r) => r.mutate())}>
            Try again
          </button>
        </div>
      </main>
    );
  }

  if (!parcel.data || !chain.data || !gaps.data) {
    return (
      <main className={styles.page} aria-busy="true">
        <div className={`skeleton ${styles.titleSkeleton}`} />
        <div className={`skeleton ${styles.sectionSkeleton}`} />
        <div className={`skeleton ${styles.sectionSkeleton}`} />
      </main>
    );
  }

  const p = parcel.data;
  const flags = [...chain.data.flags, ...gaps.data.flags];
  return (
    <main className={styles.page}>
      <Link href={mapLink(p)} className={styles.back}>
        <Icon name="arrowLeft" size={16} />
        Show on map
      </Link>
      <header className={`${styles.header} rise`}>
        <p className={styles.kicker}>
          <SeverityChip severity={p.worst_severity} />
          {flags.length > 0 && <span className="muted">{count(flags.length, "flag", "flags")}</span>}
        </p>
        <h1>Survey {p.survey_no}</h1>
        <p className={styles.place}>
          {p.village} · {p.taluka} taluka · {p.district} district
        </p>
        <dl className={styles.facts}>
          <div>
            <dt>ULPIN</dt>
            <dd className="mono">{p.ulpin}</dd>
          </div>
          <div>
            <dt>Area on the RoR</dt>
            <dd>{sqm(p.recorded_area_sqm)}</dd>
          </div>
          <div>
            <dt>Area on the map</dt>
            <dd>{p.polygon_area_sqm ? sqm(p.polygon_area_sqm) : "No polygon"}</dd>
          </div>
          <div>
            <dt>Value</dt>
            <dd>{rupees(p.value_inr)}</dd>
          </div>
          <div>
            <dt>RoR holders</dt>
            <dd>{p.ror_holders.map((holder) => holder.name).join(", ") || "Not recorded"}</dd>
          </div>
          <div>
            <dt>CERSAI searched</dt>
            <dd>{p.cersai_checked ? "Yes" : "No"}</dd>
          </div>
          <div>
            <dt>Bundle hash (SHA-256)</dt>
            <dd className="mono" title={p.bundle_hash}>
              {p.bundle_hash.slice(0, 16)}…
            </dd>
          </div>
        </dl>
      </header>

      <section className={`panel ${styles.section} rise`} aria-labelledby="chain-title">
        <div>
          <h2 id="chain-title">Title chain</h2>
          <p className={styles.lede}>
            {count(chain.data.deeds.length, "deed", "deeds")}
            {chain.data.deeds.length > 0 && ` since ${chain.data.deeds[0].deed_date.slice(0, 4)}`}, oldest first. Hover
            or tap a deed or a loan to read its record.
          </p>
        </div>
        <ChainGraph key={p.id} chain={chain.data} flags={flags} />
        <FlagList flags={chain.data.flags} clean="Every chain rule passes." />
      </section>

      <section className={`panel ${styles.section} rise`} aria-labelledby="gaps-title">
        <div>
          <h2 id="gaps-title">Record gaps</h2>
          <p className={styles.lede}>The RoR, the deeds, the EC, CERSAI and the map, checked against each other.</p>
        </div>
        <Completeness gaps={gaps.data} />
        <FlagList flags={gaps.data.flags} clean="No gaps: the records agree with each other." />
      </section>
    </main>
  );
}

function FlagList({ flags, clean }: { flags: Flag[]; clean: string }) {
  if (flags.length === 0) return <p className={styles.clean}>{clean}</p>;
  const worstFirst = [...flags].sort((a, b) => WORST_FIRST[a.severity] - WORST_FIRST[b.severity]);
  return (
    <ul className={styles.flags}>
      {worstFirst.map((flag, i) => {
        const [title, value] = FLAGS[flag.code];
        return (
          <li key={i} className={styles.flag}>
            <p className={styles.flagHead}>
              <SeverityChip severity={flag.severity} />
              <strong>{title}</strong>
              <span className="mono muted">{value(flag.value)}</span>
            </p>
            <p>{flag.detail}</p>
            {flag.evidence_ids.length > 0 && (
              <p className={styles.evidence}>
                <span className="muted">Evidence</span>
                {flag.evidence_ids.map((record) => (
                  <span key={record} className="mono">
                    {record}
                  </span>
                ))}
              </p>
            )}
          </li>
        );
      })}
    </ul>
  );
}

function Completeness({ gaps }: { gaps: Gaps }) {
  const present = Math.round(gaps.completeness * CHECKS);
  return (
    <div className={styles.completeness}>
      <p>
        <strong>
          {present} of {CHECKS}
        </strong>{" "}
        evidence checks present{gaps.missing.length > 0 && `; missing: ${gaps.missing.join(", ")}`}.
      </p>
      <span className={styles.meter} aria-hidden="true">
        {Array.from({ length: CHECKS }, (_, i) => (
          <span key={i} data-on={i < present || undefined} />
        ))}
      </span>
    </div>
  );
}

/** The map, centred on the parcel (its polygon's vertex average) */
function mapLink(parcel: Parcel) {
  const ring = parcel.geometry?.coordinates[0].slice(0, -1); // the last vertex repeats the first
  if (!ring) return "/map";
  const [lon, lat] = [0, 1].map((k) => ring.reduce((sum, vertex) => sum + vertex[k], 0) / ring.length);
  return `/map#16.5/${lat.toFixed(5)}/${lon.toFixed(5)}`;
}

function count(n: number, one: string, many: string) {
  return `${n} ${n === 1 ? one : many}`;
}
