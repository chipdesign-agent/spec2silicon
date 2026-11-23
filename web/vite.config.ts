import react from "@vitejs/plugin-react";
import { execSync } from "node:child_process";
import { defineConfig } from "vitest/config";

// 构建溯源：提交哈希与构建时间写进产物，页脚「About」可见。
// 环境变量优先（容器/CI 里没有 .git 时用 CDA_BUILD_COMMIT / CDA_BUILD_TIME 注入）。
function resolveBuildCommit(): string {
  const injected = (process.env.CDA_BUILD_COMMIT ?? "").trim();
  if (injected) {
    return injected;
  }
  try {
    return execSync("git rev-parse --short HEAD", { encoding: "utf8" }).trim();
  } catch {
    return "unknown";
  }
}

const BUILD_COMMIT = resolveBuildCommit();
const BUILD_TIME = (process.env.CDA_BUILD_TIME ?? "").trim() || new Date().toISOString();

// 前后端分离：UI 通过 VITE_API_BASE_URL 访问 v2 API，不在构建期写死 token。
export default defineConfig({
  plugins: [react()],
  define: {
    __BUILD_COMMIT__: JSON.stringify(BUILD_COMMIT),
    __BUILD_TIME__: JSON.stringify(BUILD_TIME),
  },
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
