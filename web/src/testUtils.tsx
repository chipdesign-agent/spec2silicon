/**
 * 测试工具：为组件提供必要的上下文包裹。
 */
import type { ReactElement, ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";

import type { EnterpriseClient } from "./api/enterprise";
import type { EnterpriseSessionState } from "./hooks/useEnterpriseSession";
import { I18nProvider } from "./i18n/I18nContext";
import type { WorkspaceScope } from "./lib/workspaceLink";
import { ProductSessionContext } from "./components/ProductSessionContext";

interface WrapperOptions {
  scope?: WorkspaceScope | null;
  session?: EnterpriseSessionState;
  client?: EnterpriseClient;
  initialPath?: string;
  lang?: "en" | "zh";
}

export function createWrapper(options: WrapperOptions = {}) {
  const { scope = null, session, client, initialPath = "/", lang = "en" } = options;

  return function Wrapper({ children }: { children: ReactNode }) {
    return (
      <I18nProvider initialLang={lang}>
        <MemoryRouter initialEntries={[initialPath]}>
          {session && client ? (
            <ProductSessionContext.Provider value={{ client: client as EnterpriseClient, session, scope }}>
              {children}
            </ProductSessionContext.Provider>
          ) : children}
        </MemoryRouter>
      </I18nProvider>
    );
  };
}

/** 简单包裹 ReactElement 为带上下文的 JSX */
export function wrapWithProviders(element: ReactElement, options: WrapperOptions = {}): ReactElement {
  const Wrapper = createWrapper(options);
  return <Wrapper>{element}</Wrapper>;
}
