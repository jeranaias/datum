import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const LOOPBACK_HOSTS = new Set(["127.0.0.1", "::1", "[::1]", "localhost"]);

function resolveApiProxyTarget(): { target: string; isLoopback: boolean } {
  const raw = process.env.DATUM_API ?? "http://127.0.0.1:8851";
  let parsed: URL;
  try {
    parsed = new URL(raw);
  } catch {
    throw new Error(`Invalid DATUM_API URL: ${raw}`);
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    throw new Error(`Unsupported DATUM_API protocol (${parsed.protocol}); expected http: or https:`);
  }
  const isLoopback = LOOPBACK_HOSTS.has(parsed.hostname.toLowerCase());
  if (!isLoopback && process.env.DATUM_API_ALLOW_REMOTE !== "1") {
    throw new Error(
      `Refusing non-loopback DATUM_API host "${parsed.hostname}" without DATUM_API_ALLOW_REMOTE=1`,
    );
  }
  return { target: parsed.toString().replace(/\/$/, ""), isLoopback };
}

function resolveDemoBase(): string {
  // site/scripts/build-demo.mjs deploys dist/ to site/public/demo/app/ and Astro opens `${base}demo/app/`.
  // Relative "./" resolves assets inside `/datum/demo/app/` and standalone `vite preview` alike.
  const base = process.env.DATUM_DEMO_BASE ?? "./";
  if (base !== "./" && (!base.startsWith("/") || !base.endsWith("/"))) {
    throw new Error(`DATUM_DEMO_BASE must be "./" or start and end with "/", got: ${base}`);
  }
  return base;
}

// Dev: /api/* is proxied to `datum serve` (default :8851). Production: `datum serve` serves dist/ and the API.
// Demo (`vite build --mode demo`): static read-only bundle using relative asset paths (`./`) and hash routing.
export default defineConfig(({ mode }) => {
  const isDemo = mode === "demo";
  const proxyTarget = isDemo ? null : resolveApiProxyTarget();

  return {
    base: isDemo ? resolveDemoBase() : "/",
    plugins: [react()],
    server: isDemo || !proxyTarget
      ? undefined
      : {
          proxy: {
            "/api": {
              target: proxyTarget.target,
              changeOrigin: true,
              timeout: 10_000,
              proxyTimeout: 10_000,
              configure: (proxy) => {
                if (!proxyTarget.isLoopback) {
                  proxy.on("proxyReq", (proxyReq) => {
                    proxyReq.removeHeader("x-datum-actor");
                  });
                }
                proxy.on("error", (err, _req, res) => {
                  console.error("[datum-proxy] error reaching", proxyTarget.target, err.message);
                  if (res && "writeHead" in res && !res.headersSent) {
                    res.writeHead(502, { "Content-Type": "application/json" });
                    res.end(
                      JSON.stringify({
                        detail: "Proxy error reaching datum serve — is `datum serve --port 8851` running?",
                        message: err.message,
                      }),
                    );
                  }
                });
              },
            },
          },
        },
    build: {
      target: "es2020",
      rollupOptions: {
        output: {
          manualChunks: {
            xyflow: ["@xyflow/react", "@dagrejs/dagre"],
            table: ["@tanstack/react-table"],
          },
        },
      },
    },
  };
});
