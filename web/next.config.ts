import type { NextConfig } from "next";

const gateway = process.env.GATEWAY_URL ?? "http://127.0.0.1:8000";

const config: NextConfig = {
  poweredByHeader: false,
  // For the container only: a small server without all of `node_modules`. `next start` does not work with it.
  output: process.env.STANDALONE ? "standalone" : undefined,
  // One address for the browser: the gateway needs no public port, and its cookie belongs to this site.
  rewrites: async () => [{ source: "/api/:path*", destination: `${gateway}/:path*` }],
  // The local model can need 60 s for its first token. The default closes the connection after 30 s.
  experimental: { proxyTimeout: 120_000 },
  // The content security policy is in `proxy.ts`, because it is different for each page view.
  headers: async () => [
    {
      source: "/:path*",
      headers: [
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "Referrer-Policy", value: "no-referrer" },
        { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=(), payment=(), usb=()" },
      ],
    },
  ],
};

export default config;
