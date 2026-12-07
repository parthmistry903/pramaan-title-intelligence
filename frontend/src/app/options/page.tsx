"use client";
// Options (FR-8): the virtual wallet, the bayana options the user holds and, for the chosen one, its lifecycle, the moves
// its holder may make today (the API lists them, so an illegal one is never offered) and its double-entry ledger.
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { Icon } from "@/components/Icon";
import { api, useApi, type ApiError, type OptionDetail, type OptionState, type Quote, type Wallet } from "@/lib/api";
import { day, moment, rupees } from "@/lib/format";
import styles from "./options.module.css";

const STATE: Record<OptionState, string> = {
  ISSUED: "Issued",
  ESCROW_LOCKED: "Bayana in escrow",
  CURE_PENDING: "Cure pending",
  EXERCISED: "Exercised",
  REFUNDED: "Refunded",
  EXPIRED: "Expired",
};
// The road still ahead of each live state; cures and exits are offered as moves, not drawn as steps
const AHEAD: Partial<Record<OptionState, OptionState[]>> = {
  ISSUED: ["ESCROW_LOCKED", "EXERCISED"],
  ESCROW_LOCKED: ["EXERCISED"],
  CURE_PENDING: ["EXERCISED"],
};
const FORWARD: OptionState[] = ["ESCROW_LOCKED", "EXERCISED"]; // the deal's main moves get the primary button

