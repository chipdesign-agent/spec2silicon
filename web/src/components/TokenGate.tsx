/**
 * 登录门：先请求公开的 /v2/health，只有服务端确实要求 token 且本地没有时才拦。
 * token 只写 sessionStorage，不进 localStorage、不进构建产物。
 */
import { useState, type FormEvent, type ReactNode } from "react";

import { apiBaseLabel, useApi } from "../api/provider";
import type { HealthView } from "../api/types";
import type { AsyncState } from "../hooks/useAbortableLoad";
import { errorMessage } from "../lib/errors";

interface TokenGateProps {
  health: AsyncState<HealthView>;
  children: ReactNode;
}

export function TokenGate({ health, children }: TokenGateProps) {
  const { baseUrl, token, tokenRejected, setToken } = useApi();
  const [value, setValue] = useState("");
  const [error, setError] = useState<string | null>(null);

  if (health.loading && !health.data) {
    return <main className="centered muted">Contacting the console API at {apiBaseLabel(baseUrl)}…</main>;
  }

  if (!health.data) {
    return (
      <main className="centered">
        <h1>Cannot reach the API</h1>
        <p className="inline-error">{errorMessage(health.error)}</p>
        <p className="muted">
          Check that the console API is running behind this origin (<code>/v2</code> proxy). The
          address is resolved at runtime from <code>/config.json</code>; empty means same origin. It
          is currently <span className="mono">{apiBaseLabel(baseUrl)}</span>.
        </p>
        <button type="button" className="button" onClick={health.refresh}>
          Retry
        </button>
      </main>
    );
  }

  if (health.data.auth !== "token" || token) {
    return <>{children}</>;
  }

  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const next = value.trim();
    if (!next) {
      setError("Enter the token value.");
      return;
    }
    setError(null);
    setToken(next);
  };

  return (
    <main className="centered">
      <h1>API token required</h1>
      <p className="muted">
        <span className="mono">{apiBaseLabel(baseUrl)}</span> protects every <code>/v2</code> route
        except health. The token is kept in <code>sessionStorage</code> and is cleared when this tab
        closes.
      </p>
      {tokenRejected ? (
        <p className="inline-error">The previous token was rejected with HTTP 401. Enter a new one.</p>
      ) : null}
      <form className="token-form" onSubmit={onSubmit}>
        <label>
          Bearer token
          <input
            type="password"
            autoComplete="off"
            spellCheck={false}
            value={value}
            onChange={(event) => setValue(event.target.value)}
          />
        </label>
        <button type="submit" className="button">
          Continue
        </button>
      </form>
      {error ? <p className="inline-error">{error}</p> : null}
    </main>
  );
}
