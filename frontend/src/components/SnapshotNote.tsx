// The snapshot site's note (P9): where its numbers came from and how to run the live system. It closes the disclaimer
// footer, the last line of every page, so it never sits above the product.
import Link from "next/link";
import { CODESPACES, GITHUB, RECORDED } from "@/lib/snapshot";

export function SnapshotNote() {
  const { model_version, seed, commit } = RECORDED;
  return (
    <p className="snapshot-note">
      <strong>Snapshot.</strong> Every number here was recorded from Pramaan&apos;s real Python backend: model{" "}
      <span className="mono">{model_version}</span>, SEED {seed}, commit{" "}
      <a className="mono" href={`${GITHUB}/tree/${commit}`}>
        {commit}
      </a>
      . No server, no database, no keys: what you change stays in this tab and resets on refresh.{" "}
      <Link href="/under-the-hood/">Under the hood</Link> · <a href={CODESPACES}>Run it live</a>
    </p>
  );
}
