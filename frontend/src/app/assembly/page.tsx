"use client";
// Assembly (FR-9): do the parcels picked on the map form one contiguous site, which of them could hold it up, and what an
// option on the whole site is worth. The address lists the parcels (/assembly?ids=12,13,14), so taking one out is a new
// check: take out a middle parcel and the site breaks in two.
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState, type CSSProperties, type FormEvent } from "react";
import useSWR from "swr";
import { Icon } from "@/components/Icon";
import { ExpirySelect } from "@/components/RecordedTerms";
import { RiskChip } from "@/components/SeverityChip";
import { api, waitForJob, type ApiError, type Assembly, type BasketQuote, type HoldoutReason } from "@/lib/api";
import { count, day, isoDay, percent, rupees, sqm } from "@/lib/format";
import { RECORDED, SNAPSHOT } from "@/lib/snapshot";
import styles from "./assembly.module.css";

const REASON: Record<HoldoutReason, string> = {
  SPLITS_SITE: "Splits the site",
  HIGH_RISK: "High-risk title",
  UNSCORED: "No risk score",
};
const FILL: Record<string, string> = {
  HIGH: "var(--risk-high)",
  MEDIUM: "var(--risk-medium)",
  LOW: "var(--risk-low)",
  UNCLEAR: "var(--risk-unclear)",
};
const MONTHS = 6; // an option's default life, as on the dossier (ARCHITECTURE §9)

// Next.js asks for a Suspense boundary around useSearchParams (see the Options page)
export default function AssemblyPage() {
  return (
    <Suspense fallback={<Loading />}>
      <Site />
    </Suspense>
  );
}

function Loading() {
  return (
    <main className={styles.page} aria-busy="true">
      <div className={`skeleton ${styles.titleSkeleton}`} />
      <div className={`skeleton ${styles.panelSkeleton}`} />
    </main>
  );
}

function Site() {
  const router = useRouter();
  const ids = (useSearchParams().get("ids") ?? "").split(",").map(Number).filter(Boolean);
  const { data, error, mutate } = useSWR<Assembly, ApiError>(
    ids.length >= 2 ? ["/assembly/check", ids.join()] : null,
    ([path]: [string]) => api<Assembly>(path, { method: "POST", body: JSON.stringify({ parcel_ids: ids }) }),
    { keepPreviousData: true },
  );

  function remove(id: number) {
    router.replace(`/assembly?ids=${ids.filter((other) => other !== id).join(",")}`);
  }

  return (
    <main className={styles.page}>
      <header className={`${styles.header} rise`}>
        <h1>Assembly</h1>
        <p className={styles.lede}>
          Do the parcels you picked form one site, which of them could hold it up, and what is an option on the whole site
          worth? Virtual money only.
        </p>
      </header>
      {ids.length < 2 ? (
        <section className={`panel ${styles.empty} rise`}>
          <h2>Pick two or more adjoining parcels</h2>
          <p className="muted">
            On the map, shift-click parcels or use Add to selection in a parcel&rsquo;s summary, then Check assembly.
          </p>
          <Link href="/map" className="btn">
            Open the map
            <Icon name="arrowRight" size={16} />
          </Link>
          {SNAPSHOT && RECORDED.site.length > 0 && (
            <Link href={`/assembly?ids=${RECORDED.site.join(",")}`} className="btn btn-primary">
              Open the recorded site: five parcels in Jejuri
              <Icon name="arrowRight" size={16} />
            </Link>
          )}
        </section>
      ) : error ? (
        <div role="alert" className={`panel ${styles.problem}`}>
          <p className="error">
            <Icon name="alert" size={16} />
            {error.status === 403 ? "Assembly is for developers and admins." : error.message}
          </p>
          {error.status !== 403 && (
            <button type="button" className="btn" onClick={() => mutate()}>
              Try again
            </button>
          )}
        </div>
      ) : !data ? (
        <div className={`skeleton ${styles.panelSkeleton}`} aria-busy="true" />
      ) : (
        <>
          <Verdict site={data} />
          <Parcels site={data} onRemove={ids.length > 2 ? remove : null} />
          <Quote key={ids.join()} site={data} />
        </>
      )}
    </main>
  );
}

