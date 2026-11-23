/**
 * Canvas 页签：本地只读画布 + v3 企业 Canvas。
 *
 * 两层互不依赖：
 * - 传入 ``v2`` 时先用本 run 的归档报告画结构 / 轨迹 / 锚点，不要求登录；
 * - 企业层作用域只来自 v3 会话里已授权的 workspace，URL 的 ``?space=`` 只能在其中选择。
 *   v2 run id 必须先在该空间登记 legacy 映射，企业 Canvas 才会读取归档报告；
 *   没有映射时只解释原因，不猜 scope、不伪造归属。
 */
import { useMemo } from "react";
import { useSearchParams } from "react-router-dom";

import {
  createEnterpriseClient,
  type EnterpriseClient,
  type LegacyMappingListV3,
} from "../../api/enterprise";
import { ApiError } from "../../api/client";
import { useAbortableLoad } from "../../hooks/useAbortableLoad";
import { useEnterpriseAvailability } from "../../hooks/useEnterpriseAvailability";
import { useEnterpriseSession } from "../../hooks/useEnterpriseSession";
import {
  chooseSpace,
  isRunMapped,
  spaceKey,
  workspaceSpaces,
} from "../../lib/canvasScope";
import { errorMessage } from "../../lib/errors";
import { Panel } from "../Panel";
import { RtlCanvasPanel } from "./RtlCanvasPanel";
import { V2CanvasPanel, type V2CanvasProps } from "./V2CanvasPanel";

interface CanvasTabProps {
  runId: string;
  attempt?: number;
  /** 测试注入；默认同源 v3 客户端（Cookie 会话 + CSRF）。 */
  client?: EnterpriseClient;
  /** 运行详情已知时传入：先渲染本地只读画布，企业画布作为附加层。 */
  v2?: V2CanvasProps;
}

interface ScopedMappings {
  scope: string;
  list: LegacyMappingListV3;
}

export function CanvasTab({ v2, ...enterprise }: CanvasTabProps) {
  // 企业服务不可用（探测失败）时不渲染企业层：只保留本 run 的只读视图，
  // 不摆"未部署"占位面板。没有 Provider 的组件测试按"可用"处理，行为不变。
  const availability = useEnterpriseAvailability();
  if (availability !== "available") {
    return v2 === undefined ? null : <V2CanvasPanel {...v2} />;
  }
  if (v2 === undefined) {
    return <EnterpriseCanvasTab {...enterprise} />;
  }
  return (
    <div className="stack">
      <V2CanvasPanel {...v2} />
      <EnterpriseCanvasTab {...enterprise} />
    </div>
  );
}

function EnterpriseCanvasTab({ runId, attempt = 1, client: injected }: CanvasTabProps) {
  const client = useMemo(() => injected ?? createEnterpriseClient(), [injected]);
  const session = useEnterpriseSession(client);
  const [params, setParams] = useSearchParams();

  const spaces = useMemo(() => workspaceSpaces(session.spaces), [session.spaces]);
  const space = chooseSpace(spaces, params.get("space"));
  const scope = space === null ? "" : spaceKey(space);

  // 把“查询时用的空间”一起返回：切换空间时旧结果不能当成新空间的结论。
  const mappings = useAbortableLoad<ScopedMappings | null>(
    async (signal) => {
      if (space === null) {
        return null;
      }
      const list = await client.legacyRuns(space, signal);
      return { scope, list };
    },
    [client, scope],
  );

  const resolved = mappings.data !== null && mappings.data.scope === scope
    ? mappings.data.list
    : null;
  const mapped = isRunMapped(resolved, runId);

  if (session.loading && session.data === null) {
    return (
      <Panel title="Enterprise canvas (read-only)" hint="Structure and trajectory come from the enterprise API.">
        <p className="muted">Loading the enterprise session…</p>
      </Panel>
    );
  }

  if (session.needsLogin) {
    return (
      <Panel title="Enterprise canvas (read-only)" hint="Canvas is served by the enterprise (v3) API.">
        <p className="muted">
          Sign in with your enterprise account to read this run's structure and trajectory. Nothing
          is drawn before the session is verified.
        </p>
        <button type="button" className="button" onClick={() => session.login()}>
          Sign in with SSO
        </button>
      </Panel>
    );
  }

  if (session.error) {
    const failure = session.error;
    const notDeployed =
      failure instanceof ApiError && (failure.status === 502 || failure.status === 503);
    return (
      <Panel
        title="Enterprise canvas (read-only)"
        hint={
          notDeployed
            ? "The enterprise (v3) API is not deployed on this instance."
            : "The enterprise session could not be read."
        }
      >
        {notDeployed ? (
          <>
            <p className="muted">
              The enterprise service is not available on this instance. This page is read-only: the
              run overview above reads this run's archived report without the enterprise layer.
            </p>
            <details className="canvas-fold">
              <summary>Technical detail</summary>
              <p className="muted mono">
                /api/v3 answered {failure.status} ({failure.code}): {failure.message}
              </p>
            </details>
          </>
        ) : (
          <p className="inline-error">{errorMessage(failure)}</p>
        )}
      </Panel>
    );
  }

  if (space === null) {
    return (
      <Panel title="Enterprise canvas (read-only)" hint="Canvas needs a workspace scope.">
        <p className="muted">
          This account has no workspace-scoped grant. Canvas reads one project workspace at a time;
          ask a project administrator for membership.
        </p>
        <button type="button" className="button" onClick={session.refresh}>
          Reload session
        </button>
      </Panel>
    );
  }

  const selectSpace = (next: string) => {
    const merged = new URLSearchParams(params);
    merged.set("space", next);
    setParams(merged, { replace: true });
  };

  return (
    <div className="stack">
      <Panel
        title="Enterprise scope"
        hint="A v2 run is visible to Canvas only after it is mapped to the selected workspace."
        actions={
          <button
            type="button"
            className="button"
            onClick={mappings.refresh}
            disabled={mappings.loading}
          >
            {mappings.loading ? "Checking…" : "Re-check mapping"}
          </button>
        }
      >
        <div className="row">
          {spaces.length > 1 ? (
            <label>
              <span>Workspace </span>
              <select value={scope} onChange={(event) => selectSpace(event.target.value)}>
                {spaces.map((item) => {
                  const key = spaceKey(item);
                  return (
                    <option key={key} value={key}>
                      {key}
                    </option>
                  );
                })}
              </select>
            </label>
          ) : (
            <span className="badge badge-muted">{scope}</span>
          )}
          <span className="muted">attempt {attempt}</span>
          <span className="muted mono">{runId}</span>
        </div>
        {mappings.error ? <p className="inline-error">{errorMessage(mappings.error)}</p> : null}
        {!mappings.error && resolved === null ? (
          <p className="muted">Checking where this run lives in the enterprise API…</p>
        ) : null}
        {!mappings.error && resolved !== null && !mapped ? (
          <p className="inline-error">
            This run is not mapped to {scope}. Canvas never guesses a scope: map the run to this
            workspace first, then re-check.
          </p>
        ) : null}
        {mapped ? (
          <p className="muted">
            Run is mapped to this workspace; the panel below reads the archived report only.
          </p>
        ) : null}
      </Panel>

      {mapped ? (
        <RtlCanvasPanel client={client} space={space} runId={runId} attempt={attempt} />
      ) : null}
    </div>
  );
}
