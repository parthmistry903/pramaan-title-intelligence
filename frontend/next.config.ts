// Next.js config: proxies /api/v1/* to the FastAPI service, so the browser talks to one origin (ARCHITECTURE §5), and
// sends the security headers (NFR-8; the Content-Security-Policy needs a fresh nonce per page, so proxy.ts sets it).
// With NEXT_PUBLIC_SNAPSHOT=1 (`npm run build:snapshot`, P9) it builds the static snapshot site instead.
import { readFileSync } from "node:fs";
import type { NextConfig } from "next";

const API_URL = "http://api:8000"; // the `api` service on the Docker Compose network

const SECURITY_HEADERS = [
  // HTTPS only for two years; browsers ignore it on plain-HTTP localhost
  { key: "Strict-Transport-Security", value: "max-age=63072000; includeSubDomains" },
  { key: "X-Content-Type-Options", value: "nosniff" }, // a file is only ever read as the type it is served as
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" }, // other sites see the origin, never a parcel URL
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" }, // nothing here needs them
  { key: "Cross-Origin-Opener-Policy", value: "same-origin" }, // no other site's window can script this one
];

const LIVE: NextConfig = {
  output: "standalone", // `next build` also writes a self-contained server, the production image's whole app

  async rewrites() {
    return [{ source: "/api/v1/:path*", destination: `${API_URL}/api/v1/:path*` }];
  },

  async headers() {
    return [{ source: "/:path*", headers: SECURITY_HEADERS }];
  },
};

// The snapshot site: every page exported as static files, the recorded parcels' dossiers included. pageExtensions adds
// the *.snapshot.tsx files (the dossiers' static params, the Under the hood page) and leaves out proxy.ts, a .ts file:
// a static host runs no proxy. lib/snapshot.ts reads the recording's summary from SNAPSHOT_META. Headers: public/_headers.
const snapshot = (): NextConfig => ({
  output: "export",
  trailingSlash: true, // /map/index.html, so any static host serves /map/ without rewrite rules
  pageExtensions: ["snapshot.tsx", "tsx"],
  images: { unoptimized: true }, // no image server: the logo is served as the SVG it is
  env: { SNAPSHOT_META: readFileSync("public/snapshot/meta.json", "utf8") },
});

const nextConfig: NextConfig = {
  // `next dev` would otherwise write an AGENTS.md (notes for AI coding agents) into the repo; docs stay out of CODEBASE
  agentRules: false,
  experimental: { agentUpgrade: false },
  poweredByHeader: false, // no "X-Powered-By: Next.js"
  // GitHub Codespaces opens the development server at <name>-3000.app.github.dev, which `next dev` refuses by default
  allowedDevOrigins: ["*.app.github.dev"],
  ...(process.env.NEXT_PUBLIC_SNAPSHOT === "1" ? snapshot() : LIVE),
};

export default nextConfig;
