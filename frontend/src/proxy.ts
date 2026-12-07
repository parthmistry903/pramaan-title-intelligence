// Runs before every page (FR-12, NFR-8): visitors without a session cookie are sent to /login, and every page gets a
// Content-Security-Policy with a fresh nonce. It only checks that the cookie exists; the API verifies the token.
import { NextResponse, type NextRequest } from "next/server";

// Scripts run only with this response's nonce ('strict-dynamic' trusts the chunks they load), so an injected <script>
// cannot. Styles allow inline ones: React renders style attributes and MapLibre sets them. The map reads its style,
// tiles, glyphs and sprites from OpenFreeMap and runs its bundled worker. Development adds eval for React's debugging
// and the dev server's websocket.
function policy(nonce: string) {
  const dev = process.env.NODE_ENV === "development";
  return [
    "default-src 'self'",
    `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'${dev ? " 'unsafe-eval'" : ""}`,
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' blob: data:",
    "font-src 'self'",
    `connect-src 'self' https://tiles.openfreemap.org${dev ? " ws:" : ""}`,
    "worker-src 'self' blob:",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");
}

export function proxy(request: NextRequest) {
  if (!request.cookies.has("pramaan_session") && request.nextUrl.pathname !== "/login") {
    return NextResponse.redirect(new URL("/login", request.url));
  }
  const csp = policy(btoa(crypto.randomUUID()));
  // Next.js reads the nonce from the request's policy and puts it on its own scripts (every page renders per request:
  // the layout reads the theme cookie)
  const headers = new Headers(request.headers);
  headers.set("Content-Security-Policy", csp);
  const response = NextResponse.next({ request: { headers } });
  response.headers.set("Content-Security-Policy", csp);
  return response;
}

export const config = {
  // Every page, the login page included; not the API proxy, Next.js's own files or SVG images (logo, background)
  matcher: ["/((?!api/|_next/|.*\\.svg$).*)"],
};
