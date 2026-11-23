import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// 前后端分离：UI 通过 VITE_API_BASE_URL 访问 v2 API，不在构建期写死 token。
export default defineConfig({
  plugins: [react()],
  server: { port: 5173 },
  preview: { port: 4173 },
  build: { outDir: "dist" },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
