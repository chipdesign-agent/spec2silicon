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

// 前后端同源：前端只使用相对路径（/api/v3）。
// 开发态由 vite 代理转发；生产态由 scripts/serve_web.py 反代，都不写死地址。
export default defineConfig({
  plugins: [react()],
  define: {
    __BUILD_COMMIT__: JSON.stringify(BUILD_COMMIT),
    __BUILD_TIME__: JSON.stringify(BUILD_TIME),
  },
  server: {
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8001",
    },
  },
  preview: { port: 4173 },
  build: {
    outDir: "dist",
    // schematic/bench 是独立演示页：不声明入口时 `vite build` 只产出 index.html，
    // 容器里的 serve_web.py 会把这两个路径回退成 SPA 404。
    rolldownOptions: {
      output: {
        // 分块后仍按模块依赖顺序初始化，避免跨块引用未初始化的类。
        strictExecutionOrder: true,
        codeSplitting: {
          includeDependenciesRecursively: false,
          groups: [
            { name: "monaco", test: /[/\\]monaco-editor[/\\]/, maxSize: 700_000 },
            { name: "framework", test: /[/\\]node_modules[/\\](react|react-dom|react-router|react-router-dom|scheduler)[/\\]/ },
            { name: "pages", test: /[/\\]src[/\\]pages[/\\]/, maxSize: 600_000 },
            { name: "components", test: /[/\\]src[/\\]components[/\\]/, maxSize: 600_000 },
            { name: "client", test: /[/\\]src[/\\](api|lib)[/\\]/, maxSize: 600_000 },
          ],
        },
      },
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
