/**
 * 提交页：设计选择 + 需求 + RTL 三态 + 高级选项。
 *
 * 客户端校验与 ``WorkflowOptionsV2`` 的联动规则一一对应，但只是提前拦截；
 * 服务端返回的 422 仍然按原样展示，不做二次改写。
 *
 * 两个预填入口：``?design=<id>`` 只换设计；``?from=<run_id>`` 从已存档的请求
 * 还原整份配置。两者都只是「复制」，不会与被克隆的运行建立任何联动。
 */
import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";

import { ApiError } from "../api/client";
import { useApi } from "../api/provider";
import type { DesignConfiguration, DesignId, DesignView } from "../api/types";
import { BundleEditor } from "../components/BundleEditor";
import { DesignCard } from "../components/DesignCard";
import { EnterpriseRunPanel } from "../components/EnterpriseRunPanel";
import { readRunDraft, writeRunDraft } from "../lib/runDraft";
import { CoveragePolicyFields } from "../components/CoveragePolicyFields";
import { MutationPolicyFields } from "../components/MutationPolicyFields";
import { Panel } from "../components/Panel";
import { useDesigns } from "../hooks/useDesigns";
import { useCapabilities } from "../hooks/useHealth";
import { errorHint, errorMessage } from "../lib/errors";
import {
  MAX_FORMAL_TASKS,
  MAX_INLINE_RTL_BYTES,
  REQUIREMENT_MAX_CHARS,
  buildRequest,
  consoleForm,
  defaultParameters,
  formFromRequest,
  initialForm,
  isDesignId,
  requestedStages,
  registeredCapability,
  utf8ByteLength,
  validateForm,
  validateCapabilities,
  type RunFormState,
} from "../lib/options";

/** 复制来源的加载状态：只有 ready 才代表表单真的被填过。 */
type CloneState =
  | { phase: "idle" }
  | { phase: "loading"; runId: string }
  | { phase: "ready"; runId: string }
  | { phase: "missing"; runId: string }
  | { phase: "error"; runId: string; message: string };

const STEPS = ["Select design", "RTL source", "Additional information", "Confirm"] as const;

