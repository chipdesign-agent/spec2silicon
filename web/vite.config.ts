import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// 前后端分离：UI 通过 VITE_API_BASE_URL 访问 v2 API，不在构建期写死 token。
export default defineConfig({
  plugins: [react()],
  server: { port: 5173 },
  preview: { port: 4173 },
  build: {
    outDir: "dist",
    // schematic/bench 是独立演示页：不声明入口时 `vite build` 只产出 index.html，
    // 容器里的 serve_web.py 会把这两个路径回退成 SPA 404。
    rollupOptions: {
      input: {
        main: "index.html",
        schematic: "schematic.html",
        bench: "bench.html",
      },
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
