/** @type {import('next').NextConfig} */
// The browser only talks to this Next.js server. API calls go to /api/* and are forwarded to the Python
// backend. That makes a single ngrok tunnel (to port 3000) enough, and avoids cross-origin problems.
const backend = process.env.BACKEND_URL || "http://127.0.0.1:8000";

module.exports = {
  reactStrictMode: true,
  distDir: process.env.NEXT_DIST_DIR || ".next", // lets a dev server run beside a production one
  // Security headers for every page.
  // Content-Security-Policy: connect-src 'self' matters for privacy. The MediaPipe library sends usage statistics to
  // Google (odml.pa.googleapis.com) from the browser, and this makes the browser block that call and any other
  // third-party connection. The other directives stop the pages being framed or used for injected forms.
  // Permissions-Policy lets only this site use the camera and microphone.
  async headers() {
    const production = process.env.NODE_ENV === "production";
    const headers = [
      { key: "Content-Security-Policy", value: "connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'" },
      { key: "X-Frame-Options", value: "DENY" },
      { key: "X-Content-Type-Options", value: "nosniff" },
      { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
      { key: "Permissions-Policy", value: "camera=(self), microphone=(self), geolocation=(), payment=(), usb=()" },
    ];
    if (production) headers.push({ key: "Strict-Transport-Security", value: "max-age=31536000; includeSubDomains" });
    return [{ source: "/:path*", headers }];
  },
  poweredByHeader: false,
  // The only image is the local logo, so the image optimiser (a public endpoint that has had several serious flaws) is switched off.
  images: { unoptimized: true },
  // The /api proxy gives up after 30 s by default. Writing the adaptive questions with Claude can take longer, so match
  // Caddy and the backend's AI timeout: 120 s.
  experimental: { proxyTimeout: 120000 },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${backend}/:path*` }];
  },
};
