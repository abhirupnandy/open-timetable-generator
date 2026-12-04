import type { NextConfig } from "next";

const backend = process.env.BACKEND_URL ?? "http://127.0.0.1:8001";

const nextConfig: NextConfig = {
  experimental: {
    // Forward the full 20 MiB workbook and let Django reject oversized uploads.
    proxyClientMaxBodySize: "21mb",
  },
  async redirects() {
    return [{ source: "/docs", destination: "/api/docs", permanent: false }];
  },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${backend}/api/:path*` }];
  },
};

export default nextConfig;
