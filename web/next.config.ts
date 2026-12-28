import type { NextConfig } from "next";

const gateway = process.env.GATEWAY_URL ?? "http://127.0.0.1:8000";
const dev = process.env.NODE_ENV === "development";

// `img-src 'self'` also stops an answer that tries to send data out through an image link.
const csp = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${dev ? " 'unsafe-eval'" : ""}`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data:",
  `connect-src 'self'${dev ? " ws:" : ""}`,
  "frame-ancestors 'none'",
  "base-uri 'self'",
  "form-action 'self'",
].join("; ");

const config: NextConfig = {
  poweredByHeader: false,
  // For the container only: a small server without all of `node_modules`. `next start` does not work with it.
  output: process.env.STANDALONE ? "standalone" : undefined,
  // One address for the browser: the gateway needs no public port, and its cookie belongs to this site.
  rewrites: async () => [{ source: "/api/:path*", destination: `${gateway}/:path*` }],
  // The local model can need 60 s for its first token. The default closes the connection after 30 s.
  experimental: { proxyTimeout: 120_000 },
  headers: async () => [
    {
      source: "/:path*",
      headers: [
        { key: "Content-Security-Policy", value: csp },
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "Referrer-Policy", value: "no-referrer" },
      ],
    },
  ],
};

export default config;
