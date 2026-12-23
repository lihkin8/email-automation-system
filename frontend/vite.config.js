import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

export default defineConfig(({ mode }) => {
  // VITE_API_URL comes from the host's environment (the Netlify dashboard) or a
  // local .env file, and is empty when the API serves the frontend. Tests must
  // not depend on a developer's env files, which may point at a live backend.
  const testEnv = { VITE_API_URL: "" };
  const isTest = mode === "test";
  const fileEnv = isTest ? testEnv : loadEnv(mode, process.cwd(), "VITE_");
  const hostEnv = isTest ? {} : process.env;
  const apiUrl = hostEnv.VITE_API_URL ?? fileEnv.VITE_API_URL ?? "";
  // The backend that `npm run dev` forwards API requests to.
  const apiProxy = process.env.DEV_API_PROXY || "http://localhost:8000";
  const proxy = Object.fromEntries(
    ["/api", "/auth", "/track", "/health"].map((prefix) => [`^${prefix}(/|$)`, apiProxy])
  );

  return {
    plugins: [react()],
    resolve: {
      alias: {
        "@": path.resolve(__dirname, "./src"),
      },
    },
    server: {
      port: 5173,
      open: false,
      proxy,
    },
    preview: {
      port: 4173,
    },
    build: {
      outDir: "dist",
      sourcemap: false,
    },
    define: {
      "import.meta.env.VITE_API_URL": JSON.stringify(apiUrl),
    },
    test: {
      globals: true,
      environment: "jsdom",
      setupFiles: "./src/setupTests.js",
      css: true,
      env: testEnv,
    },
  };
});
