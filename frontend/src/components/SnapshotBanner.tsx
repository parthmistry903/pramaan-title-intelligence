// The snapshot site's banner on every page (P9): what visitors are looking at, where its numbers came from, and how to
// run the live system.
import Link from "next/link";
import { CODESPACES, GITHUB, RECORDED } from "@/lib/snapshot";

export function SnapshotBanner() {
  const { model_version, seed, commit } = RECORDED;
  return (
    <aside className="snapshot-banner" aria-label="About this snapshot">
      <span className="snapshot-pill">Snapshot</span>
      <p>
        Every number here was recorded from Pramaan&apos;s real Python backend: model{" "}
        <span className="mono">{model_version}</span>, SEED {seed}, commit{" "}
        <a className="mono" href={`${GITHUB}/tree/${commit}`}>
          {commit}
        </a>
        . No server, no database, no keys: what you change stays in this tab and resets on refresh.
      </p>
      <nav aria-label="Snapshot" className="snapshot-links">
        <Link href="/under-the-hood/">Under the hood</Link>
        <a href={CODESPACES}>Run it live</a>
      </nav>
    </aside>
  );
}
