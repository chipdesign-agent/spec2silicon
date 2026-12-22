/** 统一登录页：按服务端 health 展示 SSO、本地开发者账户或无鉴权本地模式。 */
import { useEffect, useMemo, useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";

import { ApiError } from "../api/shared";
import {
  createEnterpriseClient,
  type EnterpriseClient,
  type HealthV3,
} from "../api/enterprise";
import { useAbortableLoad } from "../hooks/useAbortableLoad";
import { safeReturnTo } from "../lib/loginRoute";
import { ChipDesignMark } from "../components/ChipDesignMark";
import { LoginPlanetMark } from "../components/LoginPlanetMark";
import "./LoginPage.css";

interface LoginPageProps {
  /** 测试或嵌入式部署可注入；默认使用与工作区相同的同源企业客户端。 */
  client?: EnterpriseClient;
}

function EyeIcon({ hidden }: { hidden: boolean }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      <path d="M2.5 12s3.4-6 9.5-6 9.5 6 9.5 6-3.4 6-9.5 6-9.5-6-9.5-6Z" />
      <circle cx="12" cy="12" r="2.7" />
      {hidden ? <path d="m4 4 16 16" /> : null}
    </svg>
  );
}

function Spinner() {
  return <span className="auth-spinner" aria-hidden="true" />;
}

function loginFailureMessage(cause: unknown): string {
  if (cause instanceof ApiError) {
    if (cause.status === 401) {
      return "The username or password is incorrect.";
    }
    if (cause.status === 404) {
      return "Developer sign-in is not configured on this server.";
    }
    if (cause.status === 409) {
      return "Developer sign-in is unavailable in the current authentication mode.";
    }
    if (cause.status === 400 || cause.status === 422) {
      return "Check the username and password, then try again.";
    }
    if (cause.status === 429) {
      return "Too many sign-in attempts. Wait a moment and try again.";
    }
  }
  return "We couldn't reach the authentication service. Check the connection and try again.";
}

