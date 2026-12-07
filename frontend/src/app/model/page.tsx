"use client";
// Model card (NFR-6): what the risk model is for, how it scores on the gold set against both baselines, how well its
// probabilities are calibrated, what abstaining buys, and where it falls short (ARCHITECTURE §10, §16).
import { useState, type CSSProperties, type ReactNode } from "react";
import { Icon } from "@/components/Icon";
import { useApi, type Metrics, type ModelCard } from "@/lib/api";
import { day, percent } from "@/lib/format";
import styles from "./model.module.css";

const MODELS: [key: keyof ModelCard["metrics"], name: string][] = [
  ["xgboost", "XGBoost, calibrated"],
  ["xgboost_uncalibrated", "XGBoost, uncalibrated"],
  ["logistic_regression", "Logistic regression"],
  ["rule_checklist", "Rule checklist"],
];
const COLUMNS: [key: keyof Metrics, name: string, show: (v: number) => string][] = [
  ["pr_auc", "PR-AUC", decimal],
  ["recall_at_precision_90", "Recall at 90% precision", share],
  ["brier", "Brier", decimal],
  ["log_loss", "Log-loss", decimal],
  ["ece", "ECE (15 bins)", decimal],
];

// Both charts share one drawing box (SVG units), so their text renders at the same size
const W = 320;
const H = 240;
const PAD = { left: 46, right: 14, top: 12, bottom: 40 };

