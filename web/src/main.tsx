/** 入口：读取运行时配置后挂载 v3 产品；认证由同源 Enterprise session 管理。 */
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { App } from "./App";
import { loadRuntimeConfig } from "./api/runtimeConfig";
import { applyTheme, readThemePreference } from "./components/ConsoleCommands";
import { I18nProvider } from "./i18n/I18nContext";
import "./tokens.css";
import "./styles.css";

const container = document.getElementById("root");
if (!container) {
  throw new Error("Root element #root is missing from index.html");
}

applyTheme(readThemePreference());

// 读不到 /config.json 时 loadRuntimeConfig 会退回同源，不会阻断启动。
void loadRuntimeConfig().then(() => {
  createRoot(container).render(
    <StrictMode>
      <I18nProvider>
        <App />
      </I18nProvider>
    </StrictMode>,
  );
});
