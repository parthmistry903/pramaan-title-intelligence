"use client";
// Map explorer (FR-5, FR-6, FR-9): find a parcel by search or on the map, read its summary and risk in the side panel (a
// sheet on phones), open its dossier, and gather parcels into a selection that developers check as one site.
import Link from "next/link";
import { useMemo, useState } from "react";
import { Icon } from "@/components/Icon";
import { ParcelMap } from "@/components/ParcelMap";
import { RiskChip } from "@/components/SeverityChip";
import { useApi, useMe, type MapParcel, type Parcel, type SearchHit } from "@/lib/api";
import { percent, rupees, sqm } from "@/lib/format";
import { CODESPACES, SNAPSHOT } from "@/lib/snapshot";
import styles from "./map.module.css";

type Picked = Pick<MapParcel, "id" | "village" | "survey_no">;

export default function MapPage() {
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [tray, setTray] = useState<Picked[]>([]);
  const [focus, setFocus] = useState<[number, number] | null>(null);
  const trayIds = useMemo(() => tray.map((parcel) => parcel.id), [tray]);
  const { data: user } = useMe();
  const canAssemble = user?.role === "DEVELOPER" || user?.role === "ADMIN"; // the roles /assembly serves (§11)

  function toggle(parcel: Picked) {
    setTray((picked) =>
      picked.some((p) => p.id === parcel.id) ? picked.filter((p) => p.id !== parcel.id) : [...picked, parcel],
    );
  }

  function found(hit: SearchHit) {
    setSelectedId(hit.id);
    if (hit.center) setFocus([...hit.center]); // a new array each time, so the map flies even to the same spot
  }

  return (
    <main className={styles.explorer}>
      <div className={styles.mapArea}>
        <ParcelMap
          selectedId={selectedId}
          trayIds={trayIds}
          focus={focus}
          onPick={(parcel, add) => (add ? toggle(parcel) : setSelectedId(parcel.id))}
        />
        <Search onFound={found} />
        {tray.length > 0 && (
          <Tray picked={tray} canAssemble={canAssemble} onRemove={toggle} onClear={() => setTray([])} />
        )}
      </div>
      {selectedId !== null && (
        <ParcelPanel
          id={selectedId}
          inTray={trayIds.includes(selectedId)}
          onToggle={toggle}
          onClose={() => setSelectedId(null)}
        />
      )}
    </main>
  );
}

