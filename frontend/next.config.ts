// Next.js config: proxies /api/v1/* to the FastAPI service, so the browser talks to one origin (ARCHITECTURE §5).
import type { NextConfig } from "next";

const API_URL = "http://api:8000"; // the `api` service on the Docker Compose network

const nextConfig: NextConfig = {
  // `next dev` would otherwise write an AGENTS.md (notes for AI coding agents) into the repo; docs stay out of CODEBASE
  agentRules: false,
  experimental: { agentUpgrade: false },

  async rewrites() {
    return [{ source: "/api/v1/:path*", destination: `${API_URL}/api/v1/:path*` }];
  },
};

export default nextConfig;
