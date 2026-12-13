import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev: /api/* is proxied to `datum serve` (default :8851). Production: `datum serve` serves dist/ and the API.
// Demo (`vite build --mode demo`): static read-only bundle using relative asset paths (`./`) and hash routing.
export default defineConfig(({ mode }) => ({
  base: mode === "demo" ? "./" : "/",
  plugins: [react()],
  server: mode === "demo" ? undefined : {
    proxy: { "/api": { target: process.env.DATUM_API ?? "http://127.0.0.1:8851", changeOrigin: true } },
  },
  build: { chunkSizeWarningLimit: 1200 },
}));