function Search({ onFound }: { onFound: (hit: SearchHit) => void }) {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const q = query.trim();
  const key = q ? `/parcels/search?q=${encodeURIComponent(q)}` : null;
  // keepPreviousData: the last hits stay listed while the next keystroke's answer loads
  const { data: hits, error } = useApi<SearchHit[]>(key, { keepPreviousData: true });
  // The same request (SWR sends it once), without the last hits: undefined until this query's own answer arrives, so
  // Enter can never pick a hit of the previous query
  const { data: current } = useApi<SearchHit[]>(key);

  function choose(hit: SearchHit) {
    setOpen(false);
    onFound(hit);
  }

  return (
    <form
      role="search"
      className={`panel ${styles.search}`}
      onSubmit={(event) => {
        event.preventDefault(); // Enter picks the first hit of this query (nothing while it is still loading)
        if (current?.[0]) choose(current[0]);
      }}
      onFocus={() => setOpen(true)}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false);
      }}
      onKeyDown={(event) => {
        if (event.key === "Escape") setOpen(false);
      }}
    >
      <div className={styles.searchField}>
        <Icon name="search" />
        <input
          className="input"
          type="search"
          aria-label="Find a parcel by ULPIN, survey number or village"
          placeholder="ULPIN, survey no. or village"
          autoComplete="off"
          value={query}
          onChange={(event) => {
            setQuery(event.target.value);
            setOpen(true);
          }}
        />
      </div>
      {open && q && (
        <div className={styles.results} aria-live="polite">
          {error ? (
            <p className={`error ${styles.note}`}>{error.message}</p>
          ) : !hits ? (
            <p className={styles.note}>Searching…</p>
          ) : hits.length === 0 ? (
            <p className={styles.note}>
              {SNAPSHOT
                ? `No recorded parcel matches “${q}”. Every village has some: try its name.`
                : `No parcel matches “${q}”.`}
            </p>
          ) : (
            <ul aria-label="Parcels found">
              {hits.map((hit) => (
                <li key={hit.id}>
                  <button
                    type="button"
                    className={styles.hit}
                    onMouseDown={(event) => event.preventDefault()} // keep focus in the form, so it stays open
                    onClick={() => choose(hit)}
                  >
                    <span>
                      {hit.village} {hit.survey_no}
                    </span>
                    <span className="mono muted">{hit.ulpin}</span>
                    <RiskChip tier={hit.risk_tier} />
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </form>
  );
}

type TrayProps = { picked: Picked[]; canAssemble: boolean; onRemove: (p: Picked) => void; onClear: () => void };

function Tray({ picked, canAssemble, onRemove, onClear }: TrayProps) {
  return (
    <section className={`panel ${styles.tray}`} aria-label="Selected parcels">
      <p>
        <strong>{picked.length}</strong> selected
      </p>
      <ul>
        {picked.map((parcel) => (
          <li key={parcel.id} className={styles.chip}>
            {parcel.village} {parcel.survey_no}
            <button
              type="button"
              aria-label={`Remove ${parcel.village} ${parcel.survey_no} from the selection`}
              onClick={() => onRemove(parcel)}
            >
              <Icon name="close" size={14} />
            </button>
          </li>
        ))}
      </ul>
      <button type="button" className={`btn ${styles.clear}`} onClick={onClear}>
        Clear
      </button>
      {canAssemble && picked.length >= 2 && (
        <Link href={`/assembly?ids=${picked.map((parcel) => parcel.id).join(",")}`} className={`btn btn-primary ${styles.clear}`}>
          Check assembly
        </Link>
      )}
    </section>
  );
}

type PanelProps = { id: number; inTray: boolean; onToggle: (p: Picked) => void; onClose: () => void };

function ParcelPanel({ id, inTray, onToggle, onClose }: PanelProps) {
  const { data: parcel, error, mutate } = useApi<Parcel>(`/parcels/${id}`);

  return (
    <aside className={styles.panel} aria-label="Parcel summary">
      <button type="button" className={`icon-btn ${styles.close}`} onClick={onClose} aria-label="Close the summary">
        <Icon name="close" />
      </button>
      {SNAPSHOT && error?.status === 404 ? (
        // The snapshot recorded only some dossiers: a pointer to the rest, not an error
        <div className={styles.problem}>
          <p>{error.message}</p>
          <a href={CODESPACES} className="btn">
            Run it live
            <Icon name="arrowRight" />
          </a>
        </div>
      ) : error ? (
        <div role="alert" className={styles.problem}>
          <p className="error">
            <Icon name="alert" size={16} />
            {error.message}
          </p>
          <button type="button" className="btn" onClick={() => mutate()}>
            Try again
          </button>
        </div>
      ) : !parcel ? (
        <div aria-busy="true" className={styles.loading}>
          <div className="skeleton" />
          <div className="skeleton" />
          <div className="skeleton" />
        </div>
      ) : (
        <>
          <p className={styles.kicker}>
            <RiskChip tier={parcel.risk_tier} />
            {parcel.risk?.probability != null && (
              <span className="muted">{percent(parcel.risk.probability)} chance of a dispute</span>
            )}
            {parcel.flag_count > 0 && (
              <span className="muted">
                {parcel.flag_count} {parcel.flag_count === 1 ? "flag" : "flags"}
              </span>
            )}
          </p>
          <h2>Survey {parcel.survey_no}</h2>
          <p className="muted">
            {parcel.village} · {parcel.taluka} · {parcel.district}
          </p>
          <dl className={styles.facts}>
            <dt>ULPIN</dt>
            <dd className="mono">{parcel.ulpin}</dd>
            <dt>Area (RoR)</dt>
            <dd>{sqm(parcel.recorded_area_sqm)}</dd>
            <dt>Area (map)</dt>
            <dd>{parcel.polygon_area_sqm ? sqm(parcel.polygon_area_sqm) : "No polygon"}</dd>
            <dt>Value</dt>
            <dd>{rupees(parcel.value_inr)}</dd>
            <dt>RoR holders</dt>
            <dd>{parcel.ror_holders.map((holder) => holder.name).join(", ") || "Not recorded"}</dd>
          </dl>
          <div className={styles.actions}>
            <Link href={`/parcels/${id}`} className="btn btn-primary">
              Open dossier
              <Icon name="arrowRight" />
            </Link>
            <button type="button" className="btn" onClick={() => onToggle(parcel)}>
              {inTray ? "Remove from selection" : "Add to selection"}
            </button>
          </div>
        </>
      )}
    </aside>
  );
}
