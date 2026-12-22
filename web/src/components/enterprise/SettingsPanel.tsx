/**
 * 设置分区（v3）：按服务端目录分组渲染当前值，并按 kind 提交。
 *
 * 边界：
 * - 可写性只看响应里的 ``writable``（鉴权关闭时为 false），不在前端复制角色判断；
 * - 敏感项没有明文：只显示末四位 hint，输入框留空表示"沿用旧值"；
 * - 清除会立即删掉存储值（包括密文），先让用户二次确认；
 * - 保存后由父组件整体刷新，不在这里猜测合并结果；
 * - 目录里没有的键不渲染，前端不能自造设置项。
 */
import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";

import { ApiError } from "../../api/shared";
import { useAbortableLoad } from "../../hooks/useAbortableLoad";

import type {
  EnterpriseClient,
  ModelConnection,
  ModelConnectionWrite,
  SettingSpecV3,
  SettingValueV3,
  SettingViewV3,
  SettingsListV3,
} from "../../api/enterprise";
import { Panel } from "../Panel";
import { useT } from "../../i18n/I18nContext";

const NEW_CONNECTION = { display_name: "", target_id: "", model: "", enabled: true };

export function ModelConnectionsPanel({ client, tenant, subject }: { client: EnterpriseClient; tenant: string; subject: string }) {
  const list = useAbortableLoad(async (signal) => {
    const result = await client.modelConnections(tenant, signal);
    if (result.tenant !== tenant || result.subject !== subject) throw new Error("Model connection identity changed.");
    return result;
  }, [client, tenant, subject]);
  const [existing, setExisting] = useState<ModelConnection>();
  const [draft, setDraft] = useState<typeof NEW_CONNECTION | null>(null);
  const [key, setKey] = useState("");
  const [keyAction, setKeyAction] = useState<ModelConnectionWrite["key_action"]>("replace");
  const [status, setStatus] = useState<{ message: string; error?: boolean; options?: string[] }>();
  const [busy, setBusy] = useState(false);
  const pending = useRef<AbortController | null>(null);
  useEffect(() => () => { pending.current?.abort(); }, []);

  function perform(work: (signal: AbortSignal) => Promise<void>) {
    if (pending.current && !pending.current.signal.aborted) return;
    const controller = new AbortController();
    pending.current = controller;
    setBusy(true);
    setStatus(undefined);
    void work(controller.signal).catch((error: unknown) => {
      if (controller.signal.aborted) return;
      const status = error instanceof ApiError ? ` (HTTP ${error.status})` : "";
      setStatus({ message: `Model operation could not be completed${status}. Refresh and check the saved configuration.`, error: true });
    }).finally(() => {
      if (pending.current === controller) pending.current = null;
      if (!controller.signal.aborted) setBusy(false);
    });
  }

  function edit(row?: ModelConnection) {
    setKey("");
    setExisting(row);
    setKeyAction(row ? "keep" : "replace");
    setDraft(row ? { display_name: row.display_name, target_id: row.target_id, model: row.model, enabled: row.state === "enabled" }
      : { ...NEW_CONNECTION, target_id: list.data?.targets[0]?.target_id ?? "" });
    setStatus(undefined);
  }

  function probe(row: ModelConnection, kind: "models" | "connection" | "generation") {
    if (kind === "generation" && !window.confirm("Send a short test prompt? The provider may charge for this request.")) return;
    perform(async (signal) => {
      const result = await client.probeModelConnection(tenant, row, kind, signal);
      if (signal.aborted) return;
      setStatus(result.state === "generation_verified" ? { message: "Generation verified for this revision." }
        : { message: "Credential reached the approved model endpoint.", options: result.items });
      if (kind === "generation") list.refresh();
    });
  }

  const selectedTarget = list.data?.targets.find((target) => target.target_id === draft?.target_id);
  const targetsFor = (row: ModelConnection) => list.data?.targets.find((target) => target.target_id === row.target_id);
  return <Panel title="My AI Connections" hint="A workspace uses your verified default unless you deliberately select another model.">
    {list.loading && !list.data ? <p>Loading connections…</p> : null}
    {list.error ? <p role="alert">Personal connections are unavailable. <button type="button" onClick={list.refresh}>Retry</button></p> : null}
    {!list.error && list.data?.enabled === false ? <p>Personal AI connections are disabled on this instance.</p> : null}
    {!list.error && list.data?.enabled ? <>
      <button type="button" className="button" disabled={busy || !list.data.targets.length} onClick={() => edit()}>Add connection</button>
      {!list.data.targets.length ? <p>No model targets have been approved by the deployment administrator.</p> : null}
      {!list.data.items.length ? <p>No personal AI connections.</p> : null}
      <ul>{list.data.items.map((row) => <li key={row.connection_id}>
        <strong>{row.display_name}</strong> · {row.target_id} · {row.protocol} · {row.model} · revision {row.revision}
        <p>{row.state !== "enabled" ? "Disabled" : !row.secret_present ? "No key saved" : row.verified ? "Verified" : "Saved · not verified"}{row.is_default ? " · Default" : ""}</p>
        <button type="button" className="button" disabled={busy} onClick={() => edit(row)}>Edit</button>{" "}
        <button type="button" className="button" disabled={busy || !row.secret_present || row.state !== "enabled" || !targetsFor(row)?.discover_models} onClick={() => probe(row, "models")}>Refresh models</button>{" "}
        <button type="button" className="button" disabled={busy || !row.secret_present || row.state !== "enabled" || !targetsFor(row)?.discover_models} onClick={() => probe(row, "connection")}>Test connection</button>{" "}
        <button type="button" className="button" disabled={busy || !row.secret_present || row.state !== "enabled" || !targetsFor(row)} onClick={() => probe(row, "generation")}>Test generation</button>{" "}
        <button type="button" className="button" disabled={busy || (!row.is_default && !row.verified)} onClick={() => perform(async (signal) => {
          await client.setDefaultModelConnection(tenant, row.is_default ? null : row, signal);
          if (!signal.aborted) list.refresh();
        })}>{row.is_default ? "Clear default" : "Set default"}</button>{" "}
        <button type="button" className="button" disabled={busy} onClick={() => {
          if (!window.confirm("Delete this connection and remove its saved key?")) return;
          perform(async (signal) => {
            await client.deleteModelConnection(tenant, row, signal);
            if (!signal.aborted) { setDraft(null); setKey(""); list.refresh(); }
          });
        }}>Delete</button>
      </li>)}</ul>
      {draft && <form className="model-provider-form" onSubmit={(event) => {
        event.preventDefault();
        const value = key;
        setKey("");
        perform(async (signal) => {
          await client.saveModelConnection(tenant, { ...draft, key_action: keyAction, api_key: keyAction === "replace" ? value : undefined }, existing, signal);
          if (!signal.aborted) { setDraft(null); setStatus({ message: "Connection saved. Test generation before using this revision." }); list.refresh(); }
        });
      }}>
        <h3>{existing ? "Edit connection" : "New connection"}</h3>
        <label>Display name <input required maxLength={120} value={draft.display_name} onChange={(e) => setDraft({ ...draft, display_name: e.target.value })} /></label>
        <label>Approved target <select required value={draft.target_id} onChange={(e) => { setKey(""); setKeyAction("replace"); setDraft({ ...draft, target_id: e.target.value, model: "" }); }}>
          <option value="">Select an approved target</option>{list.data.targets.map((target) => <option key={target.target_id} value={target.target_id}>{target.target_id} · {target.protocol}</option>)}
        </select></label>
        <label>Model <input required maxLength={200} list="personal-approved-models" value={draft.model} onChange={(e) => setDraft({ ...draft, model: e.target.value })} /></label>
        <datalist id="personal-approved-models">{selectedTarget?.models.map((model) => <option key={model} value={model} />)}</datalist>
        <label>Credential <select value={keyAction} onChange={(e) => { setKey(""); setKeyAction(e.target.value as ModelConnectionWrite["key_action"]); }}>
          {existing?.target_id === draft.target_id && <option value="keep">Keep saved key</option>}
          <option value="replace">Replace key</option><option value="clear">Clear key</option>
        </select></label>
        {keyAction === "replace" && <label>New API key <input required type="password" autoComplete="new-password" maxLength={512} value={key} onChange={(e) => setKey(e.target.value)} /></label>}
        <label><input type="checkbox" checked={draft.enabled} onChange={(e) => setDraft({ ...draft, enabled: e.target.checked })} /> Enabled</label>
        <div className="model-provider-actions"><button className="button button-primary" disabled={busy || !selectedTarget}>Save connection</button>
          <button type="button" className="button" onClick={() => { setKey(""); setDraft(null); }}>Cancel</button></div>
      </form>}
    </> : null}
    {status && <div role={status.error ? "alert" : "status"}><p>{status.message}</p>
      {status.options && <ul>{status.options.map((item) => <li key={item}>{item}</li>)}</ul>}</div>}
  </Panel>;
}

