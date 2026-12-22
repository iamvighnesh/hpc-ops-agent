import react from "@vitejs/plugin-react";
import type { Plugin } from "vite";
import { defineConfig } from "vitest/config";

// The Content Security Policy for the built pages. Scripts come only from this origin, so
// injected markup cannot run code and read the sign-in tokens MSAL keeps in sessionStorage.
// Styles allow 'unsafe-inline' because Mermaid draws SVG with <style> elements. Entra ID is
// the only other origin: MSAL calls its token endpoint and renews tokens in a hidden iframe.
export const CONTENT_SECURITY_POLICY = [
  "default-src 'self'",
  "script-src 'self'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data:",
  "connect-src 'self' https://login.microsoftonline.com",
  "frame-src https://login.microsoftonline.com",
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
].join("; ");

// Adds the policy to every built page. `npm run dev` goes without it, because Vite's dev
// server runs an inline script and opens a WebSocket for hot reload.
function contentSecurityPolicy(): Plugin {
  return {
    name: "content-security-policy",
    apply: "build",
    transformIndexHtml: () => [
      {
        tag: "meta",
        attrs: { "http-equiv": "Content-Security-Policy", content: CONTENT_SECURITY_POLICY },
        injectTo: "head-prepend",
      },
    ],
  };
}

// `npm run dev` serves the UI on 5173 and forwards /api to `hpc-ops serve`, so the
// browser sees one origin and the API needs no CORS settings.
const api = process.env.HPC_OPS_API ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react(), contentSecurityPolicy()],
  server: {
    proxy: { "/api": { target: api, changeOrigin: false } },
  },
  build: {
    // redirect.html is MSAL's sign-in bridge page (see src/auth.ts), built as its own entry.
    rolldownOptions: { input: { main: "index.html", redirect: "redirect.html" } },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
  },
});
