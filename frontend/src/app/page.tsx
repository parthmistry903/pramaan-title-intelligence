"use client";
// Overview (NFR-11): who you are here, the numbers that matter to your role and a five-step guided demo on one parcel:
// find it, read its chain and gaps, score it, try a cure, then price and lock its bayana (analysts, who do not trade,
// export its evidence report instead). The numbers come from endpoints each role may already read.
import Link from "next/link";
import type { CSSProperties } from "react";
import { Icon } from "@/components/Icon";
import { useApi, useMe, type AdminStats, type ModelCard, type Role, type SearchHit, type Wallet } from "@/lib/api";
import { rupees } from "@/lib/format";
import { ROLES } from "@/lib/roles";
import styles from "./page.module.css";

// The demo parcel, chosen on the default seed's records (SEED 42) because it shows every step: two chain findings (a bank
// loan both the EC and CERSAI record, still active) and a late mutation, a medium risk that the two cures bring down to
// low, and a bayana worth locking. With another seed the search finds another parcel, or none, and the map stands in.
const DEMO = { village: "Jejuri", survey: "35" };
const TRADERS: Role[] = ["BUYER", "DEVELOPER", "ADMIN"];
const WHOLE = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });

export default function OverviewPage() {
  const { data: user, error, mutate } = useMe();

  // A 401 shows the skeleton: the top bar is already sending the user to /login
  if (error && error.status !== 401) {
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

  if (!user) {
    return (
      <main className={styles.page} aria-busy="true">
        <div className={`skeleton ${styles.titleSkeleton}`} />
        <div className={`skeleton ${styles.panelSkeleton}`} />
      </main>
    );
  }

  const role = ROLES[user.role];
  return (
    <main className={styles.page}>
      <header className="rise">
        <h1>Welcome, {user.name.split(" ")[0]}.</h1>
        <p className={styles.signedIn}>
          Signed in as <span className="badge">{role.label}</span>
          <span className="mono muted">{user.email}</span>
        </p>
      </header>
      <section className={`panel hero ${styles.role} rise`} style={{ "--i": 1 } as CSSProperties}>
        <span className={styles.roleIcon}>
          <Icon name={role.icon} size={22} />
        </span>
        <div>
          <h2>Your job here</h2>
          <p>{role.job}.</p>
        </div>
        <div>
          <h2>What Pramaan gives you</h2>
          <p>{role.gives}</p>
        </div>
      </section>
      <Numbers role={user.role} />
      <GuidedDemo role={user.role} />
    </main>
  );
}

function Numbers({ role }: { role: Role }) {
  const card = useApi<ModelCard>("/model/card");
  const wallet = useApi<Wallet>(TRADERS.includes(role) ? "/options" : null);
  const stats = useApi<AdminStats>(role === "ADMIN" ? "/admin/stats" : null);
  if (!card.data) return <div className={`skeleton ${styles.tilesSkeleton}`} aria-busy="true" />;

  const { data, metrics } = card.data;
  const tiles: [label: string, value: string, note: string][] = [
    ["Parcels", WHOLE.format(data.parcels), `${WHOLE.format(data.abstained)} too thin to score go to an advocate`],
  ];
  if (role === "ANALYST") {
    const [xgb, logistic] = [metrics.xgboost.pr_auc, metrics.logistic_regression.pr_auc];
    tiles.push(["Model on the gold set", `PR-AUC ${xgb.toFixed(3)}`, `Logistic regression ${logistic.toFixed(3)}`]);
    tiles.push(["Calibration", `ECE ${metrics.xgboost.ece?.toFixed(3)}`, "Under 0.05: a 20% score means about 1 in 5"]);
  }
  if (wallet.data) {
    const open = wallet.data.options.filter((option) => option.allowed.length > 0).length;
    tiles.push(["Wallet", rupees(wallet.data.balance_inr), "Virtual money for bayanas"]);
    tiles.push(["Your options", WHOLE.format(wallet.data.options.length), `${WHOLE.format(open)} still open`]);
  }
  if (stats.data) {
    const { latency, dead_letters, drift } = stats.data;
    tiles.push(["API p95", latency.p95_ms === null ? "—" : `${WHOLE.format(latency.p95_ms)} ms`, "Last 1,000 requests"]);
    tiles.push(["Failed jobs", WHOLE.format(dead_letters), drift ? `Score drift PSI ${drift.psi.toFixed(3)}` : ""]);
  }
  return (
    <dl className={`${styles.tiles} rise`} style={{ "--i": 2 } as CSSProperties}>
      {tiles.map(([label, value, note]) => (
        <div key={label} className={`panel ${styles.tile}`}>
          <dt>{label}</dt>
          <dd>
            <span className={styles.value}>{value}</span>
            <span className={styles.note}>{note}</span>
          </dd>
        </div>
      ))}
    </dl>
  );
}

function GuidedDemo({ role }: { role: Role }) {
  const query = `${DEMO.village} ${DEMO.survey}`;
  const { data: hits } = useApi<SearchHit[]>(`/parcels/search?q=${encodeURIComponent(query)}`);
  const parcel = hits?.find((hit) => hit.survey_no === DEMO.survey) ?? hits?.[0];
  const dossier = parcel ? `/parcels/${parcel.id}` : null;
  const at = (section: string) => (dossier ? `${dossier}${section}` : "/map"); // no demo parcel: any parcel will do
  const trader = TRADERS.includes(role);

  const steps = [
    {
      title: "Find a parcel",
      text: `Open the map and search “${query}”, press Enter, then open its dossier.`,
      href: "/map",
      action: "Open the map",
    },
    {
      title: "Read its title chain and gaps",
      text: "Every deed oldest first, the owners between them, and where the RoR, deeds, EC, CERSAI and map disagree.",
      href: at("#chain"),
      action: "Read the chain",
    },
    role === "ANALYST" || role === "ADMIN"
      ? {
          title: "Score it",
          text: "Re-score it on the worker: a calibrated chance of a dispute and the five facts that moved it most.",
          href: at("#risk"),
          action: "Score it",
        }
      : {
          title: "Read its risk",
          text:
            role === "BUYER"
              ? "How many parcels like it end in a dispute, in plain words, and when to bring in an advocate."
              : "A calibrated chance of a dispute and the five facts that moved it most.",
          href: at("#risk"),
          action: "Read the risk",
        },
    {
      title: "Try a cure",
      text: `Tick the documents the seller could obtain and watch the risk fall${trader ? " and the bayana rise" : ""}.`,
      href: at("#whatif"),
      action: "Try a cure",
    },
    trader
      ? {
          title: "Price and lock the bayana",
          text: "Price the option on the worker and issue it, then pay the bayana into escrow on the Options page.",
          href: at("#price"),
          action: "Price it",
        }
      : {
          title: "Export the evidence report",
          text: "Print the dossier or download it as JSON: the same records always give the same SHA-256.",
          href: dossier ? `${dossier}/report` : "/map",
          action: "Open the report",
        },
  ];

  return (
    <section className={`panel ${styles.demo} rise`} style={{ "--i": 3 } as CSSProperties} aria-labelledby="demo-title">
      <div>
        <h2 id="demo-title">Guided demo</h2>
        <p className={styles.lede}>
          Five steps through one parcel
          {parcel ? (
            <>
              :{" "}
              <strong>
                Survey {parcel.survey_no}, {parcel.village}
              </strong>
            </>
          ) : (
            ""
          )}
          . Each opens the place to look.
        </p>
      </div>
      <ol className={styles.steps}>
        {steps.map((step, i) => (
          <li key={step.title} className={styles.step}>
            <span className={styles.number} aria-hidden="true">
              {i + 1}
            </span>
            <div>
              <h3>{step.title}</h3>
              <p className="muted">{step.text}</p>
            </div>
            <Link href={step.href} className="btn" aria-label={`Step ${i + 1}: ${step.action}`}>
              {step.action}
              <Icon name="arrowRight" size={16} />
            </Link>
          </li>
        ))}
      </ol>
    </section>
  );
}
