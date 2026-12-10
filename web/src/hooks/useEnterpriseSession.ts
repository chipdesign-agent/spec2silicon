/** v3 会话：同源 Cookie 会话的加载、登录跳转与登出。 */
import { useCallback, useMemo } from "react";

import { ApiError } from "../api/shared";
import type { EnterpriseClient, SessionV3, SpaceViewV3 } from "../api/enterprise";
import { loginPageHref } from "../lib/loginRoute";
import { useAbortableLoad, type AsyncState } from "./useAbortableLoad";

export interface EnterpriseSessionState extends AsyncState<SessionV3> {
  /** 401 表示“未登录”，不是服务故障：界面引导登录，不做自动重试。 */
  needsLogin: boolean;
  /** 会话里已授权的空间，直接供空间切换器使用。 */
  spaces: SpaceViewV3[];
  login(returnTo?: string): void;
  signOut(): Promise<void>;
}

export function useEnterpriseSession(client: EnterpriseClient): EnterpriseSessionState {
  const state = useAbortableLoad<SessionV3>((signal) => client.session(signal), [client]);
  const refresh = state.refresh;

  const login = useCallback(
    (returnTo?: string) => {
      const target =
        returnTo ?? `${window.location.pathname}${window.location.search}`;
      window.location.assign(loginPageHref(target));
    },
    [client],
  );

  const signOut = useCallback(async () => {
    try {
      await client.logout();
    } catch (cause) {
      // 会话已经失效时登出返回 401：本地状态仍需清空，再刷新确认。
      if (!(cause instanceof ApiError) || cause.status !== 401) {
        throw cause;
      }
    } finally {
      refresh();
    }
  }, [client, refresh]);

  const needsLogin = state.error instanceof ApiError && state.error.status === 401;

  return useMemo(
    () => ({
      ...state,
      needsLogin,
      spaces: state.data?.spaces ?? [],
      login,
      signOut,
    }),
    [state, needsLogin, login, signOut],
  );
}
