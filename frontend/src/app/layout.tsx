// Root layout and app shell: fonts, theme, the top bar and the disclaimer footer on every screen (§12, §17).
import type { Metadata } from "next";
import type { ReactNode } from "react";
import { Mona_Sans } from "next/font/google";
import { cookies } from "next/headers";
import { Nav } from "@/components/Nav";
import { SnapshotNote } from "@/components/SnapshotNote";
import { SNAPSHOT } from "@/lib/snapshot";
import "./globals.css";

// Self-hosted by next/font at build time, so the browser never calls Google (and the CSP needs no font host)
const sans = Mona_Sans({ subsets: ["latin"], weight: ["400", "500", "600"], variable: "--font-mona" });

export const metadata: Metadata = {
  title: { default: "Pramaan", template: "%s · Pramaan" },
  description: "Evidence-linked land title-risk intelligence: title-chain checks, calibrated risk and a risk-priced bayana.",
};

const DISCLAIMERS = [
  [
    "Not legal advice.",
    "Pramaan is an academic decision-support prototype, not a Title Search Report or legal opinion (Advocates Act 1961, ss. 29, 33). Any real transaction needs an enrolled advocate.",
  ],
  [
    "Simulated finance.",
    "The options sandbox uses virtual funds. It offers no exchange-traded derivative (SCRA s. 18A), collective investment scheme or REIT unit. An ATS transfers no title (TPA s. 54).",
  ],
  [
    "Synthetic data.",
    "Ownership chains, mutations and liens are synthetic and pseudonymized. No portal was scraped, and no Aadhaar/PAN is stored (IT Act s. 43, DPDP Act 2023).",
  ],
  [
    "Presumptive records.",
    "Indian land records give presumptive, not guaranteed, title (Samiullah v. State of Bihar, 2025). Map overlays are indicative and not valid for boundary measurement.",
  ],
  [
    "AI uncertainty.",
    "Scores are probabilistic estimates trained on noisy labels. Parcels with thin evidence always go to human review, in line with RBI's FREE-AI principles.",
  ],
];

// The snapshot site is static: its pages are built once, so the theme cookie is read in the browser before the first
// paint instead (ThemeToggle writes it)
const SNAPSHOT_THEME = `if (document.cookie.includes("theme=light")) document.documentElement.dataset.theme = "light";`;

// Visit counter, only on the live snapshot site
const VISITS = `if (location.hostname === "pramaan.parthmistry.me") document.head.append(Object.assign(document.createElement("script"), { src: "/v/v.js", async: true }));`;

export default async function RootLayout({ children }: { children: ReactNode }) {
  const theme = !SNAPSHOT && (await cookies()).get("theme")?.value === "light" ? "light" : "dark";

  return (
    <html lang="en" data-theme={theme} className={sans.variable} suppressHydrationWarning={SNAPSHOT}>
      {SNAPSHOT && (
        <head>
          <script dangerouslySetInnerHTML={{ __html: SNAPSHOT_THEME }} />
          <script dangerouslySetInnerHTML={{ __html: VISITS }} />
        </head>
      )}
      <body>
        <Nav />
        {children}
        <footer className="disclaimer">
          <div className="disclaimer-inner">
            <h2>Read before relying on Pramaan</h2>
            <ul>
              {DISCLAIMERS.map(([title, text]) => (
                <li key={title}>
                  <strong>{title}</strong> {text}
                </li>
              ))}
            </ul>
            {SNAPSHOT && <SnapshotNote />}
          </div>
        </footer>
      </body>
    </html>
  );
}
