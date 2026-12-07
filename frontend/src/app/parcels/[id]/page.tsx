"use client";
// Parcel dossier (FR-2–FR-4, FR-6, FR-7, FR-10, FR-11): reads top to bottom like an advocate's report: the parcel's
// record, its dispute risk, its title chain, the gaps between its records, what curing them is worth, then the deal:
// price and lock the bayana (not for analysts, who do not trade). The evidence report prints all of it.
import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect } from "react";
import { ChainGraph } from "@/components/ChainGraph";
import { Icon } from "@/components/Icon";
import { RiskChip, SeverityChip } from "@/components/SeverityChip";
import { useApi, useMe, type Chain, type Flag, type Gaps, type Parcel } from "@/lib/api";
import { count, FLAGS, rupees, sqm } from "@/lib/format";
import styles from "./dossier.module.css";
import { PriceSection } from "./PriceSection";
import { Evidence, RiskSection } from "./RiskSection";
import { WhatIfSection } from "./WhatIfSection";

const WORST_FIRST = { HIGH: 0, MEDIUM: 1, LOW: 2 };
const CHECKS = 6; // the evidence checks behind completeness (ARCHITECTURE §9)

export default function DossierPage() {
  const { id } = useParams<{ id: string }>();
  const parcel = useApi<Parcel>(`/parcels/${id}`);
  const chain = useApi<Chain>(`/parcels/${id}/chain`);
  const gaps = useApi<Gaps>(`/parcels/${id}/gaps`);
  const { data: user } = useMe();
  const error = parcel.error ?? chain.error ?? gaps.error;
  const ready = Boolean(parcel.data && chain.data && gaps.data && user);

  // A link to a section (/parcels/12#whatif, from the guided demo) arrives before the sections exist; go there once
  // they do
  useEffect(() => {
    if (ready && window.location.hash) document.getElementById(window.location.hash.slice(1))?.scrollIntoView();
  }, [ready]);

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

  if (!ready || !parcel.data || !chain.data || !gaps.data || !user) {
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
      <nav className={styles.topLinks} aria-label="Parcel">
        <Link href={mapLink(p)} className={styles.back}>
          <Icon name="arrowLeft" size={16} />
          Show on map
        </Link>
        <Link href={`/parcels/${p.id}/report`} className={styles.back}>
          Evidence report
          <Icon name="arrowRight" size={16} />
        </Link>
      </nav>
      <header className={`${styles.header} rise`}>
        <p className={styles.kicker}>
          <RiskChip tier={p.risk_tier} />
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

      <RiskSection parcel={p} gaps={gaps.data} flags={flags} role={user.role} onScored={() => parcel.mutate()} />

      <section id="chain" className={`panel ${styles.section} rise`} aria-labelledby="chain-title">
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

      <section id="gaps" className={`panel ${styles.section} rise`} aria-labelledby="gaps-title">
        <div>
          <h2 id="gaps-title">Record gaps</h2>
          <p className={styles.lede}>The RoR, the deeds, the EC, CERSAI and the map, checked against each other.</p>
        </div>
        <Completeness gaps={gaps.data} />
        <FlagList flags={gaps.data.flags} clean="No gaps: the records agree with each other." />
      </section>

      <WhatIfSection key={`whatif-${p.id}`} parcel={p} role={user.role} />

      {user.role !== "ANALYST" && <PriceSection key={p.id} parcel={p} />}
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
            <Evidence ids={flag.evidence_ids} />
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
