/** 设置页：查看 API 地址与鉴权模式，替换或清除 sessionStorage 里的 token。 */
import { useState, type FormEvent } from "react";

import { apiBaseLabel, useApi } from "../api/provider";
import { BUILD_COMMIT, BUILD_TIME } from "../buildInfo";
import { Panel } from "../components/Panel";

export function SettingsPage() {
  const { baseUrl, token, setToken, signOut } = useApi();
  const [value, setValue] = useState("");
  const [message, setMessage] = useState<string | null>(null);

  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const next = value.trim();
    if (!next) {
      setMessage("Enter a token value first.");
      return;
    }
    setToken(next);
    setValue("");
    setMessage("Token stored in sessionStorage for this tab.");
  };

  return (
    <div className="stack">
      <Panel title="API" hint="Resolved at runtime from /config.json; empty means same origin.">
        <dl className="kv">
          <dt>Base URL</dt>
          <dd className="mono">{apiBaseLabel(baseUrl)}</dd>
          <dt>Token</dt>
          <dd>{token ? "stored in this tab" : "not set"}</dd>
        </dl>
        <p className="muted">
          The page calls <code>/v2</code> on this origin and the deployment proxies it to the console
          API, so no CORS configuration is needed. If <code>CDA_API_BASE_URL</code> points the page at
          another origin, that origin has to list this page in <code>CHIPDESIGN_V2_CORS_ORIGINS</code>.
        </p>
      </Panel>

      <Panel title="Token" hint="Bearer token for every /v2 route except health.">
        <form className="token-form" onSubmit={onSubmit}>
          <label>
            New token
            <input
              type="password"
              autoComplete="off"
              spellCheck={false}
              value={value}
              onChange={(event) => setValue(event.target.value)}
            />
          </label>
          <button type="submit" className="button">
            Save
          </button>
          <button type="button" className="button" onClick={signOut} disabled={!token}>
            Clear
          </button>
        </form>
        {message ? <p className="muted">{message}</p> : null}
        <p className="muted">
          The token is never written to localStorage and never bundled into the build output.
        </p>
      </Panel>

      <Panel title="About" hint="Build provenance of the running bundle.">
        <dl className="kv">
          <dt>Build commit</dt>
          <dd className="mono">{BUILD_COMMIT}</dd>
          <dt>Build time</dt>
          <dd className="mono">{BUILD_TIME}</dd>
          <dt>API base URL</dt>
          <dd className="mono">{apiBaseLabel(baseUrl)}</dd>
        </dl>
        <p className="muted">
          Built by Vite; the commit and timestamp are injected at build time and can be overridden
          with <code>CDA_BUILD_COMMIT</code> / <code>CDA_BUILD_TIME</code>.
        </p>
      </Panel>
    </div>
  );
}
