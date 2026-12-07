"use client";
// The title chain as a picture (FR-2, FR-3): owners in columns left to right by date, co-owners stacked, each deed an
// arrow from one column to the next, and loans under the owners who took them. Records a flag cites carry its
// severity; hover, focus or tap a deed or a loan to read its record under the chart.
import { useEffect, useId, useRef, useState, type CSSProperties } from "react";
import { SEVERITY_LABEL, SeverityChip } from "@/components/SeverityChip";
import type { Chain, Charge, Deed, Flag, Severity } from "@/lib/api";
import { day, rupees, rupeesShort } from "@/lib/format";
import styles from "./ChainGraph.module.css";

const COL = 156; // one owner column
const GAP = 110; // between two columns, where a deed sits
const ROW = 34; // one owner's name
const TOP = 30; // room for each column's period above it
const MID = TOP + 14; // the height the deed arrows run at, level with the first name
const LOAN = 46; // one loan marker
const NAME_CHARS = 21; // longer names are shortened; the full name shows on hover and in the details
const WORST_FIRST: Severity[] = ["HIGH", "MEDIUM", "LOW"];

type Item = { kind: "deed" | "loan"; index: number };

export function ChainGraph({ chain, flags }: { chain: Chain; flags: Flag[] }) {
  const { owners, deeds, charges, parties } = chain;
  const arrow = useId();
  const scroller = useRef<HTMLDivElement>(null);
  // A chain wider than the screen opens at its right end: the latest deeds and today's owners
  useEffect(() => {
    if (scroller.current) scroller.current.scrollLeft = scroller.current.scrollWidth;
  }, []);
  // The ID that flags cite for a deed (its registration number) or a loan (its reference number)
  const record = (item: Item) =>
    item.kind === "deed" ? deeds[item.index].registration_no : charges[item.index].reference_no;
  const citing = (id: string) => flags.filter((flag) => flag.evidence_ids.includes(id));
  const worst = (id: string) => WORST_FIRST.find((s) => citing(id).some((flag) => flag.severity === s));
  const items: Item[] = [
    ...deeds.map((_, index) => ({ kind: "deed" as const, index })),
    ...charges.map((_, index) => ({ kind: "loan" as const, index })),
  ];
  // Open on the first flagged record, or the latest deed
  const [active, setActive] = useState<Item>(
    items.find((item) => citing(record(item)).length > 0) ?? { kind: "deed", index: deeds.length - 1 },
  );

  if (deeds.length === 0) return <p className="muted">No deeds are on record, so the chain cannot be rebuilt.</p>;

  const x = (column: number) => column * (COL + GAP);
  const year = (date: string) => date.slice(0, 4);
  const period = (i: number) => {
    if (i === 0) return `Before ${year(deeds[0].deed_date)}`;
    if (i === deeds.length) return `Since ${year(deeds[i - 1].deed_date)}`;
    return `${year(deeds[i - 1].deed_date)}–${year(deeds[i].deed_date)}`;
  };
  const flagNote = (severity: Severity | undefined) => (severity ? `, ${SEVERITY_LABEL[severity]} flag` : "");
  // A loan sits under the owners who held the parcel when it was registered; several stack downwards
  const column = (charge: Charge) => deeds.filter((deed) => deed.deed_date <= charge.created_on).length;
  const stacks: number[][] = owners.map(() => []);
  charges.forEach((charge, i) => stacks[column(charge)].push(i));
  const loansTop = TOP + Math.max(...owners.map((set) => set.length)) * ROW + 34;
  const loanRows = Math.max(...stacks.map((stack) => stack.length));
  const width = x(owners.length - 1) + COL + 2;
  const height = loanRows ? loansTop + loanRows * LOAN : loansTop - 30;
  const name = (party: number) => parties[party].name;
  const short = (text: string) => (text.length > NAME_CHARS ? `${text.slice(0, NAME_CHARS - 1)}…` : text);
  const sev = (severity: Severity | undefined) =>
    severity ? ({ "--sev": `var(--risk-${severity.toLowerCase()})` } as CSSProperties) : undefined;
  const select = (item: Item) => ({
    onMouseEnter: () => setActive(item),
    onFocus: () => setActive(item),
    onClick: () => setActive(item),
    "data-active": active.kind === item.kind && active.index === item.index ? true : undefined,
  });

  return (
    <div className={styles.chain}>
      <div ref={scroller} className={styles.scroll}>
        <svg width={width} height={height} role="group" aria-label={`Title chain: ${deeds.length} deeds, oldest first`}>
          <defs>
            <marker id={arrow} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">
              <path d="M0 0 10 5 0 10z" className={styles.arrowHead} />
            </marker>
          </defs>
          {owners.map((set, i) => (
            <g key={i} transform={`translate(${x(i) + 1} 0)`}>
              <text className={styles.period} y={TOP - 12}>
                {period(i)}
              </text>
              {set.map((party, k) => (
                <g key={party} transform={`translate(0 ${TOP + k * ROW})`}>
                  <rect className={styles.owner} width={COL - 2} height={ROW - 6} rx={7} />
                  <text className={styles.name} x={10} y={(ROW - 6) / 2} dominantBaseline="central">
                    {short(name(party))}
                    <title>{name(party)}</title>
                  </text>
                </g>
              ))}
            </g>
          ))}
          {deeds.map((deed, i) => {
            const cx = x(i) + COL + GAP / 2;
            const severity = worst(deed.registration_no);
            // Spoken name: the words on screen first (WCAG 2.5.3, so a speech user can say what they see), then details
            const shown = [deed.kind, day(deed.deed_date), severity && SEVERITY_LABEL[severity]];
            const label = `${shown[0]}, ${shown[1]}${flagNote(severity)}: ${title(deed.kind)} deed ${deed.registration_no}`;
            return (
              <g
                key={deed.registration_no}
                className={styles.item}
                tabIndex={0}
                role="button"
                aria-label={label}
                style={sev(severity)}
                {...select({ kind: "deed", index: i })}
              >
                <line
                  className={styles.edge}
                  x1={x(i) + COL + 4}
                  x2={x(i + 1) - 3}
                  y1={MID}
                  y2={MID}
                  markerEnd={`url(#${arrow})`}
                />
                <rect className={styles.deed} x={cx - 46} y={MID - 22} width={92} height={44} rx={10} />
                <text className={styles.kind} x={cx} y={MID - 6} textAnchor="middle">
                  {shown[0]}
                </text>{" "}
                <text className={styles.date} x={cx} y={MID + 11} textAnchor="middle">
                  {shown[1]}
                </text>{" "}
                {severity && (
                  <text className={styles.severity} x={cx} y={MID + 40} textAnchor="middle">
                    {shown[2]}
                  </text>
                )}
              </g>
            );
          })}
          {charges.length > 0 && (
            <text className={styles.period} x={1} y={loansTop - 12}>
              Loans on record
            </text>
          )}
          {stacks.map((stack, col) =>
            stack.map((i, k) => {
              const charge = charges[i];
              const severity = worst(charge.reference_no);
              const [left, top] = [x(col) + 1, loansTop + k * LOAN];
              const state = charge.released_on ? "released" : "still active";
              const shown = [
                `${charge.source} · ${rupeesShort(charge.amount_inr)}`,
                `${year(charge.created_on)}–${charge.released_on ? year(charge.released_on) : "active"}`,
                severity && SEVERITY_LABEL[severity],
              ];
              return (
                <g
                  key={charge.reference_no}
                  className={styles.item}
                  tabIndex={0}
                  role="button"
                  aria-label={`${shown[0]}, ${shown[1]}${flagNote(severity)}: a loan of ${rupees(charge.amount_inr)}, ${state}`}
                  style={sev(severity)}
                  {...select({ kind: "loan", index: i })}
                >
                  <rect
                    className={charge.released_on ? styles.loanReleased : styles.loan}
                    x={left}
                    y={top}
                    width={COL - 2}
                    height={LOAN - 8}
                    rx={7}
                  />
                  <text className={styles.loanTitle} x={left + 10} y={top + 15}>
                    {shown[0]}
                  </text>{" "}
                  <text className={styles.date} x={left + 10} y={top + 30}>
                    {shown[1]}
                  </text>{" "}
                  {severity && (
                    <text className={styles.severity} x={left + COL - 12} y={top + 30} textAnchor="end">
                      {shown[2]}
                    </text>
                  )}
                </g>
              );
            }),
          )}
        </svg>
      </div>
      <div className={styles.details} aria-live="polite">
        {active.kind === "deed" ? (
          <DeedRecord deed={deeds[active.index]} name={name} flags={citing(record(active))} />
        ) : (
          <LoanRecord charge={charges[active.index]} name={name} flags={citing(record(active))} />
        )}
      </div>
    </div>
  );
}

