/// <reference types="vitest/config" />
import { fileURLToPath, URL } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  server: {
    // The API has no CORS: in development the browser talks to Vite, which forwards to Django.
    proxy: { "/graphql": "http://localhost:8000" },
  },
  preview: {
    proxy: { "/graphql": "http://localhost:8000" },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
    // The Playwright smoke in e2e/ runs with `npm run e2e`, not with Vitest.
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