export const SECTION_TITLES: Record<SettingSpecV3["section"], string> = {
  connection: "My connection",
  llm: "Model",
  backend: "Execution backend",
  resources: "Resource profile",
  tokens: "Users and tokens",
  identity: "Identity / OIDC",
};

export const SECTION_HINTS: Record<SettingSpecV3["section"], string> = {
  connection: "Only your own row: the server takes the owner from the session, not from this form.",
  llm: "Tenant-wide runtime limits. Company models must be selected explicitly in the workspace.",
  backend: "Container image and isolation for real simulation runs.",
  resources: "Presets are capped by the server-side limits; this page cannot raise them.",
  tokens: "Quotas for issued service tokens, including the recovery window.",
  identity: "OIDC identity provider configuration; use the connection test to verify reachability.",
};

interface SettingRowProps {
  spec: SettingSpecV3;
  current: SettingViewV3 | undefined;
  writable: boolean;
  busy: boolean;
  onSave: (key: string, value: SettingValueV3) => Promise<void>;
  onClear: (key: string) => Promise<void>;
}

function displayValue(spec: SettingSpecV3, current: SettingViewV3 | undefined): string {
  if (current === undefined) {
    return "not set";
  }
  if (current.is_secret) {
    return current.hint === "" ? "not set" : `••••${current.hint.replace(/^•+/, "")}`;
  }
  if (current.value === null) {
    return "not set";
  }
  if (spec.kind === "bool") {
    return current.value ? "enabled" : "disabled";
  }
  return String(current.value);
}