function Verdict({ site }: { site: Assembly }) {
  const holdouts = site.parcels.filter((parcel) => parcel.holdout.length > 0).length;
  return (
    <section className={`panel hero ${styles.verdict} rise`} aria-labelledby="verdict-title">
      <div className={styles.verdictText}>
        <p className={styles.kicker}>{count(site.parcels.length, "parcel", "parcels")}</p>
        <h2 id="verdict-title" className={styles.figure}>
          {site.contiguous ? "One site" : `${site.pieces.length} separate pieces`}
        </h2>
        <p>
          {site.contiguous
            ? "Every parcel shares a boundary with the rest: they can be built on as one site."
            : "Some parcels share no boundary with the rest. Add the parcels between them, or price each piece on its own."}
        </p>
        <dl className={styles.facts}>
          <div>
            <dt>Combined area</dt>
            <dd>{sqm(site.area_sqm)}</dd>
          </div>
          <div>
            <dt>Combined value</dt>
            <dd>{rupees(site.value_inr)}</dd>
          </div>
          <div>
            <dt>Holdouts</dt>
            <dd>{holdouts === 0 ? "None" : count(holdouts, "parcel", "parcels")}</dd>
          </div>
        </dl>
      </div>
      <SiteMap site={site} />
    </section>
  );
}

