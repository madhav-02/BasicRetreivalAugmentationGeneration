import type { NextConfig } from "next";

// What pages may load and do. Answers repeat text from documents, which can't be trusted, so
// even if something slipped past lib/markdown.ts, the browser would send nothing elsewhere.
const pagePolicy = Object.entries({
  "default-src": "'self'",
  // Next.js starts pages with inline scripts, and React's error messages need eval in development.
  "script-src":
    process.env.NODE_ENV === "development"
      ? "'self' 'unsafe-inline' 'unsafe-eval'"
      : "'self' 'unsafe-inline'",
  "style-src": "'self' 'unsafe-inline'",
  "object-src": "'none'",
  "base-uri": "'none'",
  "form-action": "'self'",
  "frame-ancestors": "'none'",
})
  .map(([rule, allowed]) => `${rule} ${allowed}`)
  .join("; ");

const nextConfig: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          // No other site may show this app inside its own page and trick you into clicking.
          { key: "X-Frame-Options", value: "DENY" },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "no-referrer" },
        ],
      },
      {
        // Not your files, which the browser's own PDF viewer opens under its own rules.
        source: "/((?!api/).*)",
        headers: [{ key: "Content-Security-Policy", value: pagePolicy }],
      },
    ];
  },
  cacheComponents: true,
  partialPrefetching: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