function SettingRow({ spec, current, writable, busy, onSave, onClear }: SettingRowProps) {
  const t = useT();
  const initial = spec.kind === "bool" ? "" : current?.is_secret ? "" : String(current?.value ?? "");
  const [draft, setDraft] = useState(initial);
  const [choice, setChoice] = useState(String(current?.value ?? spec.choices[0] ?? ""));
  const [flag, setFlag] = useState(String(current?.value ?? true));

  const disabled = !writable || busy;
  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (spec.kind === "bool") {
      await onSave(spec.key, flag === "true");
      return;
    }
    if (spec.choices.length > 0) {
      await onSave(spec.key, choice);
      return;
    }
    if (spec.kind === "int") {
      const parsed = Number.parseInt(draft, 10);
      if (Number.isNaN(parsed)) {
        return;
      }
      await onSave(spec.key, parsed);
      return;
    }
    const text = draft.trim();
    if (text === "" && !current?.is_secret) {
      return;
    }
    await onSave(spec.key, text);
  };

  return (
    <form className="setting-row" onSubmit={onSubmit}>
      <div className="setting-row-head">
        <strong>{spec.title}</strong>
        <span className="muted mono">{spec.key}</span>
        <details className="setting-help">
          <summary>{t("model.help")}</summary>
          <p>{spec.description}</p>
        </details>
      </div>
      <div className="setting-row-controls">
        {spec.kind === "bool" ? (
          <select
            aria-label={spec.title}
            value={flag}
            disabled={disabled}
            onChange={(event) => setFlag(event.target.value)}
          >
            <option value="true">enabled</option>
            <option value="false">disabled</option>
          </select>
        ) : spec.choices.length > 0 ? (
          <select
            aria-label={spec.title}
            value={choice}
            disabled={disabled}
            onChange={(event) => setChoice(event.target.value)}
          >
            {spec.choices.map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </select>
        ) : (
          <input
            aria-label={spec.title}
            type={spec.secret ? "password" : spec.kind === "int" ? "number" : "text"}
            autoComplete="off"
            spellCheck={false}
            min={spec.min_value ?? undefined}
            max={spec.max_value ?? undefined}
            maxLength={spec.kind === "int" ? undefined : spec.max_length}
            placeholder={
              spec.secret && current?.is_secret
                ? "leave empty to keep the stored key"
                : displayValue(spec, current)
            }
            value={draft}
            disabled={disabled}
            onChange={(event) => setDraft(event.target.value)}
          />
        )}
        <button type="submit" className="button" disabled={disabled}>
          {t("common.save")}
        </button>
        <button
          type="button"
          className="button"
          disabled={disabled || current === undefined}
          onClick={() => {
            if (!window.confirm(`Clear ${spec.title}? The stored value is removed immediately.`)) {
              return;
            }
            void onClear(spec.key);
          }}
        >
          {t("model.clear")}
        </button>
      </div>
      {spec.secret ? <span className="setting-secret-status muted">
        {t("model.stored")}: {current?.is_secret && current.hint ? displayValue(spec, current) : t("model.notSet")}{current ? ` · rev ${current.revision}` : ""}
      </span> : null}
    </form>
  );
}

interface SettingsSectionProps {
  data: SettingsListV3;
  section: SettingSpecV3["section"];
  busy: boolean;
  onSave: (key: string, value: SettingValueV3) => Promise<void>;
  onClear: (key: string) => Promise<void>;
}

export function SettingsSection({ data, section, busy, onSave, onClear }: SettingsSectionProps) {
  const t = useT();
  const specs = useMemo(
    () => data.catalog.filter((spec) => spec.section === section),
    [data.catalog, section],
  );
  const values = useMemo(() => {
    const map = new Map<string, SettingViewV3>();
    for (const item of data.items) {
      map.set(item.key, item);
    }
    return map;
  }, [data.items]);

  if (specs.length === 0) {
    return null;
  }

  return (
    <Panel title={t({ connection: "model.connection", llm: "model.model", backend: "model.backend",
      resources: "model.resources", tokens: "model.tokens", identity: "model.identity" }[section])}>
      <div className="stack">
        {specs.map((spec) => (
          <SettingRow
            key={spec.key}
            spec={spec}
            current={values.get(spec.key)}
            writable={data.writable}
            busy={busy}
            onSave={onSave}
            onClear={onClear}
          />
        ))}
      </div>
    </Panel>
  );
}
