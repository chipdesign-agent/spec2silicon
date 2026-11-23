/** API 上下文：统一提供带 token 的客户端与登录/登出动作。 */
import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";

import { createClient, type ApiClient } from "./client";
import { clearToken, readToken, writeToken } from "./session";

export const DEFAULT_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000").trim();

interface ApiContextValue {
  client: ApiClient;
  baseUrl: string;
  token: string;
  /** 上一次 token 是否因为 401 被服务端拒绝（用于提示用户重新输入）。 */
  tokenRejected: boolean;
  setToken: (token: string) => void;
  signOut: () => void;
}

const ApiContext = createContext<ApiContextValue | null>(null);

export function ApiProvider({ children }: { children: ReactNode }) {
  const [token, setTokenState] = useState<string>(() => readToken());
  const [tokenRejected, setTokenRejected] = useState(false);

  const setToken = useCallback((next: string) => {
    writeToken(next);
    setTokenState(next);
    setTokenRejected(false);
  }, []);

  const signOut = useCallback(() => {
    clearToken();
    setTokenState("");
    setTokenRejected(false);
  }, []);

  // 401 时清空本地 token：服务端拒绝的值留着只会反复失败。
  const rejectToken = useCallback(() => {
    clearToken();
    setTokenState("");
    setTokenRejected(true);
  }, []);

  const client = useMemo(
    () => createClient({ baseUrl: DEFAULT_BASE_URL, token, onUnauthorized: rejectToken }),
    [token, rejectToken],
  );

  const value = useMemo<ApiContextValue>(
    () => ({ client, baseUrl: client.baseUrl, token, tokenRejected, setToken, signOut }),
    [client, token, tokenRejected, setToken, signOut],
  );

  return <ApiContext.Provider value={value}>{children}</ApiContext.Provider>;
}

export function useApi(): ApiContextValue {
  const value = useContext(ApiContext);
  if (!value) {
    throw new Error("useApi must be used inside <ApiProvider>");
  }
  return value;
}
