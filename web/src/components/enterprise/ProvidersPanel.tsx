/**
 * 模型提供方列表（v3）：数据库优先于 .env，保存后下一次运行生效。
 *
 * 边界：
 * - 密钥不回显：响应只有末四位，编辑时留空表示沿用旧密文；
 * - 端点地址由服务端再过一次出站策略（https/私网/白名单），前端不做地址判断；
 * - 删除默认项不会自动改选，解析回落到 .env，因此列表里明确标注 default；
 * - 删除是不可撤销的配置变更，先让用户二次确认；
 * - 写入门槛与设置页一致：``writable=false`` 时禁用全部按钮。
 */
import { useEffect, useRef, useState, type FormEvent } from "react";

import type { EnterpriseClient, ProviderListV3 } from "../../api/enterprise";
import { useEnterpriseAction, type NotifyFn } from "../../hooks/useEnterpriseAction";
import { Panel } from "../Panel";
import { useT } from "../../i18n/I18nContext";

interface ProvidersPanelProps {
  client: EnterpriseClient;
  tenant: string;
  data: ProviderListV3;
  onChanged: () => void;
  notify: NotifyFn;
}

export function ProvidersPanel({ client, tenant, data, onChanged, notify }: ProvidersPanelProps) {
  const t = useT();
  const action = useEnterpriseAction(notify);
  const [providerId, setProviderId] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [target, setTarget] = useState("");
  const [revision, setRevision] = useState(0);
  const pending = useRef<AbortController | null>(null);
  useEffect(() => () => pending.current?.abort(), []);

  async function run(task: (signal: AbortSignal) => Promise<string>) {
    if (pending.current && !pending.current.signal.aborted) return false;
    const controller = new AbortController();
    pending.current = controller;
    try {
      return await action.run(async () => {
        const message = await task(controller.signal);
        controller.signal.throwIfAborted();
        return message;
      });
    } finally {
      if (pending.current === controller) pending.current = null;
    }
  }
  const [model, setModel] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [makeDefault, setMakeDefault] = useState(false);
  const [enabled, setEnabled] = useState(true);
  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState(false);

  const disabled = !data.writable || action.pending;

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const id = providerId.trim().toLowerCase();
    const key = apiKey.trim();
    setApiKey("");
    const ok = await run(async (signal) => {
      const record = await client.putProvider(tenant, id, {
        ...(data.managed ? { target_id: target, expected_revision: revision } : { base_url: baseUrl.trim() }),
        model: model.trim(),
        api_key: key || undefined,
        display_name: displayName.trim() === "" ? undefined : displayName.trim(),
        enabled,
        make_default: makeDefault,
      }, signal);
      return `Provider saved: ${record.provider_id}`;
    });
    if (ok) {
      setApiKey("");
      setFormOpen(false);
      onChanged();
    }
  };

  const openNew = () => {
    setProviderId("");
    setDisplayName("");
    setBaseUrl("");
    setTarget("");
    setRevision(0);
    setModel("");
    setApiKey("");
    setMakeDefault(false);
    setEnabled(true);
    setEditing(false);
    setFormOpen(true);
  };

  const setDefault = async (id: string, version: number) => {
    const ok = await run(async (signal) => {
      await client.setDefaultProvider(tenant, id, version, signal);
      return `Default provider: ${id}`;
    });
    if (ok) {
      onChanged();
    }
  };

  const remove = async (id: string, version: number) => {
    if (
      !window.confirm(
        `Delete provider ${id}? New requests using this provider will be refused.`,
      )
    ) {
      return;
    }
    const ok = await run(async (signal) => {
      const result = await client.deleteProvider(tenant, id, version, signal);
      return `Provider ${result.detail}: ${id}`;
    });
    if (ok) {
      onChanged();
    }
  };

  return (
    <Panel
      title="Organization Models"
      hint="Company credentials are only used when an approved organization model is explicitly selected."
      actions={<button type="button" className="button" disabled={disabled} onClick={openNew}>{t("model.add")}</button>}
    >
      {data.items.length === 0 ? (
        <p className="muted">{t("model.providersEmpty")}</p>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>Provider</th>
              <th>Endpoint</th>
              <th>Model</th>
              <th>Revision</th>
              <th>Key</th>
              <th>State</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {data.items.map((item) => (
              <tr key={item.provider_id}>
                <td>
                  <strong>{item.provider_id}</strong>
                  {item.display_name ? <div className="muted">{item.display_name}</div> : null}
                </td>
                <td className="mono">{item.target_id ?? (item.base_url || "Approval required")}</td>
                <td className="mono">{item.model}{item.protocol ? ` · ${item.protocol}` : ""}</td>
                <td className="mono">{item.revision}</td>
                <td className="mono">{data.managed ? (item.target_id ? "Stored" : "Legacy / unbound") : item.api_key_hint || "not set"}</td>
                <td>
                  {item.is_default ? "default" : "idle"} · {item.enabled ? "enabled" : "disabled"}
                  {data.managed ? item.verified_at ? " · verified" : " · not verified" : null}
                </td>
                <td>
                  <button type="button" className="button" disabled={disabled} onClick={() => {
                    setProviderId(item.provider_id);
                    setDisplayName(item.display_name ?? "");
                    setBaseUrl(item.base_url);
                    setTarget(item.target_id ?? "");
                    setRevision(item.revision);
                    setModel(item.model);
                    setApiKey("");
                    setMakeDefault(false);
                    setEnabled(item.enabled);
                    setEditing(true);
                    setFormOpen(true);
                  }}>{t("common.edit")}</button>
                  <button
                    type="button"
                    className="button"
                    disabled={disabled || item.is_default || !item.enabled || Boolean(data.managed && !item.verified_at)}
                    onClick={() => void setDefault(item.provider_id, item.revision)}
                  >
                    {data.managed ? "Set CLI default" : t("model.setDefault")}
                  </button>
                  {data.managed && <button type="button" className="button" disabled={disabled || !item.enabled || !item.base_url}
                    onClick={async () => {
                      if (!window.confirm("Send a short test prompt? The provider may charge for this request.")) return;
                      if (await run(async (signal) => {
                        await client.testProvider(tenant, item.provider_id, item.revision, signal);
                        return "Organization model generation verified";
                      })) onChanged();
                    }}>Test generation</button>}
                  <button
                    type="button"
                    className="button"
                    disabled={disabled}
                    onClick={() => void remove(item.provider_id, item.revision)}
                  >
                    {t("common.delete")}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {formOpen ? <form className="model-provider-form" onSubmit={onSubmit}>
        <h3>{editing ? t("model.edit") : t("model.new")}</h3>
        <label>
          {t("model.providerId")}
          <input
            value={providerId}
            disabled={disabled || editing}
            placeholder="qwen"
            spellCheck={false}
            onChange={(event) => setProviderId(event.target.value)}
          />
        </label>
        <label>
          {t("model.displayName")}
          <input
            value={displayName}
            disabled={disabled}
            onChange={(event) => setDisplayName(event.target.value)}
          />
        </label>
        {data.managed ? <label>Approved target
          <select required value={target} disabled={disabled} onChange={(event) => { setTarget(event.target.value); setApiKey(""); }}>
            <option value="">Select an approved target</option>
            {data.targets?.map((item) => <option key={item.target_id} value={item.target_id}>{item.target_id} · {item.protocol}</option>)}
          </select>
        </label> : <label>
          {t("model.baseUrl")}
          <input
            value={baseUrl}
            disabled={disabled}
            placeholder="https://api.example.com/v1"
            spellCheck={false}
            onChange={(event) => setBaseUrl(event.target.value)}
          />
        </label>}
        <label>
          {t("model.model")}
          <input
            value={model}
            disabled={disabled}
            spellCheck={false}
            onChange={(event) => setModel(event.target.value)}
          />
        </label>
        <label>
          {t("model.apiKey")}
          <input
            type="password"
            autoComplete="new-password"
            value={apiKey}
            disabled={disabled}
            placeholder="leave empty to keep the stored key"
            onChange={(event) => setApiKey(event.target.value)}
          />
        </label>
        <label className="checkbox">
          <input
            type="checkbox"
            checked={enabled}
            disabled={disabled}
            onChange={(event) => setEnabled(event.target.checked)}
          />
          {t("model.enabled")}
        </label>
        <label className="checkbox">
          <input
            type="checkbox"
            checked={makeDefault}
            disabled={disabled}
            onChange={(event) => setMakeDefault(event.target.checked)}
          />
          {data.managed ? "Make CLI default" : t("model.makeDefault")}
        </label>
        <div className="model-provider-actions">
          <button type="submit" className="button button-primary" disabled={disabled}>{t("model.saveProvider")}</button>
          <button type="button" className="button" onClick={() => { setApiKey(""); setFormOpen(false); }}>{t("common.cancel")}</button>
        </div>
        <details className="model-policy">
          <summary>{t("model.providerSecurity")}</summary>
          <p>{t("model.providerSecurityText")}</p>
        </details>
      </form> : null}
    </Panel>
  );
}
