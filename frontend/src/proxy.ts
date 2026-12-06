// Route guard: visitors without a session cookie are sent to /login (FR-12).
// It only checks that the cookie exists; the API verifies the token on every request.
import { NextResponse, type NextRequest } from "next/server";

export function proxy(request: NextRequest) {
  if (!request.cookies.has("pramaan_session")) {
    return NextResponse.redirect(new URL("/login", request.url));
  }
}

export const config = {
  // Every path except the login page, the API proxy, Next.js's own files and SVG images (logo, background)
  matcher: ["/((?!login|api/|_next/|.*\\.svg$).*)"],
};
