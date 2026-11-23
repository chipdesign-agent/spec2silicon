/**
 * Monaco 的本地装配：**不打 CDN**。
 *
 * `@monaco-editor/react` 默认从 jsdelivr 下载 Monaco，离线/内网环境会直接废掉，
 * 也与「依赖走 package.json」的约定冲突。这里改为：
 *
 * * 只 import `editor.api`（核心编辑器），不拉 json/css/html/ts 语言服务；
 * * worker 用 Vite 的 `?worker` 由构建期打包，运行期同源加载；
 * * 语言与主题在同一个 promise 里注册，避免并发重复注册。
 *
 * 本模块只应被动态 import（`RtlViewer` 里的 lazy 组件）引用，保证 Monaco 单独分包。
 */
import type * as Monaco from "monaco-editor";
import EditorWorker from "monaco-editor/editor/editor.worker?worker";

import { registerSystemVerilog } from "./svLanguage";

/** Monaco 模块类型；`RtlViewer`/`CodeEditor` 只依赖这个别名，不直接引包。 */
export type MonacoApi = typeof Monaco;

let pending: Promise<MonacoApi> | null = null;

export function loadMonaco(): Promise<MonacoApi> {
  if (pending !== null) {
    return pending;
  }
  pending = (async () => {
    // Monaco 通过全局 MonacoEnvironment 找 worker factory；必须在创建 editor 前设置。
    (globalThis as unknown as { MonacoEnvironment?: unknown }).MonacoEnvironment = {
      getWorker: () => new EditorWorker(),
    };
    // monaco-editor 0.57 的 exports 映射把 `./*` 指向 `esm/vs/*.js`，
    // 所以子路径要写成 `monaco-editor/editor/editor.api`（不能再带 `esm/vs/` 前缀）。
    const monaco = await import("monaco-editor/editor/editor.api");
    registerSystemVerilog(monaco as unknown as MonacoApi);
    return monaco as unknown as MonacoApi;
  })();
  return pending;
}