// The address names the option on screen (?id=12, which the dossier links to). Next.js asks for a Suspense boundary
// around useSearchParams, so the page still builds if it is ever prerendered (the theme cookie keeps it dynamic now)
export default function OptionsPage() {
  return (
    <Suspense fallback={<Loading />}>
      <Options />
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

function Options() {
  const wallet = useApi<Wallet>("/options");
  const chosen = Number(useSearchParams().get("id"));

  if (wallet.error) {
    return (
      <main className={styles.page}>
        <div role="alert" className={`panel ${styles.problem}`}>
          <p className="error">
            <Icon name="alert" size={16} />
            {wallet.error.status === 403 ? "Options are for buyers, developers and admins." : wallet.error.message}
          </p>
          {wallet.error.status !== 403 && (
            <button type="button" className="btn" onClick={() => wallet.mutate()}>
              Try again
            </button>
          )}
        </div>
      </main>
    );
  }

  if (!wallet.data) return <Loading />;

  const options = wallet.data.options;
  const selected = options.find((option) => option.id === chosen) ?? options[0];
  return (
    <main className={styles.page}>
      <header className={`${styles.header} rise`}>
        <h1>Options</h1>
        <p className={styles.lede}>
          The bayana options you hold, and the escrow that settles each deal. Virtual money only: nothing real moves.
        </p>
      </header>

      <section className={`panel hero ${styles.wallet} rise`} aria-labelledby="wallet-title">
        <h2 id="wallet-title">Wallet balance</h2>
        <p className={styles.figure}>{rupees(wallet.data.balance_inr)}</p>
        <p className="muted">
          Virtual funds from the demo faucet. A bayana moves into escrow when you pay it, and on to the seller only when
          the deal closes.
        </p>
      </section>

      {!selected ? (
        <section className={`panel ${styles.empty} rise`}>
          <h2>No options yet</h2>
          <p className="muted">
            Open a parcel&rsquo;s dossier, price its bayana under Price &amp; lock, then issue it.
          </p>
          <Link href="/map" className="btn">
            Find a parcel on the map
            <Icon name="arrowRight" size={16} />
          </Link>
        </section>
      ) : (
        <div className={styles.layout}>
          <nav aria-label="Your options" className="rise">
            <ul className={styles.list}>
              {options.map((option) => (
                <li key={option.id}>
                  <button
                    type="button"
                    className={styles.item}
                    aria-pressed={option.id === selected.id}
                    onClick={() => history.replaceState(null, "", `?id=${option.id}`)} // Next keeps it in sync
                  >
                    <span className={styles.itemHead}>
                      <strong>
                        Survey {option.quote.survey_no}, {option.quote.village}
                      </strong>
                      <span className="badge">{STATE[option.state]}</span>
                    </span>
                    <span className="muted">
                      Bayana {rupees(option.premium_inr)} · price {rupees(option.strike_inr)}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </nav>
          <OptionPanel key={selected.id} id={selected.id} onMoved={() => wallet.mutate()} />
        </div>
      )}
    </main>
  );
}

function OptionPanel({ id, onMoved }: { id: number; onMoved: () => void }) {
  const detail = useApi<OptionDetail>(`/options/${id}`);
  const [busy, setBusy] = useState<OptionState | null>(null);
  const [problem, setProblem] = useState("");

  if (detail.error) {
    return (
      <div role="alert" className={`panel ${styles.problem}`}>
        <p className="error">
          <Icon name="alert" size={16} />
          {detail.error.message}
        </p>
        <button type="button" className="btn" onClick={() => detail.mutate()}>
          Try again
        </button>
      </div>
    );
  }
  if (!detail.data) return <div className={`skeleton ${styles.panelSkeleton}`} aria-busy="true" />;

  const option = detail.data;
  const quote = option.quote;
  const escrow = held(option, `escrow:option:${option.id}`);

  async function move(to: OptionState) {
    setBusy(to);
    setProblem("");
    try {
      // One key per intended move (this option, this version, this target): a retried click is answered from the first
      // request, never applied twice (NFR-4); a move made from an older read is a 409 (NFR-5)
      const headers = { "Idempotency-Key": `option-${option.id}-v${option.version}-${to}` };
      const body = JSON.stringify({ to, expected_version: option.version });
      const next = await api<OptionDetail>(`/options/${option.id}/transition`, { method: "POST", headers, body });
      await detail.mutate(next, { revalidate: false });
      onMoved();
    } catch (error) {
      setProblem((error as Error).message);
      if ((error as ApiError).status === 409) await detail.mutate(); // it changed elsewhere: show where it is now
    } finally {
      setBusy(null);
    }
  }

  return (
    <section className={`panel ${styles.detail} rise`} aria-labelledby="option-title" aria-busy={busy !== null}>
      <header className={styles.detailHead}>
        <p className={styles.kicker}>
          <span className="badge">{STATE[option.state]}</span>
          <span className="mono muted">
            Option #{option.id} · version {option.version}
          </span>
        </p>
        <h2 id="option-title">
          Survey {quote.survey_no}, {quote.village}
        </h2>
        <p className="muted">
          ULPIN <span className="mono">{quote.ulpin}</span> · seller {quote.seller_name} ·{" "}
          <Link href={`/parcels/${quote.parcel_id}`}>Open dossier</Link>
        </p>
      </header>

      <dl className={styles.facts}>
        <div>
          <dt>Bayana (premium)</dt>
          <dd className="mono">{rupees(option.premium_inr)}</dd>
        </div>
        <div>
          <dt>Price (strike)</dt>
          <dd className="mono">{rupees(option.strike_inr)}</dd>
        </div>
        <div>
          <dt>Last day to buy</dt>
          <dd>{day(option.expiry_date)}</dd>
        </div>
        <div>
          <dt>Escrow holds</dt>
          <dd className="mono">{rupees(escrow)}</dd>
        </div>
      </dl>

      <Stepper option={option} />

      {option.allowed.length > 0 ? (
        <div className={styles.moves}>
          {option.allowed.map((to) => (
            <button
              key={to}
              type="button"
              className={`btn ${FORWARD.includes(to) ? "btn-primary" : ""}`}
              disabled={busy !== null}
              onClick={() => move(to)}
            >
              {busy === to ? "Working…" : label(to, option)}
            </button>
          ))}
        </div>
      ) : (
        <p className={styles.ended}>{ending(option)}</p>
      )}
      {problem && (
        <p role="alert" className="error">
          <Icon name="alert" size={16} />
          {problem}
        </p>
      )}

      <Ledger option={option} quote={quote} />
    </section>
  );
}

/** Where the option has been (with when) and the road still ahead */
function Stepper({ option }: { option: OptionDetail }) {
  const ahead = AHEAD[option.state] ?? [];
  return (
    <ol className={styles.stepper} aria-label="Lifecycle">
      {option.history.map((step, i) => {
        const current = i === option.history.length - 1;
        return (
          <li key={step.state} data-step={current ? "current" : "done"} aria-current={current ? "step" : undefined}>
            <span className={styles.stepName}>{STATE[step.state]}</span>
            <span className={styles.stepWhen}>{moment(step.at)}</span>
          </li>
        );
      })}
      {ahead.map((state) => (
        <li key={state} data-step="ahead">
          <span className={styles.stepName}>{STATE[state]}</span>
          <span className={styles.stepWhen}>Ahead</span>
        </li>
      ))}
    </ol>
  );
}

/** Each leg of each transaction: a transaction's debits always equal its credits */
function Ledger({ option, quote }: { option: OptionDetail; quote: Quote }) {
  const transactions = Map.groupBy(option.entries, (entry) => entry.txn_id);
  const account = (name: string) =>
    name.startsWith("wallet:")
      ? "Your wallet"
      : name.startsWith("escrow:")
        ? "Escrow"
        : `Seller · ${quote.seller_name}`;
  return (
    <div className={styles.ledger}>
      <div>
        <h3>Ledger</h3>
        <p className="muted">
          Double entry: money arriving in an account is a debit to it, money leaving is a credit, and each
          transaction&rsquo;s debits equal its credits.
        </p>
      </div>
      {transactions.size === 0 ? (
        <p className="muted">No money has moved yet: paying the bayana is the first entry.</p>
      ) : (
        <div className={styles.tableWrap} tabIndex={0} role="region" aria-label="Ledger legs">
          <table className={styles.table}>
            <thead>
              <tr>
                <th scope="col">Account</th>
                <th scope="col">Debit</th>
                <th scope="col">Credit</th>
              </tr>
            </thead>
            {[...transactions].map(([txn, legs]) => (
              <tbody key={txn}>
                <tr className={styles.txn}>
                  <th scope="rowgroup" colSpan={3}>
                    {[...new Set(legs.map((leg) => leg.memo))].join(" · ")}
                    <span className="mono muted">
                      {moment(legs[0].created_at)} · txn {txn.slice(0, 8)}
                    </span>
                  </th>
                </tr>
                {legs.map((leg, i) => (
                  <tr key={i}>
                    <th scope="row">{account(leg.account)}</th>
                    <td className="mono">{Number(leg.debit_inr) > 0 ? rupees(leg.debit_inr) : ""}</td>
                    <td className="mono">{Number(leg.credit_inr) > 0 ? rupees(leg.credit_inr) : ""}</td>
                  </tr>
                ))}
              </tbody>
            ))}
          </table>
        </div>
      )}
    </div>
  );
}

/** What a move does, with the money it moves */
function label(to: OptionState, option: OptionDetail) {
  const rest = Number(option.strike_inr) - Number(option.premium_inr);
  if (to === "ESCROW_LOCKED") return `Pay the ${rupees(option.premium_inr)} bayana into escrow`;
  if (to === "CURE_PENDING") return "Seller starts curing the title";
  if (to === "EXERCISED") return `Exercise: pay the remaining ${rupees(rest)}`;
  if (to === "REFUNDED") return "Cure failed: refund the bayana";
  return option.state === "ISSUED" ? "Let it lapse" : "Walk away: the seller keeps the bayana";
}

function ending(option: OptionDetail) {
  if (option.state === "EXERCISED")
    return `Done: the seller was paid ${rupees(option.strike_inr)} and escrow is empty.`;
  if (option.state === "REFUNDED") return "Done: the bayana came back to your wallet and escrow is empty.";
  return option.entries.length > 0
    ? `Expired: you walked away, the seller kept the ${rupees(option.premium_inr)} bayana and escrow is empty.`
    : "Expired before any bayana was paid.";
}

/** An account's balance from the legs shown: debits − credits */
function held(option: OptionDetail, account: string) {
  return option.entries
    .filter((entry) => entry.account === account)
    .reduce((sum, entry) => sum + Number(entry.debit_inr) - Number(entry.credit_inr), 0);
}
