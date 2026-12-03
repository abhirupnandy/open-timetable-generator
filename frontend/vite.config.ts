import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// In development, Vite serves the app and proxies API calls to Django on :8001.
// Set BACKEND_URL when using another port. Django serves the built `dist/` in production.
const backend = process.env.BACKEND_URL ?? "http://127.0.0.1:8001";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5090,
    strictPort: true,
    proxy: {
      "/api": backend,
      "/docs": backend,
      "/openapi.json": backend,
      "/health": backend,
    },
  },
  build: {
    outDir: "dist",
    sourcemap: true,
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    css: false,
  },
});
