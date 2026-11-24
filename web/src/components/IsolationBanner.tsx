/** 隔离状态横幅：effective 是真实生效的模式，unsafe 必须显式看见。 */
import type { IsolationDescription } from "../api/types";

interface IsolationBannerProps {
  isolation: IsolationDescription;
}

export function IsolationBanner({ isolation }: IsolationBannerProps) {
  const effective = isolation.effective ?? "unknown";
  const requested = isolation.requested ?? "unknown";
  const unsafe = isolation.unsafe === true;

  return (
    <div className={`isolation ${unsafe || effective !== "docker" ? "isolation-warn" : "isolation-ok"}`}>
      <div className="isolation-main">
        <span className="isolation-title">
          Isolation: <strong>{effective.toUpperCase()}</strong>
          {effective !== requested ? <span className="muted"> (requested {requested})</span> : null}
        </span>
        {unsafe ? (
          <span className="badge badge-bad">UNSAFE: untrusted RTL ran without a sandbox</span>
        ) : null}
      </div>
      {isolation.reason ? <p className="isolation-reason">{isolation.reason}</p> : null}
      <dl className="kv kv-inline">
        {isolation.image ? (
          <>
            <dt>Image</dt>
            <dd>{isolation.image}</dd>
          </>
        ) : null}
        {isolation.docker?.status ? (
          <>
            <dt>Docker</dt>
            <dd>{isolation.docker.status}</dd>
          </>
        ) : null}
        {isolation.location ? (
          <>
            <dt>Location</dt>
            <dd>{isolation.location === "builtin-sandbox" ? "builtin sandbox" : "host-restricted"}</dd>
          </>
        ) : null}
        {isolation.limits ? (
          <>
            <dt>Limits</dt>
            <dd>
              cpus {isolation.limits.cpus ?? "—"} / mem {isolation.limits.memory ?? "—"} / pids{" "}
              {isolation.limits.pids_limit ?? "—"}
            </dd>
          </>
        ) : null}
        {isolation.resources?.profile ? (
          <>
            <dt>Profile</dt>
            <dd>
              {isolation.resources.profile}
              {isolation.resources.timeout_s ? ` · timeout ${isolation.resources.timeout_s}s` : ""}
              {isolation.resources.clamped_by?.length
                ? ` · clamped by ${isolation.resources.clamped_by.join(", ")}`
                : ""}
            </dd>
          </>
        ) : null}
      </dl>
    </div>
  );
}
