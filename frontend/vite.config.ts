import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The API is same-origin in every environment: Vite proxies /v1 locally, CloudFront routes
// /v1/* to the app host in the cloud. So: no CORS, no API URL baked into the build.
const apiTarget = process.env.API_TARGET ?? "http://localhost:8000";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: true,
    port: 5173,
    proxy: { "/v1": apiTarget, "/health": apiTarget },
    // Bind-mounted sources in Docker on Windows/macOS don't emit file events.
    watch: process.env.VITE_POLL ? { usePolling: true, interval: 300 } : undefined,
  },
});