/** The parcels drawn to scale, coloured by risk tier like the map; holdouts outlined in the text colour, dashed */
function SiteMap({ site }: { site: Assembly }) {
  const rings = site.parcels.map((parcel) => parcel.geometry.coordinates[0]);
  const points = rings.flat();
  const lats = points.map(([, lat]) => lat);
  const k = Math.cos((((Math.min(...lats) + Math.max(...lats)) / 2) * Math.PI) / 180); // a degree of longitude is shorter
  const xs = points.map(([lon]) => lon * k);
  const [left, right, bottom, top] = [Math.min(...xs), Math.max(...xs), Math.min(...lats), Math.max(...lats)];
  const scale = 300 / Math.max(right - left, top - bottom);
  const pad = 12;
  const width = (right - left) * scale + 2 * pad;
  const height = (top - bottom) * scale + 2 * pad;
  const at = ([lon, lat]: number[]) => [(lon * k - left) * scale + pad, (top - lat) * scale + pad]; // north up
  const label = `Map of the ${count(site.parcels.length, "parcel", "parcels")}: ${
    site.contiguous ? "one site" : `${site.pieces.length} separate pieces`
  }`;
  // Holdouts last, so no neighbour's edge is drawn over their dashed outline
  const drawn = [...site.parcels].sort((a, b) => Number(a.holdout.length > 0) - Number(b.holdout.length > 0));
  return (
    <svg viewBox={`0 0 ${width} ${height}`} className={styles.siteMap} role="img" aria-label={label}>
      {drawn.map((parcel) => {
        const corners = parcel.geometry.coordinates[0].slice(0, -1).map(at); // the last vertex repeats the first
        const [cx, cy] = [0, 1].map((n) => corners.reduce((sum, c) => sum + c[n], 0) / corners.length);
        return (
          <g key={parcel.id} className={parcel.holdout.length ? styles.holdout : undefined}>
            <path
              d={`M${corners.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join("L")}Z`}
              style={{ "--fill": parcel.risk_tier ? FILL[parcel.risk_tier] : "transparent" } as CSSProperties}
            />
            <text x={cx} y={cy}>
              {parcel.survey_no}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

function Parcels({ site, onRemove }: { site: Assembly; onRemove: ((id: number) => void) | null }) {
  return (
    <section className={`panel ${styles.section} rise`} aria-labelledby="parcels-title">
      <div>
        <h2 id="parcels-title">Parcels and holdouts</h2>
        <p className={styles.lede}>
          A holdout can stop the assembly: its removal splits the site, its title is high-risk, or the model could not
          score it and an advocate must judge it.
        </p>
      </div>
      <ul className={styles.list}>
        {site.parcels.map((parcel) => (
          <li key={parcel.id} className={styles.item}>
            <div className={styles.itemHead}>
              <Link href={`/parcels/${parcel.id}`}>
                <strong>
                  Survey {parcel.survey_no}, {parcel.village}
                </strong>
              </Link>
              <RiskChip tier={parcel.risk_tier} />
            </div>
            <p className="muted">
              {sqm(parcel.area_sqm)} · {rupees(parcel.value_inr)}
              {parcel.risk_probability !== null && ` · ${percent(parcel.risk_probability)} chance of a dispute`}
            </p>
            {parcel.holdout.length > 0 && (
              <p className={styles.reasons}>
                <span className="muted">Holdout</span>
                {parcel.holdout.map((reason) => (
                  <span key={reason} className="badge">
                    {REASON[reason]}
                  </span>
                ))}
              </p>
            )}
            {onRemove && (
              <button
                type="button"
                className={`btn ${styles.remove}`}
                aria-label={`Take out survey ${parcel.survey_no}`}
                onClick={() => onRemove(parcel.id)}
              >
                Take out
              </button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

function Quote({ site }: { site: Assembly }) {
  const [share, setShare] = useState(80);
  const [expiry, setExpiry] = useState(() => (SNAPSHOT ? RECORDED.terms[1].expiry : isoDay(MONTHS, 0)));
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const [quote, setQuote] = useState<BasketQuote | null>(null);
  const unscored = site.parcels.filter((parcel) => parcel.risk_probability === null);

  async function price(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setProblem("");
    try {
      const body = JSON.stringify({
        parcel_ids: site.parcels.map((parcel) => parcel.id),
        target_share: share / 100,
        expiry_date: expiry,
      });
      const { job_id } = await api<{ job_id: string }>("/assembly/quote", { method: "POST", body });
      setQuote(await waitForJob<BasketQuote>(job_id));
    } catch (error) {
      setProblem((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className={`panel ${styles.section} rise`} aria-labelledby="quote-title" aria-busy={busy}>
      <div>
        <h2 id="quote-title">Price the site</h2>
        <p className={styles.lede}>
          One option on the whole site: the right to buy every parcel whose title clears, each at its value, if together
          they cover the share of the site you need. Monte Carlo draws each title&rsquo;s chance of clearing from its risk.
        </p>
      </div>
      {!site.contiguous || unscored.length > 0 ? (
        <p className={styles.clean}>
          {!site.contiguous
            ? "Not priced: price the site once it is one piece."
            : `Not priced: take out ${unscored.map((parcel) => `survey ${parcel.survey_no}`).join(", ")}, which the model could not score.`}
        </p>
      ) : (
        <>
          <form className={styles.form} onSubmit={price}>
            <div className="field">
              <label htmlFor="share">Share of the site that must clear: {share}%</label>
              <input
                id="share"
                className={styles.slider}
                type="range"
                min={50}
                max={100}
                step={5}
                value={share}
                onChange={(event) => setShare(Number(event.target.value))}
              />
            </div>
            <div className="field">
              <label htmlFor="site-expiry">Last day to buy</label>
              {SNAPSHOT ? (
                <ExpirySelect id="site-expiry" value={expiry} onChange={setExpiry} />
              ) : (
                <input
                  id="site-expiry"
                  className="input"
                  type="date"
                  required
                  min={isoDay(0, 1)}
                  max={isoDay(0, 730)}
                  value={expiry}
                  onChange={(event) => setExpiry(event.target.value)}
                />
              )}
            </div>
            <button type="submit" className="btn btn-primary" disabled={busy}>
              {busy ? "Pricing…" : quote ? "Price again" : "Price the site"}
            </button>
          </form>
          {problem && (
            <p role="alert" className="error">
              <Icon name="alert" size={16} />
              {problem}
            </p>
          )}
          {quote && (
            <div className={styles.quote}>
              <p className={styles.figure}>{rupees(quote.premium_inr)}</p>
              <p>
                for the right to buy the parcels whose titles clear at {rupees(quote.value_inr)} for the whole site,
                until {day(quote.expiry_date)}, if they cover at least {percent(quote.target_share)} of its area.
              </p>
              <dl className={styles.facts}>
                <div>
                  <dt>Chance the assembly closes</dt>
                  <dd>{percent(quote.close_probability)}</dd>
                </div>
                <div>
                  <dt>Monte Carlo</dt>
                  <dd>{new Intl.NumberFormat("en-IN").format(quote.paths)} paths</dd>
                </div>
              </dl>
            </div>
          )}
        </>
      )}
    </section>
  );
}
