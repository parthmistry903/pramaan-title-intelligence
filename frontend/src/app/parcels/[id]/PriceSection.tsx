"use client";
// The dossier's "Price & lock" section (FR-7, FR-8). Buyers, developers and admins price the parcel's bayana on the
// worker: the lattice price (the premium) beside its Monte Carlo check and the static-DCF baseline, with the sentence
// that explains it. Then they issue an option from the quote; its bayana is paid into escrow on the Options page.
import Link from "next/link";
import { type FormEvent, useState } from "react";
import { mutate } from "swr";
import { Icon } from "@/components/Icon";
import { ExpirySelect, StrikeSelect } from "@/components/RecordedTerms";
import { api, waitForJob, type OptionDetail, type Parcel, type Quote } from "@/lib/api";
import { day, FLAGS, isoDay, percent, rupees, rupeesShort } from "@/lib/format";
import { RECORDED, SNAPSHOT } from "@/lib/snapshot";
import styles from "./dossier.module.css";

const MONTHS = 6; // an option's default life (ARCHITECTURE §9)
const NEGLIGIBLE = 0.001; // a bayana under 0.1% of the strike locks nothing real, so the API will not issue it
const WHOLE = new Intl.NumberFormat("en-IN");

export function PriceSection({ parcel }: { parcel: Parcel }) {
  const value = Number(parcel.value_inr);
  const [strike, setStrike] = useState(String(Math.round(value)));
  const [expiry, setExpiry] = useState(() => (SNAPSHOT ? RECORDED.terms[1].expiry : isoDay(MONTHS, 0)));
  const [busy, setBusy] = useState("");
  const [problem, setProblem] = useState("");
  const [quote, setQuote] = useState<{ id: string; price: Quote } | null>(null);
  const [issued, setIssued] = useState<OptionDetail | null>(null);

  async function price(event: FormEvent) {
    event.preventDefault();
    setBusy("Pricing…");
    setProblem("");
    setIssued(null);
    try {
      const body = JSON.stringify({ parcel_id: parcel.id, strike_inr: strike, expiry_date: expiry });
      const { job_id } = await api<{ job_id: string }>("/options/quote", { method: "POST", body });
      setQuote({ id: job_id, price: await waitForJob<Quote>(job_id) });
    } catch (error) {
      setProblem((error as Error).message);
    } finally {
      setBusy("");
    }
  }

  async function issue(quoteId: string) {
    setBusy("Issuing…");
    setProblem("");
    try {
      // One key per quote: a retried click gets the first option back instead of a second one (NFR-4)
      const headers = { "Idempotency-Key": `issue-${quoteId}` };
      const body = JSON.stringify({ quote_id: quoteId });
      setIssued(await api<OptionDetail>("/options", { method: "POST", headers, body }));
      setQuote(null);
      // The wallet SWR may hold from another page is now out of date: refetch it, even if it was read a moment ago
      void mutate("/options");
    } catch (error) {
      setProblem((error as Error).message);
    } finally {
      setBusy("");
    }
  }

  return (
    <section id="price" className={`panel ${styles.section} rise`} aria-labelledby="price-title" aria-busy={busy !== ""}>
      <div>
        <h2 id="price-title">Price &amp; lock</h2>
        <p className={styles.lede}>
          The bayana buys the right to purchase this parcel at an agreed price until a date: a call option, priced from
          its risk and the time its flags take to cure. Virtual money only.
        </p>
      </div>
      {parcel.risk_tier === null || parcel.risk_tier === "UNCLEAR" ? (
        <p className={styles.clean}>
          {parcel.risk_tier === null
            ? "Not priced: a price needs the parcel's risk score."
            : "Not priced: the evidence is too thin to put a number on this title. Escalate to an advocate first."}
        </p>
      ) : (
        <>
          <form className={styles.priceForm} onSubmit={price}>
            <div className="field">
              <label htmlFor="strike">Strike: the agreed price (₹)</label>
              {SNAPSHOT ? (
                <StrikeSelect id="strike" value={strike} onChange={setStrike} worth={value} />
              ) : (
                <input
                  id="strike"
                  className="input mono"
                  type="number"
                  inputMode="numeric"
                  required
                  step={1}
                  min={Math.ceil(value / 2)}
                  max={Math.floor(value * 2)}
                  value={strike}
                  onChange={(event) => setStrike(event.target.value)}
                />
              )}
              <p className={styles.hint}>
                {SNAPSHOT
                  ? "The strikes this snapshot priced; live, any from half to twice the value"
                  : `${rupees(strike || 0)} · from half to twice the ${rupeesShort(value)} value`}
              </p>
            </div>
            <div className="field">
              <label htmlFor="expiry">Last day to buy</label>
              {SNAPSHOT ? (
                <ExpirySelect id="expiry" value={expiry} onChange={setExpiry} />
              ) : (
                <input
                  id="expiry"
                  className="input"
                  type="date"
                  required
                  min={isoDay(0, 1)}
                  max={isoDay(0, 730)}
                  value={expiry}
                  onChange={(event) => setExpiry(event.target.value)}
                />
              )}
              <p className={styles.hint}>Up to two years away</p>
            </div>
            <button type="submit" className="btn" disabled={busy !== ""}>
              {busy === "Pricing…" ? busy : quote ? "Price again" : "Get a price"}
            </button>
          </form>
          {problem && (
            <p role="alert" className="error">
              <Icon name="alert" size={16} />
              {problem}
            </p>
          )}
          {quote && <QuoteView price={quote.price} busy={busy} onIssue={() => issue(quote.id)} />}
          {issued && (
            <div className={styles.issued} role="status">
              <p>
                <strong>Option #{issued.id} issued.</strong> Pay its {rupees(issued.premium_inr)} bayana into escrow on
                the Options page, then run the deal from there.
              </p>
              <Link href={`/options?id=${issued.id}`} className="btn btn-primary">
                Open Options
                <Icon name="arrowRight" size={16} />
              </Link>
            </div>
          )}
        </>
      )}
    </section>
  );
}

