/** 入口：先取运行时配置（同源兜底），再挂载 React 应用；API 客户端由 ApiProvider 注入。 */
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { App } from "./App";
import { ApiProvider } from "./api/provider";
import { loadRuntimeConfig } from "./api/runtimeConfig";
import { applyTheme, readThemePreference } from "./components/ConsoleCommands";
import "./tokens.css";
import "./styles.css";

const container = document.getElementById("root");
if (!container) {
  throw new Error("Root element #root is missing from index.html");
}

applyTheme(readThemePreference());

// 读不到 /config.json 时 loadRuntimeConfig 会退回同源，不会阻断启动。
void loadRuntimeConfig().then((config) => {
  createRoot(container).render(
    <StrictMode>
      <ApiProvider apiBaseUrl={config.apiBaseUrl}>
        <App />
      </ApiProvider>
    </StrictMode>,
  );
});
