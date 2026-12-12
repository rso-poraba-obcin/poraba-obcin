import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The browser only ever talks to its own origin (/api/...). Here Vite proxies that to
// the services; in the container nginx does (nginx/default.conf.template).
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api/v1/payments": process.env.PROCESSING_API_URL ?? "http://localhost:8002",
      "/api": process.env.ANALYTICS_API_URL ?? "http://localhost:8003",
    },
  },
});
