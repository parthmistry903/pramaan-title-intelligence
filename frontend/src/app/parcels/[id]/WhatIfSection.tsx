"use client";
// The dossier's what-if (FR-10): pick the documents the seller could obtain and read the parcel's risk, and for traders
// its bayana, as if they were done. The API lists the cures that apply and computes both sides, so this page repeats
// no rule. Nothing is saved.
import { useState } from "react";
import useSWR from "swr";
import { Icon } from "@/components/Icon";
import { RiskChip } from "@/components/SeverityChip";
import { api, type ApiError, type CureName, type Outlook, type Parcel, type Role, type WhatIf } from "@/lib/api";
import { count, FLAGS, inTen, percent, rupees } from "@/lib/format";
import styles from "./dossier.module.css";

export function WhatIfSection({ parcel, role }: { parcel: Parcel; role: Role }) {
  const [cures, setCures] = useState<CureName[]>([]);
  // One request per set of cures; SWR keeps each answer, so toggling back is instant, and shows the last one meanwhile
  const { data, error, isValidating, mutate } = useSWR<WhatIf, ApiError>(
    [`/parcels/${parcel.id}/whatif`, cures.join()],
    ([path]: [string]) => api<WhatIf>(path, { method: "POST", body: JSON.stringify({ cures }) }),
    { keepPreviousData: true },
  );

  function toggle(cure: CureName) {
    setCures((chosen) => (chosen.includes(cure) ? chosen.filter((c) => c !== cure) : [...chosen, cure].sort()));
  }

  return (
    <section
      id="whatif"
      className={`panel ${styles.section} rise`}
      aria-labelledby="whatif-title"
      aria-busy={isValidating}
    >
      <div>
        <h2 id="whatif-title">What if the seller cures it?</h2>
        <p className={styles.lede}>
          Pick the documents the seller could obtain. Pramaan scores the parcel again as if they were done
          {role === "ANALYST" ? "" : ", and prices the bayana again"}. Nothing is saved.
        </p>
      </div>
      {error ? (
        <div role="alert" className={styles.problem}>
          <p className="error">
            <Icon name="alert" size={16} />
            {error.message}
          </p>
          <button type="button" className="btn" onClick={() => mutate()}>
            Try again
          </button>
        </div>
      ) : !data ? (
        <div className={`skeleton ${styles.whatifSkeleton}`} />
      ) : data.before.tier === "UNCLEAR" ? (
        <p className={styles.clean}>
          Not simulated: the evidence is too thin to score this parcel, so an advocate judges it first.
        </p>
      ) : data.available.length === 0 ? (
        <p className={styles.clean}>
          {data.flags.length === 0
            ? "Nothing to cure: no flag on this parcel."
            : "No flag here can be cured with a document: broken links, flips, restricted land and short histories stay as they are."}
        </p>
      ) : (
        <>
          <fieldset className={styles.cures}>
            <legend className={styles.hint}>Cures that apply to this parcel</legend>
            {data.available.map((cure) => (
              <label key={cure.name} className={styles.cure}>
                <input type="checkbox" checked={cures.includes(cure.name)} onChange={() => toggle(cure.name)} />
                <span>
                  <strong>{cure.label}</strong>
                  <span className={styles.hint}>
                    Resolves: {cure.resolves.map((code) => FLAGS[code][0].toLowerCase()).join(", ")}
                  </span>
                </span>
              </label>
            ))}
          </fieldset>
          <Outcome data={data} cured={cures.length > 0} role={role} />
        </>
      )}
    </section>
  );
}

function Outcome({ data, cured, role }: { data: WhatIf; cured: boolean; role: Role }) {
  const { before, after } = data;
  const plain = role === "BUYER";
  const risk = (o: Outlook) => (plain ? inTen(o.probability!) : percent(o.probability!));
  const points = Math.round((after.probability! - before.probability!) * 100);
  const gain = after.premium_inr! - before.premium_inr!;
  return (
    <div className={styles.outcome} aria-live="polite">
      <p className={styles.kicker}>
        <RiskChip tier={before.tier} />
        {cured && (
          <>
            <Icon name="arrowRight" size={16} />
            <RiskChip tier={after.tier} />
          </>
        )}
        {!cured && <span className="muted">Pick a cure to see what it is worth.</span>}
      </p>
      <dl className={styles.facts}>
        <div>
          <dt>{plain ? "Parcels like this that end in a dispute" : "Chance of a dispute"}</dt>
          <dd>{cured ? `${risk(before)} → ${risk(after)}` : risk(before)}</dd>
          {cured && !plain && (
            <dd className={styles.sub}>
              {points === 0 ? "no change" : `${points > 0 ? "+" : "−"}${count(Math.abs(points), "point", "points")}`}
            </dd>
          )}
        </div>
        {role !== "ANALYST" && (
          <div>
            <dt>Bayana at the asking price, six months</dt>
            <dd className="mono">
              {cured ? `${rupees(before.premium_inr!)} → ${rupees(after.premium_inr!)}` : rupees(before.premium_inr!)}
            </dd>
            {cured && (
              <dd className={styles.sub}>{`${gain >= 0 ? "+" : "−"}${rupees(Math.abs(gain))}`} for the right to buy</dd>
            )}
          </div>
        )}
        <div>
          <dt>Longest cure still ahead</dt>
          <dd>
            {cured && after.cure_months !== before.cure_months
              ? `${before.cure_months} → ${count(after.cure_months, "month", "months")}`
              : count(after.cure_months, "month", "months")}
          </dd>
        </div>
      </dl>
      {cured && after.probability! > before.probability! && (
        <p className={styles.note}>
          The model scores this parcel a little higher without the flag. It learned from noisy records and is not forced
          to treat every flag as risk; an advocate weighs such parcels.
        </p>
      )}
    </div>
  );
}