export function NewRunPage({ enterpriseEnabled = false }: { enterpriseEnabled?: boolean }) {
  const { client } = useApi();
  const navigate = useNavigate();
  const designs = useDesigns(client);
  const capabilities = useCapabilities(client);
  const declared = capabilities.loading || capabilities.error ? null : capabilities.data;
  const [params, setParams] = useSearchParams();

  // ?design= 只认已知 id；?from= 优先，因为它携带的是完整请求。
  const designParam = params.get("design")?.trim() ?? "";
  const requestedDesign = designParam && isDesignId(designParam) ? designParam : null;
  const fromId = params.get("from")?.trim() || null;

  const [form, setForm] = useState<RunFormState>(() => {
    const initial = requestedDesign ? initialForm(requestedDesign) : initialForm();
    if (!fromId && params.get("verification_package") === "enhanced-v1") {
      return { ...initial, verificationPackage: "enhanced-v1", formalTasks: [] };
    }
    return initial;
  });
  const [clone, setClone] = useState<CloneState>(() =>
    fromId ? { phase: "loading", runId: fromId } : { phase: "idle" },
  );
  const consoleEnabled = declared?.features.console_wizard === true;
  const expert = params.get("mode") === "expert";
  const wizard = consoleEnabled && !expert;
  const [step, setStep] = useState(requestedDesign && !fromId ? 2 : 1);
  const [draftSaved, setDraftSaved] = useState(true);
  const restored = useRef(false);
  const [draftReady, setDraftReady] = useState(false);
  const requestForm = useMemo(() => consoleEnabled ? consoleForm(form) : form, [consoleEnabled, form]);
  useEffect(() => {
    if (!consoleEnabled || restored.current) return;
    restored.current = true;
    try {
      if (!fromId && !requestedDesign) {
        const draft = readRunDraft(window.localStorage);
        if (draft) setForm(draft);
      }
    } catch { setDraftSaved(false); }
    setDraftReady(true);
  }, [consoleEnabled, fromId, requestedDesign]);
  useEffect(() => {
    if (!consoleEnabled || !draftReady || clone.phase === "loading") return;
    try { setDraftSaved(writeRunDraft(window.localStorage, form)); }
    catch { setDraftSaved(false); }
  }, [consoleEnabled, draftReady, form, clone.phase]);
  const [advanced, setAdvanced] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<unknown>(null);
  const submitController = useRef<AbortController | null>(null);
  useEffect(() => {
    setSubmitting(false);
    return () => {
      submitController.current?.abort();
      submitController.current = null;
    };
  }, [client]);
  const configurationKey = JSON.stringify([form.design, form.verificationPackage, form.parameters]);
  const [configuration, setConfiguration] = useState<{
    key: string; data?: DesignConfiguration; error?: unknown; loading: boolean;
  }>({ key: "", loading: false });

  useEffect(() => {
    if (!form.design) return;
    const controller = new AbortController();
    let cancelled = false;
    setConfiguration({ key: configurationKey, loading: true });
    // 同步缺方法/抛错也进入错误展示；旧客户端不能被当作增强能力已登记。
    Promise.resolve().then(() => {
      if (cancelled) throw new DOMException("Configuration request cancelled", "AbortError");
      if (typeof client.designConfiguration !== "function") {
        throw new ApiError(404, "API_UPGRADE_REQUIRED",
          "The versioned specification endpoint is unavailable. Upgrade the backend to edit specifications or use enhanced packages.", null);
      }
      return client.designConfiguration(form.design as DesignId, form.verificationPackage, form.parameters, controller.signal);
    })
      .then((data) => { if (!cancelled) setConfiguration({ key: configurationKey, data, loading: false }); })
      .catch((error: unknown) => { if (!cancelled) setConfiguration({ key: configurationKey, error, loading: false }); });
    return () => { cancelled = true; controller.abort(); };
  }, [client, configurationKey]);

  // 依赖只有 client / fromId，effect 不会因普通渲染重跑，本页编辑因此不会被覆盖。
  // 不要用 ref 做“只执行一次”的短路：开发模式 StrictMode 会双挂载，第一次请求被
  // cleanup abort 后，第二次若被短路跳过就永远停在 loading。这里重发一次只读 GET 是幂等的。
  useEffect(() => {
    if (!fromId) {
      return;
    }
    const controller = new AbortController();
    let cancelled = false;
    setClone({ phase: "loading", runId: fromId });

    client
      .getRun(fromId, controller.signal)
      .then((detail) => {
        if (cancelled) {
          return;
        }
        if (!detail.request) {
          // 服务重启后恢复的记录没有原始请求，这里如实降级，而不是给出看似成功的空表单。
          setClone({ phase: "missing", runId: fromId });
          return;
        }
        setForm(formFromRequest(detail.request));
        // 克隆来的配置可能带合成/形式任务等非默认项，展开高级面板便于逐项核对。
        setAdvanced(true);
        setClone({ phase: "ready", runId: fromId });
      })
      .catch((cause: unknown) => {
        if (cancelled || (cause instanceof DOMException && cause.name === "AbortError")) {
          return;
        }
        setClone({ phase: "error", runId: fromId, message: errorMessage(cause) });
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [client, fromId]);

  const registered = designs.data?.items?.find((item) => item.design === form.design);
  const currentConfiguration = configuration.key === configurationKey ? configuration.data : undefined;
  const selected: DesignView | undefined = currentConfiguration?.profile ??
    (form.verificationPackage === "legacy" ? registered : undefined);
  // 目录已加载但找不到当前设计：可能是 URL 里带了本服务未注册的 id。
  const designMissing = Boolean(designs.data) && form.design !== "" && !registered;

  // 没有新声明时保留旧服务三任务限额，不凭空启用十二任务。
  const formalTaskLimit = Math.min(MAX_FORMAL_TASKS, declared?.input_limits.formal_tasks ?? 3);
  const blockers = useMemo(() => {
    const errors = [...validateForm(requestForm, selected), ...validateCapabilities(requestForm, declared)];
    if ((form.verificationPackage !== "legacy" || form.specSource === "structured") && !currentConfiguration) {
      errors.push("The specification and parameter registration must load before using structured or enhanced input.");
    }
    const identity = registeredCapability(declared, form.design, form.verificationPackage, form.parameters);
    if (identity && currentConfiguration && identity.specification_version !== currentConfiguration.specification.version) {
      errors.push("The loaded specification version differs from the declared Profile; reload the registration before submitting.");
    }
    if (form.formalTasks.length > formalTaskLimit) errors.push(`Select at most ${formalTaskLimit} formal tasks for this server.`);
    return errors;
  }, [form, requestForm, selected, currentConfiguration, declared, formalTaskLimit]);
  const inlineBytes = form.rtlKind === "inline" ? utf8ByteLength(form.rtlText) : 0;
  const registeredFormalRequired = form.verificationPackage !== "legacy" || form.rtlKind === "bundle";
  const formalSelectable = !registeredFormalRequired || declared?.features.formal_registered_tasks === true;

  const update = (patch: Partial<RunFormState>) => {
    setForm((prev) => ({ ...prev, ...patch }));
  };

  const selectDesign = (design: DesignId) => {
    // 换设计后已选的 formal task 未必还注册过，直接清空更安全。
    update({ design, formalTasks: [], parameters: defaultParameters(design),
      specificationText: "", bundleFiles: [], entryFile: `${design}.sv` });
  };

  const setSynth = (synth: boolean) => {
    update(synth ? { synth } : { synth, schematic: false, backend: false, pdkId: "" });
  };

  const toggleFormalTask = (name: string, checked: boolean) => {
    if (checked && (!formalSelectable || form.formalTasks.length >= formalTaskLimit)) return;
    const next = checked
      ? [...form.formalTasks, name]
      : form.formalTasks.filter((task) => task !== name);
    update({ formalTasks: next });
  };

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (blockers.length > 0 || submitting || submitController.current) {
      return;
    }
    if (wizard && step !== 4) return;
    const controller = new AbortController();
    submitController.current = controller;
    setSubmitting(true);
    setSubmitError(null);
    try {
      const payload = buildRequest(requestForm);
      // 旧适配器保持单参数调用；新能力请求携带 signal，所有路径都阻止迟到响应写入。
      const enhancedInput = form.verificationPackage !== "legacy" || form.rtlKind === "bundle" || form.specSource === "structured";
      const created = enhancedInput
        ? await client.createRun(payload, controller.signal)
        : await client.createRun(payload);
      if (!controller.signal.aborted && submitController.current === controller) {
        navigate(`/runs/${encodeURIComponent(created.run_id)}`);
      }
    } catch (cause) {
      if (!controller.signal.aborted && submitController.current === controller) setSubmitError(cause);
    } finally {
      if (submitController.current === controller) {
        submitController.current = null;
        setSubmitting(false);
      }
    }
  };

  // 清掉 URL 上的预填参数，避免刷新时用同一份配置覆盖刚编辑的内容。
  const clearClone = () => {
    setForm(initialForm());
    setStep(1);
    setClone({ phase: "idle" });
    const next = new URLSearchParams(params);
    next.delete("from");
    next.delete("design");
    next.delete("verification_package");
    setParams(next, { replace: true });
  };

  // 提交前核对：把真正会发出去的字段摊开，避免只看表单控件猜值。
  const reviewItems: Array<[string, string]> = [
    ["Design", form.design || "—"],
    ["Requirement", `${[...form.requirement].length} chars`],
    ["RTL source", form.rtlKind === "inline" ? `inline (${inlineBytes} bytes)` : form.rtlKind],
    ["Spec source", form.specSource],
    ["Verification package", form.verificationPackage],
    ["Parameters", JSON.stringify(form.parameters)],
    ...(currentConfiguration ? [["Spec version", String(currentConfiguration.specification.version)] as [string, string]] : []),
    ["LLM mode", form.llmMode || "server default"],
    ["Seed", form.seed.trim() || "—"],
    ["Timeout", form.timeoutS.trim() ? `${form.timeoutS.trim()}s` : "—"],
    ["Debug attempts", form.maxDebugAttempts.trim() || "—"],
    ["Trace", form.traceFormat],
    ["Assertions", form.assertions ? "on" : "off"],
    ["Coverage", form.coverage ? "on" : "off"],
    ["Mutation", form.mutation ? form.mutationMode : "off"],
    ["Formal tasks", form.formalTasks.length > 0 ? form.formalTasks.join(", ") : "none"],
    ["Synth", form.synth ? "on" : "off"],
    ["Schematic", form.schematic ? "on" : "off"],
    ["Backend", form.backend ? "on" : "off"],
    ["PDK ID", form.pdkId.trim() || "—"],
  ];

  const validationItems = submitError instanceof ApiError ? (submitError.context?.errors ?? []) : [];
  const payload = blockers.length === 0 ? buildRequest(requestForm) : null;
  const defaults = buildRequest(consoleForm(initialForm(form.design)));
  const changes = payload ? Object.entries(payload).flatMap(([key, value]) => key === "options"
    ? Object.entries(payload.options ?? {}).filter(([name, item]) => JSON.stringify(item) !== JSON.stringify(defaults.options?.[name as keyof NonNullable<typeof defaults.options>]))
      .map(([name, item]) => [`options.${name}`, JSON.stringify(item)])
    : JSON.stringify(value) === JSON.stringify(defaults[key as keyof typeof defaults]) ? [] : [[key, JSON.stringify(value)]]) : [];
  const errorTarget = (message: string): { step: number; id: string } => {
    if (/formal|coverage|mutation|synth|backend|PDK|Seed|Timeout|Debug|resource_profiles/i.test(message)) return { step: 3, id: "field-advanced" };
    if (/requirement/i.test(message)) return { step: 3, id: "field-requirement" };
    if (/inline RTL|bundle|file|include|entry/i.test(message)) return { step: 3, id: "field-rtl" };
    if (/structured specification|spec_source|llm_mode/i.test(message)) return { step: 3, id: "field-model" };
    if (/specification|parameters|package/i.test(message)) return { step: 3, id: "field-spec" };
    if (/design/i.test(message)) return { step: 1, id: "field-design" };
    return { step: 3, id: "field-advanced" };
  };
  const jumpToError = (message: string) => {
    const target = errorTarget(message);
    setStep(target.step);
    if (target.id === "field-advanced") setAdvanced(true);
    const focusId = /seed/i.test(message) ? "run-seed" : /timeout/i.test(message) ? "run-timeout"
      : /debug/i.test(message) ? "run-debug-attempts" : /resource_profile/i.test(message) ? "run-resource-profile" : null;
    requestAnimationFrame(() => {
      const field = focusId ? document.getElementById(focusId) : document.getElementById(target.id)?.querySelector<HTMLElement>("input,textarea,select,button");
      field?.focus();
    });
  };

  // 克隆还没落地时先不给表单，否则用户可能提交一份即将被覆盖的默认配置。
  if (fromId && clone.phase === "loading") {
    return (
      <Panel
        title="New run"
        hint="Prefilling from the stored request of another run."
      >
        <p className="muted">
          Loading the stored request of <span className="mono">{fromId}</span>…
        </p>
      </Panel>
    );
  }

  return (
    <form className="stack" onSubmit={onSubmit}>
      {enterpriseEnabled ? <EnterpriseRunPanel requestedProfile={form.resourceProfile || "service default"} /> : null}
      {capabilities.error ? <p className="inline-error">{errorMessage(capabilities.error)}</p> : null}
      {consoleEnabled ? <div className="row">
        {wizard ? <nav className="wizard-steps" aria-label="New run steps">{STEPS.map((label, index) =>
          <button type="button" key={label} aria-current={step === index + 1 ? "step" : undefined}
            onClick={() => setStep(index + 1)}>{index + 1}. {label}</button>)}</nav> : <strong>Expert mode</strong>}
        <button type="button" className="button" onClick={() => {
          const next = new URLSearchParams(params);
          if (expert) next.delete("mode"); else next.set("mode", "expert");
          setParams(next, { replace: true });
        }}>{expert ? "Guided mode" : "Expert mode"}</button>
        <span className="muted">{draftSaved ? "Draft saved locally" : "Draft storage unavailable; keep this page open"}</span>
      </div> : capabilities.loading ? (
        <p className="muted">Loading capability declarations from this server…</p>
      ) : (
        <p className="muted">Expert compatibility mode: guided console is not declared by this server.</p>
      )}
      {clone.phase === "ready" ? (
        <div className="clone-banner">
          <span>
            Configuration copied from{" "}
            <Link to={`/runs/${encodeURIComponent(clone.runId)}`} className="mono">
              {clone.runId}
            </Link>
            . Copied values are a one-off snapshot, not a link: editing or submitting this form never
            changes the original run.
          </span>
          <button type="button" className="link-button" onClick={clearClone}>
            Start from defaults
          </button>
        </div>
      ) : null}
      {clone.phase === "missing" ? (
        <div className="clone-banner clone-banner-warn">
          <span>
            Run <span className="mono">{clone.runId}</span> has no stored request (records restored
            after a service restart do not keep it). Nothing was copied; the form shows defaults.
          </span>
          <button type="button" className="link-button" onClick={clearClone}>
            Dismiss
          </button>
        </div>
      ) : null}
      {clone.phase === "error" ? (
        <div className="clone-banner clone-banner-warn">
          <span>
            Could not load run <span className="mono">{clone.runId}</span>: {clone.message}. Nothing
            was copied; the form shows defaults.
          </span>
          <button type="button" className="link-button" onClick={clearClone}>
            Dismiss
          </button>
        </div>
      ) : null}

      <div id="field-design" hidden={wizard && step !== 1}><Panel
        title="New run"
        hint="Choose a registered design. A registration is not a verification result."
      >
        {designs.error ? <p className="inline-error">{errorMessage(designs.error)}</p> : null}
        {designMissing ? (
          <p className="inline-error">
            Design <span className="mono">{form.design}</span> is not registered on this service.
            Pick one from the list below.
          </p>
        ) : null}
        {designs.loading && !designs.data ? <p className="muted">Loading registered designs…</p> : null}
        <div className="design-grid">
          {(designs.data?.items ?? []).map((design) => (
            <DesignCard
              key={design.design}
              design={design}
              selected={form.design === design.design}
              onSelect={() => selectDesign(design.design)}
            />
          ))}
        </div>
      </Panel></div>

      <div id="field-spec" hidden={wizard && step !== 3}><Panel title="Verification package and parameters" hint="Default: legacy. Enhanced packages accept registered combinations only; registration is not verification.">
        <label className="field"><span>Verification package</span>
          <select value={form.verificationPackage} onChange={(event) => update({
            verificationPackage: event.target.value as RunFormState["verificationPackage"],
            parameters: defaultParameters(form.design), formalTasks: [], specificationText: "",
          })}><option value="legacy">legacy</option><option value="enhanced-v1">enhanced-v1</option></select>
        </label>
        {configuration.key === configurationKey && configuration.loading ? <p className="muted">Loading registered specification…</p> : null}
        {configuration.key === configurationKey && configuration.error ? <p className="inline-error">{errorMessage(configuration.error)}</p> : null}
        <div className="form-grid">
          {Object.entries(currentConfiguration?.parameter_values ?? Object.fromEntries(Object.entries(form.parameters).map(([key, value]) => [key, [value]]))).map(([key, values]) => (
            <label className="field" key={key}><span>{key}</span><select value={form.parameters[key]}
              disabled={!currentConfiguration} onChange={(event) => update({ parameters: { ...form.parameters, [key]: Number(event.target.value) }, formalTasks: [] })}>
              {values.map((value) => <option key={value} value={value}>{value}</option>)}
            </select></label>
          ))}
        </div>
        {currentConfiguration ? <p className="muted">Specification v{currentConfiguration.specification.version}; package {currentConfiguration.profile.verification_package}; parameters {JSON.stringify(currentConfiguration.specification.parameters)}. Changing the specification version, verification package or parameters requires a new full run.</p> : null}
        {consoleEnabled ? blockers.filter((message) => errorTarget(message).id === "field-spec").map((message) => <p key={message} className="inline-error">{message}</p>) : null}
      </Panel></div>

      <div id="field-requirement" hidden={wizard && (step !== 3 || form.specSource === "registered" && form.rtlKind !== "generate")}><Panel title="Requirement" hint={`8 to ${REQUIREMENT_MAX_CHARS} characters.`}>
        <label className="field">
          <span>Describe the behaviour to build</span>
          <textarea
            rows={6}
            value={form.requirement}
            onChange={(event) => update({ requirement: event.target.value })}
            placeholder="e.g. A synchronous FIFO with parameterised depth and full/empty flags."
          />
        </label>
        <p className="muted">
          {[...form.requirement].length} / {REQUIREMENT_MAX_CHARS} characters
        </p>
        {consoleEnabled ? blockers.filter((message) => errorTarget(message).id === "field-requirement").map((message) => <p className="inline-error" key={message}>{message}</p>) : null}
      </Panel></div>

      <div id="field-rtl" hidden={wizard && step !== 2 && step !== 3}><Panel title="RTL source" hint="Registered RTL is the reference design shipped with the profile.">
        <div className="radio-row" hidden={wizard && step !== 2}>
          {(["registered", "inline", "bundle", "generate"] as const).map((kind) => (
            <label key={kind}>
              <input
                type="radio"
                name="rtl"
                checked={form.rtlKind === kind}
                onChange={() => update(kind === "bundle" && form.bundleFiles.length === 0
                  ? { rtlKind: kind, bundleFiles: [{ path: form.entryFile, role: "source", text: form.rtlText }] }
                  : { rtlKind: kind })}
              />
              {kind}
            </label>
          ))}
        </div>
        {form.rtlKind === "inline" && (!wizard || step === 3) ? (
          <>
            <label className="field">
              <span>Inline RTL</span>
              <textarea
                rows={10}
                className="mono"
                spellCheck={false}
                value={form.rtlText}
                onChange={(event) => update({ rtlText: event.target.value })}
              />
            </label>
            <p className={inlineBytes > MAX_INLINE_RTL_BYTES ? "inline-error" : "muted"}>
              {inlineBytes} / {MAX_INLINE_RTL_BYTES} bytes (64 KiB limit)
            </p>
          </>
        ) : null}
        {form.rtlKind === "bundle" && (!wizard || step === 3) ? <BundleEditor files={form.bundleFiles} entryFile={form.entryFile}
          includeDirs={form.includeDirs} onChange={(patch) => update({
            ...(patch.files ? { bundleFiles: patch.files } : {}),
            ...(patch.entryFile !== undefined ? { entryFile: patch.entryFile } : {}),
            ...(patch.includeDirs ? { includeDirs: patch.includeDirs } : {}),
          })} /> : null}
        {form.rtlKind === "generate" ? (
          <p className="muted">
            The workflow asks the model to write the RTL from the requirement. It still has to pass the
            visible and hidden simulations.
          </p>
        ) : null}
        {step === 3 && form.rtlKind === "registered" ? <p className="muted">Registered RTL and specification need no model configuration.</p> : null}
        {consoleEnabled ? blockers.filter((message) => errorTarget(message).id === "field-rtl").map((message) => <p key={message} className="inline-error">{message}</p>) : null}
      </Panel></div>

      <div hidden={wizard && step !== 3}><div id="field-model"><Panel title="Specification and model" hint="llm_mode only applies when the spec source is LLM.">
        <div className="form-grid">
          <label className="field">
            <span>Spec source</span>
            <select
              value={form.specSource}
              onChange={(event) => update({ specSource: event.target.value as RunFormState["specSource"] })}
            >
              <option value="registered">registered</option>
              <option value="llm">llm</option>
              <option value="structured">structured</option>
            </select>
          </label>
          <label className="field" hidden={wizard && form.specSource !== "llm" && form.rtlKind !== "generate"}>
            <span>LLM mode</span>
            <select
              value={form.llmMode}
              onChange={(event) =>
                update({ llmMode: event.target.value as RunFormState["llmMode"] })
              }
            >
              <option value="">null (server default)</option>
              <option value="live">live</option>
              <option value="record">record</option>
              <option value="replay">replay</option>
            </select>
          </label>
        </div>
        {form.specSource === "structured" ? <div className="stack">
          <button type="button" disabled={!currentConfiguration} onClick={() => {
            if (currentConfiguration) update({ specificationText: JSON.stringify(currentConfiguration.specification, null, 2) });
          }}>Load registered specification (replace this page's draft)</button>
          <label className="field"><span>Specification JSON</span><textarea rows={18} className="mono" spellCheck={false}
            value={form.specificationText} onChange={(event) => update({ specificationText: event.target.value })} /></label>
          <p className="muted">Title and port descriptions are editable. Behaviour, interfaces, clocks, resets and version must match this Profile; use the registered parameter selectors above. Unknown functionality is rejected; legacy tests cannot verify new semantics.</p>
        </div> : null}
        {consoleEnabled ? blockers.filter((message) => errorTarget(message).id === "field-model").map((message) => <p key={message} className="inline-error">{message}</p>) : null}
      </Panel></div>
      {consoleEnabled ? <div className="row">
        <span>Preset</span>
        <button type="button" className="button" onClick={() => update({ assertions: false, coverage: false,
          mutation: false, formalTasks: [], synth: false, schematic: false, backend: false, pdkId: "" })}>Quick check</button>
        <button type="button" className="button" onClick={() => update({ assertions: true, coverage: true,
          coverageMode: "report-only", functionalRequired: false, mutation: false, synth: true,
          schematic: false, backend: false, pdkId: "", formalTasks: (selected?.formal_tasks ?? []).slice(0, formalTaskLimit).map((task) => task.name) })}>Full verification</button>
        <span className="muted">Optional tools can block if unavailable. No tape-out sign-off.</span>
      </div> : null}
      <div id="field-advanced"><Panel
        title="Advanced options"
        hint="Defaults match the server defaults; opening this panel does not change them."
        actions={
          <button type="button" className="link-button" onClick={() => setAdvanced(!advanced)}>
            {advanced ? "Hide" : "Show"}
          </button>
        }
      >
        {advanced ? (
          <>
            <div className="form-grid">
              {declared?.features.resource_profiles ? <label className="field"><span>Resource profile</span>
                <select id="run-resource-profile" value={form.resourceProfile} onChange={(event) => update({ resourceProfile: event.target.value as RunFormState["resourceProfile"] })}>
                  <option value="">Server default</option><option value="small">small</option><option value="medium">medium</option><option value="large">large</option>
                </select></label> : null}
              <label className="field">
                <span>Seed</span>
                <input
                  id="run-seed"
                  inputMode="numeric"
                  value={form.seed}
                  onChange={(event) => update({ seed: event.target.value })}
                />
              </label>
              <label className="field">
                <span>Timeout (seconds, max 7200)</span>
                <input
                  id="run-timeout"
                  inputMode="decimal"
                  value={form.timeoutS}
                  onChange={(event) => update({ timeoutS: event.target.value })}
                />
              </label>
              <label className="field">
                <span>Max debug attempts (0-5)</span>
                <input
                  id="run-debug-attempts"
                  inputMode="numeric"
                  value={form.maxDebugAttempts}
                  onChange={(event) => update({ maxDebugAttempts: event.target.value })}
                />
              </label>
              <label className="field">
                <span>Trace format</span>
                <select
                  value={form.traceFormat}
                  onChange={(event) =>
                    update({ traceFormat: event.target.value as RunFormState["traceFormat"] })
                  }
                >
                  <option value="none">none</option>
                  <option value="vcd">vcd</option>
                  <option value="fst">fst</option>
                </select>
              </label>
            </div>

            <div className="check-row">
              <label>
                <input
                  type="checkbox"
                  checked={form.assertions}
                  onChange={(event) => update({ assertions: event.target.checked })}
                />
                assertions
              </label>
              <label>
                <input
                  type="checkbox"
                  checked={form.coverage}
                  onChange={(event) => update({ coverage: event.target.checked })}
                />
                coverage
              </label>
              <label>
                <input
                  type="checkbox"
                  checked={form.synth}
                  onChange={(event) => setSynth(event.target.checked)}
                />
                synth
              </label>
              <label>
                <input
                  type="checkbox"
                  checked={form.schematic}
                  disabled={!form.synth}
                  onChange={(event) => update({ schematic: event.target.checked })}
                />
                schematic
              </label>
              <label>
                <input
                  type="checkbox"
                  checked={form.backend}
                  disabled={!form.synth}
                  onChange={(event) => update({ backend: event.target.checked })}
                />
                backend (demo)
              </label>
            </div>

            {form.coverage ? <CoveragePolicyFields draft={form}
              enhanced={form.verificationPackage === "enhanced-v1"} onChange={update} /> : null}
            <MutationPolicyFields draft={form} enhanced={form.verificationPackage === "enhanced-v1"} onChange={update} />

            <label className="field">
              <span>PDK ID (only with synth)</span>
              <input
                value={form.pdkId}
                disabled={!form.synth}
                onChange={(event) => update({ pdkId: event.target.value })}
                placeholder="e.g. sky130_demo"
              />
            </label>
            <p className="muted">
              The value must match a PDK configuration registered on the server; the console cannot
              list them. Letters, digits, <code>_</code>, <code>.</code>, <code>-</code> are allowed.
            </p>

            <fieldset className="formal-tasks">
              <legend>Formal tasks (max {formalTaskLimit})</legend>
              {!formalSelectable ? <p className="muted">Registered Formal task support is not declared or unavailable.</p> : null}
              {selected && selected.formal_tasks.length > 0 ? (
                selected.formal_tasks.map((task) => {
                  const checked = form.formalTasks.includes(task.name);
                  return (
                    <div key={task.name}>
                    <label>
                      <input
                        type="checkbox"
                        checked={checked}
                        disabled={!checked && (!formalSelectable || form.formalTasks.length >= formalTaskLimit)}
                        onChange={(event) => toggleFormalTask(task.name, event.target.checked)}
                      />
                      <span className="mono">{task.name}</span>{" "}
                      <span className="muted">
                        {task.mode} depth {task.depth}
                      </span>
                    </label>
                    <p className="muted">
                      Registered scope, fixed script and engine stay server-side; registration is not proof.
                    </p>
                    </div>
                  );
                })
              ) : (
                <p className="muted">This design registers no formal tasks.</p>
              )}
            </fieldset>
          </>
        ) : (
          <p className="muted">
            Stages requested with the current options: {requestedStages(form).join(", ")}.
          </p>
        )}
        {consoleEnabled ? blockers.filter((message) => errorTarget(message).id === "field-advanced").map((message) => <p key={message} className="inline-error">{message}</p>) : null}
      </Panel></div></div>

      <div hidden={wizard && step !== 4}><Panel
        title="Review before submitting"
        hint="The fields below are exactly what this request carries; nothing is inferred from the last run."
      >
        <div className="review-grid">
          {(consoleEnabled ? changes : reviewItems).map(([label, value]) => (
            <div className="review-item" key={label}>
              <span className="review-label">{label}</span>
              <span className="mono">{value}</span>
            </div>
          ))}
        </div>
        {consoleEnabled ? <details><summary>All request fields</summary>
          {payload ? <pre className="code-block" data-testid="request-preview">{JSON.stringify(payload, null, 2)}</pre>
            : <p className="muted">Fix validation errors to preview the exact request.</p>}
        </details> : null}
        <p className="muted">
          Requested stages: <span className="mono">{requestedStages(form).join(", ")}</span>
        </p>
      </Panel></div>

      <Panel title="Submit" hint="A 202 means the run was queued, not that it passed.">
        {blockers.length > 0 ? (
          <div className="blockers">
            <p className="muted">Fix the following before submitting:</p>
            <ul>
              {blockers.map((blocker) => (
                <li key={blocker}>{consoleEnabled ? <button type="button" className="link-button" onClick={() => jumpToError(blocker)}>{blocker}</button> : blocker}</li>
              ))}
            </ul>
          </div>
        ) : null}

        {submitError ? (
          <div className="blockers">
            <p className="inline-error">{errorMessage(submitError)}</p>
            {errorHint(submitError) ? <p className="muted">{errorHint(submitError)}</p> : null}
            {validationItems.length > 0 ? (
              <ul>
                {validationItems.map((item, index) => (
                  <li key={`${item.loc.join(".")}-${index}`}>
                    {consoleEnabled ? <button type="button" className="link-button" onClick={() => jumpToError(`${item.loc.join(".")} ${item.msg}`)}>
                      {item.loc.join(".") || "(body)"}: {item.msg}
                    </button> : <><span className="mono">{item.loc.join(".") || "(body)"}</span>: {item.msg}</>}
                  </li>
                ))}
              </ul>
            ) : null}
          </div>
        ) : null}

        <div className="row">
          {wizard && step > 1 ? <button type="button" className="button" onClick={() => setStep(step - 1)}>Back</button> : null}
          {wizard && step < 4 ? <button type="button" className="button button-primary" disabled={designMissing || !form.design}
            onClick={() => setStep(step + 1)}>Continue</button>
            : <button type="submit" className="button button-primary" disabled={blockers.length > 0 || submitting}>
              {submitting ? "Submitting…" : "Submit run"}
            </button>}
          <span className="muted">
            Requested stages: <span className="mono">{requestedStages(form).join(", ")}</span>
          </span>
        </div>
        {consoleEnabled ? <p className="muted">Requested profile: {form.resourceProfile || "server default"}. Execution location and effective limits are assigned by the server.</p> : null}
      </Panel>
    </form>
  );
}