function QuoteView({ price, busy, onIssue }: { price: Quote; busy: string; onIssue: () => void }) {
  const strike = Number(price.strike_inr);
  const negligible = price.lattice_inr < NEGLIGIBLE * strike;
  const gap = Math.abs(price.monte_carlo_inr - price.lattice_inr);
  const cure = price.cure_flag
    ? ` and a ${price.cure_months}-month cure (${FLAGS[price.cure_flag][0].toLowerCase()})`
    : "";
  return (
    <div className={styles.quote}>
      <div className={styles.verdict}>
        <p className={styles.figure}>{rupees(price.lattice_inr)}</p>
        <p className={styles.verdictText}>
          bayana for the right to buy at {rupees(strike)} until {day(price.expiry_date)}
        </p>
      </div>
      <dl className={styles.facts}>
        <div>
          <dt>Lattice · CRR, {WHOLE.format(price.steps)} steps</dt>
          <dd className="mono">{rupees(price.lattice_inr)}</dd>
          <dd className={styles.sub}>the premium</dd>
        </div>
        <div>
          <dt>Monte Carlo · {WHOLE.format(price.paths)} paths</dt>
          <dd className="mono">{rupees(price.monte_carlo_inr)}</dd>
          <dd className={styles.sub}>± {rupees(price.monte_carlo_stderr_inr)} sampling error</dd>
        </div>
        <div>
          <dt>Static DCF · the baseline</dt>
          <dd className="mono">{rupees(price.static_dcf_inr)}</dd>
          <dd className={styles.sub}>blind to risk, cure time and waiting</dd>
        </div>
      </dl>
      <p>
        With a {percent(price.risk_probability)} dispute risk, a {percent(price.lgd)} loss if the title fails{cure}, the{" "}
        {rupeesShort(price.value_inr)} parcel is worth {rupeesShort(price.spot_inr)} today. That value moves{" "}
        {percent(price.volatility)} a year; money earns {percent(price.rate)}.
      </p>
      <p className={styles.note}>
        {negligible
          ? `Both methods put this option at almost nothing; they differ by ${rupees(gap)}.`
          : `Monte Carlo agrees with the lattice within ${((100 * gap) / price.lattice_inr).toFixed(1)}%.`}{" "}
        Model <span className="mono">{price.model_version}</span>, priced {day(price.quoted_at.slice(0, 10))}.
      </p>
      {negligible || price.lattice_inr >= strike ? (
        <p className={styles.clean}>
          {negligible
            ? "At this strike the option is worth almost nothing: try a lower strike to lock a real price."
            : "At this strike the bayana would exceed the price itself: try a higher strike."}
        </p>
      ) : (
        <button type="button" className={`btn btn-primary ${styles.issue}`} onClick={onIssue} disabled={busy !== ""}>
          {busy === "Issuing…" ? busy : `Issue the option for ${rupees(price.lattice_inr)}`}
        </button>
      )}
    </div>
  );
}