export function LoginPage({ client: injected }: LoginPageProps) {
  const client = useMemo(() => injected ?? createEnterpriseClient(), [injected]);
  const health = useAbortableLoad<HealthV3>((signal) => client.health(signal), [client]);
  const [params] = useSearchParams();
  const returnTo = safeReturnTo(params.get("return_to"));
  const navigate = useNavigate();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [failure, setFailure] = useState<string | null>(() => params.get("error") ? "SSO sign-in failed or was cancelled. Try again or use Local sign-in." : null);
  const [mustChange, setMustChange] = useState(false);
  const [newPassword, setNewPassword] = useState("");
  const methods = useAbortableLoad(async (signal) => {
    if (typeof client.authMethods !== "function") return null;
    return client.authMethods(signal);
  }, [client]);

  useEffect(() => {
    const previous = document.title;
    document.title = "Sign in · ChipDesign";
    return () => {
      document.title = previous;
    };
  }, []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting) {
      return;
    }
    const nextUsername = username.trim();
    if (!nextUsername || !password) {
      setFailure("Enter your username and password to continue.");
      return;
    }
    setSubmitting(true);
    setFailure(null);
    try {
      if (mustChange) {
        await client.changePassword(password, newPassword);
        setMustChange(false); setPassword(""); setNewPassword("");
        setFailure("Password updated. Sign in again.");
        return;
      }
      const signed = await client.localLogin({ username: nextUsername, password });
      if (signed.restricted) { setMustChange(true); return; }
      setPassword("");
      navigate(returnTo, { replace: true });
    } catch (cause) {
      setPassword("");
      setFailure(loginFailureMessage(cause));
    } finally {
      setSubmitting(false);
    }
  }

  const localReady = methods.data?.local ?? (health.data?.local_login_available && health.data.auth !== "none");
  const oidcReady = methods.data?.sso ?? (health.data?.auth === "oidc" && health.data.oidc_configured);

  return (
    <main className="auth-page">
      <LoginPlanetMark />
      <section className="auth-panel" aria-label="Account access">
        <div className="auth-card" aria-labelledby="login-title" aria-busy={health.loading || submitting}>
          <header className="auth-card-header">
            <span className="auth-brand-mark"><ChipDesignMark /></span>
            <h1 id="login-title" className="auth-wordmark">ChipDesign</h1>
          </header>

          {health.loading && health.data === null && health.error === null ? (
            <div className="auth-state" role="status">
              <Spinner />
              <p>Checking available sign-in methods…</p>
            </div>
          ) : null}

          {health.error !== null ? (
            <div className="auth-state">
              <div className="auth-alert auth-alert-error" role="alert">
                <strong>Sign-in service unavailable</strong>
                <p>We couldn't check this server's authentication settings. Confirm the enterprise API is running, then try again.</p>
              </div>
              <button type="button" className="button auth-submit" onClick={health.refresh} disabled={health.loading}>
                {health.loading ? <><Spinner />Retrying…</> : "Retry"}
              </button>
            </div>
          ) : null}

          {health.error === null && health.data !== null && localReady ? (
            <form className="auth-form" onSubmit={submit} noValidate>
              <div className="auth-field">
                <label htmlFor="login-username">Username</label>
                <input
                  id="login-username"
                  name="username"
                  type="text"
                  autoComplete="username"
                  autoCapitalize="none"
                  spellCheck={false}
                  maxLength={64}
                  placeholder="Enter your username"
                  value={username}
                  onChange={(event) => {
                    setUsername(event.target.value);
                    setFailure(null);
                  }}
                  disabled={submitting}
                  required
                  autoFocus
                />
              </div>
              <div className="auth-field">
                <label htmlFor="login-password">Password</label>
                <div className="auth-input-wrap">
                  <input
                    id="login-password"
                    name="password"
                    type={showPassword ? "text" : "password"}
                    autoComplete="current-password"
                    maxLength={1024}
                    placeholder="Enter your password"
                    value={password}
                    onChange={(event) => {
                      setPassword(event.target.value);
                      setFailure(null);
                    }}
                    disabled={submitting}
                    required
                  />
                  <button
                    type="button"
                    className="auth-password-toggle"
                    aria-label={showPassword ? "Hide password" : "Show password"}
                    aria-pressed={showPassword}
                    onClick={() => setShowPassword((visible) => !visible)}
                    disabled={submitting}
                  >
                    <EyeIcon hidden={showPassword} />
                  </button>
                </div>
              </div>

              {mustChange ? <label>New password (at least 12 characters)<input type="password" autoComplete="new-password" minLength={12} value={newPassword} onChange={(e) => setNewPassword(e.target.value)} /></label> : null}
              {failure ? <p className="auth-alert auth-alert-error" role="alert">{failure}</p> : null}

              <button type="submit" className="button button-primary auth-submit" disabled={submitting}>
                {submitting ? <><Spinner />Signing in…</> : mustChange ? "Change initial password" : "Sign in"}
              </button>
            </form>
          ) : null}

          {health.error === null && health.data !== null && oidcReady ? (
            <div className="auth-state">
              <a className="button button-primary auth-submit auth-link" href={client.loginUrl(returnTo)}>
                Continue with SSO
              </a>
            </div>
          ) : null}

          {health.error === null && health.data?.auth === "none" ? (
            <div className="auth-state">
              <div className="auth-alert auth-alert-warning" role="note">
                <strong>Authentication is disabled</strong>
                <p>Every request uses the local development identity. Do not expose this instance to an untrusted network.</p>
              </div>
              <Link className="button button-primary auth-submit auth-link" to={returnTo}>
                Open local workspace
              </Link>
            </div>
          ) : null}

          {health.error === null && health.data?.auth === "local_token" && !localReady ? (
            <div className="auth-state">
              <div className="auth-alert auth-alert-warning" role="note">
                <strong>Developer sign-in is not configured</strong>
                <p>Run the account setup script in the server environment, then restart the service.</p>
              </div>
              <code className="auth-command">python -m scripts.configure_local_dev_login --username &lt;username&gt;</code>
              <button type="button" className="button auth-submit" onClick={health.refresh} disabled={health.loading}>
                {health.loading ? <><Spinner />Checking…</> : "Check again"}
              </button>
            </div>
          ) : null}

          {health.error === null && health.data?.auth === "oidc" && !oidcReady ? (
            <div className="auth-state">
              <div className="auth-alert auth-alert-warning" role="note">
                <strong>SSO is not configured</strong>
                <p>Set the OIDC environment variables on this server, or use a configured local development instance.</p>
              </div>
              <button type="button" className="button auth-submit" onClick={health.refresh} disabled={health.loading}>
                {health.loading ? <><Spinner />Checking…</> : "Check again"}
              </button>
            </div>
          ) : null}

          {health.error === null && health.data !== null
            && health.data.auth !== "oidc"
            && health.data.auth !== "local_token"
            && health.data.auth !== "local"
            && health.data.auth !== "none" ? (
            <div className="auth-state">
              <div className="auth-alert auth-alert-warning" role="note">
                <strong>Sign-in method unavailable</strong>
                <p>This server did not advertise a supported authentication mode. Check the enterprise API health response.</p>
              </div>
            </div>
          ) : null}

        </div>
      </section>
    </main>
  );
}
