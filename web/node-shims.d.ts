/**
 * 只为 vite.config.ts 提供最小的 Node 声明。
 * 项目没有安装 @types/node（离线构建），构建溯源只需要 process.env 与 execSync 两处，
 * 因此在这里声明，避免为一个小功能新增依赖。
 */
declare const process: { env: Record<string, string | undefined> };

declare module "node:child_process" {
  export function execSync(command: string, options: { encoding: "utf8" }): string;
}
