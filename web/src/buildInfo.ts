/**
 * 构建溯源：提交哈希与构建时间由 vite.config.ts 在构建期注入（见 define）。
 * 环境变量 CDA_BUILD_COMMIT / CDA_BUILD_TIME 可覆盖；都没有时显示 unknown。
 */
declare const __BUILD_COMMIT__: string;
declare const __BUILD_TIME__: string;

function read(value: unknown, fallback: string): string {
  return typeof value === "string" && value.trim() !== "" ? value.trim() : fallback;
}

export const BUILD_COMMIT = read(typeof __BUILD_COMMIT__ === "undefined" ? "" : __BUILD_COMMIT__, "unknown");
export const BUILD_TIME = read(typeof __BUILD_TIME__ === "undefined" ? "" : __BUILD_TIME__, "unknown");

/** 页脚/关于区展示用的一行文本，不包含路径与主机名。 */
export const BUILD_LABEL = `build ${BUILD_COMMIT} · ${BUILD_TIME}`;
