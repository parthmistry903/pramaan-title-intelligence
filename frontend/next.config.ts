// Next.js config: proxies /api/v1/* to the FastAPI service, so the browser talks to one origin (ARCHITECTURE §5), and
// sends the security headers (NFR-8; the Content-Security-Policy needs a fresh nonce per page, so proxy.ts sets it).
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

const nextConfig: NextConfig = {
  // `next dev` would otherwise write an AGENTS.md (notes for AI coding agents) into the repo; docs stay out of CODEBASE
  agentRules: false,
  experimental: { agentUpgrade: false },
  output: "standalone", // `next build` also writes a self-contained server, the production image's whole app
  poweredByHeader: false, // no "X-Powered-By: Next.js"

  async rewrites() {
    return [{ source: "/api/v1/:path*", destination: `${API_URL}/api/v1/:path*` }];
  },

  async headers() {
    return [{ source: "/:path*", headers: SECURITY_HEADERS }];
  },
};

export default nextConfig;
