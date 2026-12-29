import { type NextRequest, NextResponse } from "next/server";

const dev = process.env.NODE_ENV === "development";

/** Only a script with the random value of this one page runs, so a script in a text does not run. */
export function proxy(request: NextRequest) {
  const nonce = btoa(crypto.randomUUID());
  const csp = [
    "default-src 'self'",
    `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'${dev ? " 'unsafe-eval'" : ""}`,
    "style-src 'self' 'unsafe-inline'", // React and KaTeX write styles into the elements
    "img-src 'self' data:", // also stops an answer that tries to send data out through an image link
    `connect-src 'self'${dev ? " ws:" : ""}`,
    "object-src 'none'",
    "frame-ancestors 'none'",
    "base-uri 'self'",
    "form-action 'self'",
  ].join("; ");
  const headers = new Headers(request.headers);
  headers.set("content-security-policy", csp); // Next.js reads the value here, and gives it to its scripts
  const response = NextResponse.next({ request: { headers } });
  response.headers.set("content-security-policy", csp);
  // Only the host with the real site sends "https". On localhost, this header would block other projects.
  if (request.headers.get("x-forwarded-proto") === "https") {
    response.headers.set("strict-transport-security", "max-age=31536000");
  }
  return response;
}

export const config = { matcher: "/((?!api/|_next/static/|_next/image).*)" };
