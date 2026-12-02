import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev: /api/* is proxied to `datum serve` (default :8851). Production: `datum serve` serves dist/ and the API.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: { "/api": { target: process.env.DATUM_API ?? "http://127.0.0.1:8851", changeOrigin: true } },
  },
  build: { chunkSizeWarningLimit: 1200 },
});
