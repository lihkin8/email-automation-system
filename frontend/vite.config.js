import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

export default defineConfig(({ mode }) => {
  // Merge .env files (none committed) with process.env from the host (Netlify
  // dashboard vars land here). loadEnv("", ...) returns ALL vars, then we
  // filter for VITE_*; this is more forgiving than Vite's default lookup,
  // which has bitten us on Netlify builds when process.env arrived late.
  // Tests must not depend on a developer's env files, which may point at a
  // live backend.
  const testEnv = {
    VITE_API_URL: "http://localhost:8000",
    VITE_TRACKING_PIXEL_URL: "http://localhost:8000/track/pixel",
  };
  const isTest = mode === "test";
  const fileEnv = isTest ? testEnv : loadEnv(mode, process.cwd(), "VITE_");
  const hostEnv = isTest ? {} : process.env;
  const apiUrl = hostEnv.VITE_API_URL ?? fileEnv.VITE_API_URL ?? "";
  const pixelUrl =
    hostEnv.VITE_TRACKING_PIXEL_URL ?? fileEnv.VITE_TRACKING_PIXEL_URL ?? "";

  if (!isTest) {
    console.log("[vite] mode =", mode);
    console.log(
      "[vite] VITE_API_URL =",
      apiUrl ? apiUrl : "<EMPTY — bundle will hit the wrong origin>"
    );
    console.log(
      "[vite] VITE_TRACKING_PIXEL_URL =",
      pixelUrl ? pixelUrl : "<EMPTY>"
    );
  }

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
      "import.meta.env.VITE_TRACKING_PIXEL_URL": JSON.stringify(pixelUrl),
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
