"use client";
// The evidence report (FR-11): the dossier as a printable document an advocate can read and file. The browser's "Save as
// PDF" makes the PDF; the JSON download is the API's exact bytes, so hashing the file gives the SHA-256 printed here.
import Link from "next/link";
import { useParams } from "next/navigation";
import type { ReactNode } from "react";
import useSWR from "swr";
import { Icon } from "@/components/Icon";
import { RiskChip, SeverityChip } from "@/components/SeverityChip";
import { request, type ApiError, type Report } from "@/lib/api";
import { day, FLAGS, percent, rupees, sqm } from "@/lib/format";
import styles from "./report.module.css";

const CHECKS = 6; // the evidence checks behind completeness (ARCHITECTURE §9)
const KIND: Record<string, string> = { SALE: "Sale", GIFT: "Gift", INHERITANCE: "Inheritance", PARTITION: "Partition" };

type Fetched = { report: Report; text: string; hash: string };

async function fetchReport(path: string): Promise<Fetched> {
  const response = await request(path);
  const text = await response.text(); // kept as sent: the download must be these exact bytes
  return { report: JSON.parse(text), text, hash: response.headers.get("X-Report-SHA256") ?? "" };
}

export default function ReportPage() {
  const { id } = useParams<{ id: string }>();
  const { data, error, mutate } = useSWR<Fetched, ApiError>(`/parcels/${id}/report`, fetchReport);

  if (error) {
    return (
      <main className={styles.page}>
        <div role="alert" className={`panel ${styles.problem}`}>
          <p className="error">
            <Icon name="alert" size={16} />
            {error.status === 404 ? "No parcel has this ID." : error.message}
          </p>
          <button type="button" className="btn" onClick={() => mutate()}>
            Try again
          </button>
        </div>
      </main>
    );
  }

  if (!data) {
    return (
      <main className={styles.page} aria-busy="true">
        <div className={`skeleton ${styles.titleSkeleton}`} />
        <div className={`skeleton ${styles.sheetSkeleton}`} />
      </main>
    );
  }

  const { report: r, text, hash } = data;
  const name = (party: number) => r.parties[party]?.name ?? `Party ${party}`;
  const names = (parties: number[]) => parties.map(name).join(", ");
  const score = r.score;
  return (
    <main className={styles.page}>
      <div className={styles.actions}>
        <Link href={`/parcels/${id}`} className={styles.back}>
          <Icon name="arrowLeft" size={16} />
          Dossier
        </Link>
        <div className={styles.buttons}>
          <button type="button" className="btn" onClick={() => window.print()}>
            Print or save as PDF
          </button>
          <a
            className="btn btn-primary"
            href={`data:application/json;charset=utf-8,${encodeURIComponent(text)}`}
            download={`pramaan-report-${r.parcel.ulpin}.json`}
          >
            Download JSON
          </a>
        </div>
      </div>

      <article className={`panel ${styles.sheet}`} aria-labelledby="report-title">
        <header className={styles.head}>
          <p className={styles.kicker}>Evidence dossier · records as of {day(r.records_as_of)}</p>
          <h1 id="report-title">
            Survey {r.parcel.survey_no}, {r.parcel.village}
          </h1>
          <p className="muted">
            {r.parcel.taluka} taluka · {r.parcel.district} district · ULPIN{" "}
            <span className="mono">{r.parcel.ulpin}</span>
          </p>
          <dl className={styles.hashes}>
            <div>
              <dt>Report SHA-256</dt>
              <dd className="mono">{hash}</dd>
            </div>
            <div>
              <dt>Records as ingested, SHA-256</dt>
              <dd className="mono">{r.bundle_hash}</dd>
            </div>
          </dl>
          <p className={styles.note}>
            The same records and score always produce this report byte for byte: hash the downloaded JSON to check it.
          </p>
        </header>

        <Part title="The parcel">
          <dl className={styles.facts}>
            <Fact term="Area on the RoR">{sqm(r.parcel.recorded_area_sqm)}</Fact>
            <Fact term="Area on the map">{r.polygon_area_sqm ? sqm(r.polygon_area_sqm) : "No polygon"}</Fact>
            <Fact term="Value">{rupees(r.parcel.value_inr)}</Fact>
            <Fact term="RoR holders">{names(r.parcel.ror_holder_ids) || "Not recorded"}</Fact>
            <Fact term="CERSAI searched">{r.parcel.cersai_checked ? "Yes" : "No"}</Fact>
            <Fact term="Evidence checks">
              {Math.round(r.completeness * CHECKS)} of {CHECKS}
              {r.missing.length > 0 && `; missing ${r.missing.join(", ")}`}
            </Fact>
          </dl>
        </Part>

        <Part title="Dispute risk">
          {!score ? (
            <p className="muted">Not scored yet.</p>
          ) : (
            <>
              <p className={styles.verdict}>
                <RiskChip tier={score.tier} />
                {score.probability === null
                  ? "Too little evidence to score: escalate to an advocate."
                  : `${percent(score.probability)} chance of a dispute (calibrated).`}
              </p>
              {score.reasons.length > 0 && (
                <Table label="Dispute risk" head={["The facts that moved the score most", "Push", "Records"]}>
                  {score.reasons.map((reason) => (
                    <tr key={reason.feature}>
                      <td>{reason.text}</td>
                      <td className="mono">
                        {reason.contribution > 0 ? "+" : "−"}
                        {Math.abs(reason.contribution).toFixed(2)}
                      </td>
                      <td className="mono">{reason.evidence_ids.join(", ")}</td>
                    </tr>
                  ))}
                </Table>
              )}
              <p className={styles.note}>
                Model <span className="mono">{score.model_version}</span>, from records with SHA-256{" "}
                <span className="mono">{score.input_hash}</span>. A push is a fact&rsquo;s change to the log-odds of a
                dispute (TreeSHAP): above zero raises the risk.
              </p>
            </>
          )}
        </Part>

        <Part title="Findings">
          {r.flags.length === 0 ? (
            <p className="muted">No flags: every chain rule passes and the records agree.</p>
          ) : (
            <Table label="Findings" head={["Severity", "Finding", "Measured", "Records"]}>
              {r.flags.map((flag, i) => (
                <tr key={i}>
                  <td>
                    <SeverityChip severity={flag.severity} />
                  </td>
                  <td>
                    <strong>{FLAGS[flag.code][0]}</strong>
                    <br />
                    {flag.detail}
                  </td>
                  <td className="mono">{FLAGS[flag.code][1](flag.value)}</td>
                  <td className="mono">{flag.evidence_ids.join(", ")}</td>
                </tr>
              ))}
            </Table>
          )}
        </Part>

        <Part title="Title chain">
          <Table label="Title chain" head={["Date", "Deed", "From", "To", "Price", "SHA-256"]}>
            {[...r.transfers]
              .sort((a, b) => a.deed_date.localeCompare(b.deed_date))
              .map((deed) => (
                <tr key={deed.registration_no}>
                  <td>{day(deed.deed_date)}</td>
                  <td>
                    {KIND[deed.kind]} <span className="mono">{deed.registration_no}</span>
                  </td>
                  <td>{names(deed.executant_ids)}</td>
                  <td>{names(deed.claimant_ids)}</td>
                  <td className="mono">{deed.consideration_inr ? rupees(deed.consideration_inr) : "—"}</td>
                  <td className="mono" title={r.deed_hashes[deed.registration_no]}>
                    {r.deed_hashes[deed.registration_no]?.slice(0, 12)}…
                  </td>
                </tr>
              ))}
          </Table>
        </Part>

        <Part title="Mutations">
          <Table label="Mutations" head={["Deed", "Status", "Entered"]}>
            {r.mutations.map((mutation, i) => (
              <tr key={i}>
                <td className="mono">{mutation.registration_no}</td>
                <td>{mutation.status.toLowerCase()}</td>
                <td>{mutation.entry_date ? day(mutation.entry_date) : "—"}</td>
              </tr>
            ))}
          </Table>
        </Part>

        <Part title="Loans">
          {r.charges.length === 0 ? (
            <p className="muted">No loan recorded in the EC or CERSAI.</p>
          ) : (
            <Table label="Loans" head={["Reference", "Registry", "Lender", "Amount", "Taken", "Released"]}>
              {r.charges.map((charge) => (
                <tr key={charge.reference_no}>
                  <td className="mono">{charge.reference_no}</td>
                  <td>{charge.source}</td>
                  <td>{name(charge.lender_id)}</td>
                  <td className="mono">{rupees(charge.amount_inr)}</td>
                  <td>{day(charge.created_on)}</td>
                  <td>{charge.released_on ? day(charge.released_on) : "Still active"}</td>
                </tr>
              ))}
            </Table>
          )}
        </Part>

        {r.zone_overlaps.length > 0 && (
          <Part title="Restricted land">
            <Table label="Restricted land" head={["Zone", "Kind", "Share of the parcel"]}>
              {r.zone_overlaps.map((zone) => (
                <tr key={zone.zone_id}>
                  <td>
                    {zone.name} <span className="mono">ZONE-{zone.zone_id}</span>
                  </td>
                  <td>{zone.kind.replace("_", " ").toLowerCase()}</td>
                  <td className="mono">{zone.percent.toFixed(1)}%</td>
                </tr>
              ))}
            </Table>
          </Part>
        )}
      </article>
    </main>
  );
}

function Part({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className={styles.part}>
      <h2>{title}</h2>
      {children}
    </section>
  );
}

function Fact({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div>
      <dt>{term}</dt>
      <dd>{children}</dd>
    </div>
  );
}

/** A table that may scroll sideways on a phone: keyboard users can focus it to scroll (WCAG 2.1.1) */
function Table({ label, head, children }: { label: string; head: string[]; children: ReactNode }) {
  return (
    <div className={styles.tableWrap} tabIndex={0} role="region" aria-label={label}>
      <table className={styles.table}>
        <thead>
          <tr>
            {head.map((label) => (
              <th key={label} scope="col">
                {label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}