export default function ModelPage() {
  const { data: card, error, mutate } = useApi<ModelCard>("/model/card");

  if (error) {
    return (
      <main className={styles.page}>
        <div role="alert" className={`panel ${styles.problem}`}>
          <p className="error">
            <Icon name="alert" size={16} />
            {error.message}
          </p>
          <button type="button" className="btn" onClick={() => mutate()}>
            Try again
          </button>
        </div>
      </main>
    );
  }

  if (!card) {
    return (
      <main className={styles.page} aria-busy="true">
        <div className={`skeleton ${styles.titleSkeleton}`} />
        <div className={`skeleton ${styles.panelSkeleton}`} />
      </main>
    );
  }

  const { metrics: m, abstention: a, data } = card;
  const baselines = (metric: "pr_auc" | "recall_at_precision_90", show: (v: number) => string) =>
    `Logistic regression ${show(m.logistic_regression[metric])} · rule checklist ${show(m.rule_checklist[metric])}`;
  return (
    <main className={styles.page}>
      <header className={`${styles.header} rise`}>
        <h1>Model card</h1>
        <p className={styles.lede}>{card.intended_use}</p>
        <p className={styles.meta}>
          <span className="mono">{card.model_version}</span>
          <span>XGBoost with Platt scaling</span>
          <span>records as of {day(card.records_as_of)}</span>
          <span>seed {card.seed}</span>
        </p>
      </header>

      <dl className={`${styles.tiles} rise`} style={{ "--i": 1 } as CSSProperties}>
        <Tile
          hero
          label="PR-AUC"
          value={decimal(m.xgboost.pr_auc)}
          note={baselines("pr_auc", decimal)}
        />
        <Tile
          label="Recall at 90% precision"
          value={share(m.xgboost.recall_at_precision_90)}
          note={baselines("recall_at_precision_90", share)}
        />
        <Tile
          label="Calibration error (ECE)"
          value={decimal(m.xgboost.ece!)}
          note={`Target 0.050 or less · uncalibrated ${decimal(m.xgboost_uncalibrated.ece!)}`}
        />
        <Tile
          label="False “clear” results"
          value={String(a.false_clear_abstaining)}
          note={`${a.false_clear_forced} if every parcel were scored · ${percent(a.coverage)} of parcels scored`}
        />
      </dl>

      <section className={`panel ${styles.section} rise`} style={{ "--i": 2 } as CSSProperties} aria-labelledby="gold">
        <div>
          <h2 id="gold">On the gold set</h2>
          <p className={styles.sectionLede}>
            {data.gold_scored} parcels with clean labels ({data.gold_disputed} disputed), never used for training or
            calibration. Higher is better for PR-AUC and recall; lower for Brier, log-loss and ECE.
          </p>
        </div>
        <div className={styles.tableWrap} tabIndex={0} role="region" aria-labelledby="gold">
          <table className={styles.table}>
            <thead>
              <tr>
                <th scope="col">Model</th>
                {COLUMNS.map(([key, name]) => (
                  <th key={key} scope="col">
                    {name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {MODELS.map(([key, name]) => (
                <tr key={key} data-ours={key === "xgboost" || undefined}>
                  <th scope="row">{name}</th>
                  {COLUMNS.map(([column, , show]) => (
                    <td key={column} className="mono">
                      {m[key][column] === undefined ? "—" : show(m[key][column])}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <div className={styles.charts}>
        <section className={`panel ${styles.section} rise`} style={{ "--i": 3 } as CSSProperties} aria-labelledby="rel">
          <div>
            <h2 id="rel">Reliability</h2>
            <p className={styles.sectionLede}>
              Gold parcels grouped by predicted risk: on the diagonal, predicted and observed dispute rates agree. Dot
              size shows how many parcels each group holds.
            </p>
          </div>
          <Reliability bins={card.reliability} />
        </section>
        <section className={`panel ${styles.section} rise`} style={{ "--i": 4 } as CSSProperties} aria-labelledby="cov">
          <div>
            <h2 id="cov">Coverage</h2>
            <p className={styles.sectionLede}>
              Accuracy of the call “disputed or not” as the least confident predictions are set aside. The ring is
              Pramaan&apos;s own rule: it sets aside parcels with thin evidence instead.
            </p>
          </div>
          <Coverage card={card} />
        </section>
      </div>

      <section className={`panel ${styles.section} rise`} style={{ "--i": 5 } as CSSProperties} aria-labelledby="lim">
        <div>
          <h2 id="lim">Limitations</h2>
          <p className={styles.sectionLede}>What this model cannot do, and what it assumes.</p>
        </div>
        <ul className={styles.limits}>
          {card.limitations.map((limit) => (
            <li key={limit}>{limit}</li>
          ))}
        </ul>
      </section>

      <section className={`panel ${styles.section} rise`} style={{ "--i": 6 } as CSSProperties} aria-labelledby="how">
        <h2 id="how">Data and method</h2>
        <dl className={styles.facts}>
          <div>
            <dt>Training / calibration</dt>
            <dd>
              {data.train.toLocaleString("en-IN")} / {data.calibration.toLocaleString("en-IN")} parcels
            </dd>
          </div>
          <div>
            <dt>Gold set</dt>
            <dd>{data.gold} parcels, held out</dd>
          </div>
          <div>
            <dt>Never scored (thin evidence)</dt>
            <dd>
              {data.abstained.toLocaleString("en-IN")} of {data.parcels.toLocaleString("en-IN")}
            </dd>
          </div>
          <div>
            <dt>Features</dt>
            <dd>{card.features.length}: a count per flag code, RoR holders, value, district</dd>
          </div>
          <div>
            <dt>Calibration</dt>
            <dd>
              Platt scaling (slope {card.calibration.platt_slope.toFixed(2)}, intercept{" "}
              {card.calibration.platt_intercept.toFixed(2)}), then a correction for{" "}
              {percent(card.calibration.label_noise)} wrong training labels
            </dd>
          </div>
          <div>
            <dt>Tiers</dt>
            <dd>
              Low under {percent(card.tiers.MEDIUM)} · Medium to {percent(card.tiers.HIGH)} · High from{" "}
              {percent(card.tiers.HIGH)} · Unclear when evidence is thin
            </dd>
          </div>
        </dl>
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

const x = (v: number, lo: number, hi: number) => PAD.left + ((v - lo) / (hi - lo)) * (W - PAD.left - PAD.right);
const y = (v: number, lo: number, hi: number) => H - PAD.bottom - ((v - lo) / (hi - lo)) * (H - PAD.top - PAD.bottom);

/** Gridlines and tick labels for both axes, and the axis titles */
function Axes(props: { xs: number[]; ys: number[]; xd: [number, number]; yd: [number, number]; titles: string[] }) {
  const { xs, ys, xd, yd, titles } = props;
  return (
    <g aria-hidden="true">
      {ys.map((t) => (
        <g key={`y${t}`}>
          <line className={styles.grid} x1={PAD.left} x2={W - PAD.right} y1={y(t, ...yd)} y2={y(t, ...yd)} />
          <text className={styles.tick} x={PAD.left - 7} y={y(t, ...yd)} textAnchor="end" dominantBaseline="middle">
            {tick(t)}
          </text>
        </g>
      ))}
      {xs.map((t) => (
        <text key={`x${t}`} className={styles.tick} x={x(t, ...xd)} y={H - PAD.bottom + 16} textAnchor="middle">
          {tick(t)}
        </text>
      ))}
      <text className={styles.axisTitle} x={(PAD.left + W - PAD.right) / 2} y={H - 4} textAnchor="middle">
        {titles[0]}
      </text>
      <text
        className={styles.axisTitle}
        transform={`translate(11 ${(PAD.top + H - PAD.bottom) / 2}) rotate(-90)`}
        textAnchor="middle"
      >
        {titles[1]}
      </text>
    </g>
  );
}

type PointProps = { cx: number; cy: number; text: string; onShow: (text: string | null) => void; children: ReactNode };

/** One data point: a 24px target around its mark that reads its numbers out on hover or keyboard focus */
function Point({ cx, cy, text, onShow, children }: PointProps) {
  return (
    <g
      tabIndex={0}
      role="img"
      aria-label={text}
      className={styles.point}
      onPointerEnter={() => onShow(text)}
      onPointerLeave={() => onShow(null)}
      onFocus={() => onShow(text)}
      onBlur={() => onShow(null)}
    >
      <circle className={styles.hit} cx={cx} cy={cy} r={12} />
      {children}
    </g>
  );
}

function Readout({ text }: { text: string | null }) {
  return (
    <p className={styles.readout} aria-live="polite">
      {text ?? "Hover over or focus a dot for its numbers."}
    </p>
  );
}

function Reliability({ bins }: { bins: ModelCard["reliability"] }) {
  const [active, setActive] = useState<string | null>(null);
  const most = Math.max(...bins.map((bin) => bin.count));
  const ticks = [0, 0.25, 0.5, 0.75, 1];
  const d: [number, number] = [0, 1];
  return (
    <figure className={styles.figure}>
      <svg viewBox={`0 0 ${W} ${H}`} className={styles.chart} role="group" aria-label="Reliability diagram">
        <Axes xs={ticks} ys={ticks} xd={d} yd={d} titles={["Predicted risk", "Disputed"]} />
        <line className={styles.diagonal} x1={x(0, ...d)} y1={y(0, ...d)} x2={x(1, ...d)} y2={y(1, ...d)} />
        {bins.map((bin) => {
          const [cx, cy] = [x(bin.predicted, ...d), y(bin.observed, ...d)];
          const text = `Predicted ${share(bin.predicted)}, disputed ${share(bin.observed)}, ${bin.count} parcels`;
          return (
            <Point key={bin.predicted} cx={cx} cy={cy} text={text} onShow={setActive}>
              <circle className={styles.dot} cx={cx} cy={cy} r={3.5 + 5.5 * Math.sqrt(bin.count / most)} />
            </Point>
          );
        })}
      </svg>
      <Readout text={active} />
      <details className={styles.numbers}>
        <summary>Show the numbers</summary>
        <table className={styles.table}>
          <thead>
            <tr>
              <th scope="col">Predicted</th>
              <th scope="col">Disputed</th>
              <th scope="col">Parcels</th>
            </tr>
          </thead>
          <tbody>
            {bins.map((bin) => (
              <tr key={bin.predicted}>
                <td className="mono">{share(bin.predicted)}</td>
                <td className="mono">{share(bin.observed)}</td>
                <td className="mono">{bin.count}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  );
}

function Coverage({ card }: { card: ModelCard }) {
  const [active, setActive] = useState<string | null>(null);
  const curve = [...card.coverage_curve].sort((p, q) => p.coverage - q.coverage);
  const rule = { coverage: card.abstention.coverage, accuracy: card.abstention.accuracy_abstaining };
  const values = [...curve.map((point) => point.accuracy), rule.accuracy];
  // The accuracy axis spans the data in 5-point steps, with at least 1 point of air at each end
  const yd: [number, number] = [
    Math.floor(Math.min(...values) * 20 - 0.2) / 20,
    Math.ceil(Math.max(...values) * 20 + 0.2) / 20,
  ];
  const xd: [number, number] = [0.5, 1];
  const yTicks = Array.from({ length: Math.round((yd[1] - yd[0]) * 20) + 1 }, (_, i) => yd[0] + i * 0.05);
  const at = (p: { coverage: number; accuracy: number }) => [x(p.coverage, ...xd), y(p.accuracy, ...yd)];
  const [ruleX, ruleY] = at(rule);
  return (
    <figure className={styles.figure}>
      <svg viewBox={`0 0 ${W} ${H}`} className={styles.chart} role="group" aria-label="Coverage curve">
        <Axes xs={[0.5, 0.6, 0.7, 0.8, 0.9, 1]} ys={yTicks} xd={xd} yd={yd} titles={["Parcels scored", "Accuracy"]} />
        <polyline className={styles.line} points={curve.map((p) => at(p).join(",")).join(" ")} />
        {curve.map((p) => {
          const [cx, cy] = at(p);
          const text = `${percent(p.coverage)} scored, ${share(p.accuracy)} accurate`;
          return (
            <Point key={p.coverage} cx={cx} cy={cy} text={text} onShow={setActive}>
              <circle className={styles.dot} cx={cx} cy={cy} r={4} />
            </Point>
          );
        })}
        <Point
          cx={ruleX}
          cy={ruleY}
          text={`Pramaan's rule: ${share(rule.coverage)} scored, ${share(rule.accuracy)} accurate`}
          onShow={setActive}
        >
          <circle className={styles.ring} cx={ruleX} cy={ruleY} r={6.5} />
          <text className={styles.direct} x={ruleX - 11} y={ruleY + 4} textAnchor="end">
            Pramaan&apos;s rule
          </text>
        </Point>
      </svg>
      <Readout text={active} />
      <details className={styles.numbers}>
        <summary>Show the numbers</summary>
        <table className={styles.table}>
          <thead>
            <tr>
              <th scope="col">Parcels scored</th>
              <th scope="col">Accuracy</th>
            </tr>
          </thead>
          <tbody>
            {card.coverage_curve.map((p) => (
              <tr key={p.coverage}>
                <td className="mono">{percent(p.coverage)}</td>
                <td className="mono">{share(p.accuracy)}</td>
              </tr>
            ))}
            <tr>
              <td className="mono">{share(rule.coverage)} (rule)</td>
              <td className="mono">{share(rule.accuracy)}</td>
            </tr>
          </tbody>
        </table>
      </details>
    </figure>
  );
}

function decimal(v: number) {
  return v.toFixed(3);
}

function share(v: number) {
  return `${(v * 100).toFixed(1)}%`;
}

function tick(v: number) {
  return `${Math.round(v * 100)}%`;
}