type RecordProps = { name: (party: number) => string; flags: Flag[] };

function DeedRecord({ deed, name, flags }: RecordProps & { deed: Deed }) {
  const names = (parties: number[]) => parties.map(name).join(", ");
  return (
    <>
      <p className={styles.recordTitle}>
        <strong>{title(deed.kind)}</strong> · {day(deed.deed_date)} ·{" "}
        <span className="mono">{deed.registration_no}</span>
      </p>
      <dl className={styles.record}>
        <dt>Signed by</dt>
        <dd>{names(deed.executant_ids)}</dd>
        <dt>Passed to</dt>
        <dd>{names(deed.claimant_ids)}</dd>
        {deed.heir_ids.length > 0 && (
          <>
            <dt>Legal heirs</dt>
            <dd>{names(deed.heir_ids)}</dd>
          </>
        )}
        {deed.consideration_inr && (
          <>
            <dt>Price</dt>
            <dd>{rupees(deed.consideration_inr)}</dd>
          </>
        )}
      </dl>
      <Cited flags={flags} what="deed" />
    </>
  );
}

function LoanRecord({ charge, name, flags }: RecordProps & { charge: Charge }) {
  return (
    <>
      <p className={styles.recordTitle}>
        <strong>{charge.source} charge</strong> · <span className="mono">{charge.reference_no}</span>
      </p>
      <dl className={styles.record}>
        <dt>Lender</dt>
        <dd>{name(charge.lender_id)}</dd>
        <dt>Amount</dt>
        <dd>{rupees(charge.amount_inr)}</dd>
        <dt>Registered</dt>
        <dd>{day(charge.created_on)}</dd>
        <dt>Released</dt>
        <dd>{charge.released_on ? day(charge.released_on) : "Not yet: the loan is still active"}</dd>
      </dl>
      <Cited flags={flags} what="loan" />
    </>
  );
}

function Cited({ flags, what }: { flags: Flag[]; what: string }) {
  if (flags.length === 0) return <p className="muted">No flag cites this {what}.</p>;
  return (
    <ul className={styles.cited}>
      {flags.map((flag, i) => (
        <li key={i}>
          <SeverityChip severity={flag.severity} />
          {flag.detail}
        </li>
      ))}
    </ul>
  );
}

/** "INHERITANCE" → "Inheritance" */
function title(kind: string) {
  return kind[0] + kind.slice(1).toLowerCase();
}
