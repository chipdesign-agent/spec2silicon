/**
 * Simulator Profile 管理面板：/settings/profiles 的「可写」那一半。
 *
 * 与旧的那两节（Verification Workflow Profiles / Registered Tools）互不替代：
 * 这里管的是 workspace 级的 simulator profile（配方 + 资源上限 + 版本），
 * 那边的 workflow profile 管的是阶段编排。两件事、两套端点、两张表。
 *
 * 不得越过的边界：
 * - 配方只能从服务端批准目录里选（`simulator-catalogue`），本页面没有任何
 *   argv / 镜像 / 宿主路径入口，也不允许手填 catalogue id；
 * - 每一次写入都带刚读到的 profile ETag（If-Match），拿不到就直说，不发请求；
 * - 「校验」分两种且都在界面上标清来源：不落库的 preview 与对已存版本重跑的 validate，
 *   两者的 availability 都来自本次探测，不是历史缓存。
 */
import { useEffect, useId, useMemo, useRef, useState } from "react";

import type {
  IdeHdlStandard,
  IdeProfileSpec,
  IdeProfileStatus,
  IdeProfileValidation,
  IdeSimulatorCatalogueEntry,
  IdeSimulatorProfile,
  IdeStageKind,
  IdeTraceChoice,
  IdeVerificationClient,
} from "../../api/ideVerification";
import { ApiError } from "../../api/shared";
import { CapabilityNotice } from "../CapabilityNotice";
import { useAbortableLoad } from "../../hooks/useAbortableLoad";
import { useAction } from "../../hooks/useAction";
import { useOperationKey } from "../../hooks/useOperationKey";

/** profile 正文允许批准的阶段：与服务端 ``PROFILE_STAGE_KINDS`` 同源。 */
const ADDITIONAL_STAGES: readonly IdeStageKind[] = ["lint", "formal", "mutation", "synthesis", "netlist"];

const NAME_PATTERN = /^[a-z][a-z0-9._-]{0,63}$/;

function profileSlug(label: string): string {
  const slug = label.normalize("NFKD").replace(/\p{Mark}/gu, "").toLowerCase()
    .replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
  return (/^[a-z]/.test(slug) ? slug : slug ? `profile-${slug}` : "").slice(0, 64).replace(/-$/, "");
}

function traceChoices(entry?: IdeSimulatorCatalogueEntry | null): IdeTraceChoice[] {
  return ["none", ...(entry?.trace_formats ?? []).filter((format) => format === "vcd" || format === "fst")];
}

function localAvailability(entry: Pick<IdeSimulatorCatalogueEntry, "local_runnable" | "availability">) {
  if (!entry.local_runnable) return null;
  if (entry.availability === "ready") return "Available";
  if (entry.availability === "not_ready") return "Not Ready";
  return null;
}

function SimulatorCatalogueDrawer({ entries, loading, error, selected, onRetry, onClose, onSelect, id }: {
  entries: readonly IdeSimulatorCatalogueEntry[];
  loading: boolean;
  error: unknown;
  selected: string;
  onRetry: () => void;
  onClose: () => void;
  onSelect?: (id: string) => void;
  id: string;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const close = useRef<HTMLButtonElement>(null);
  const title = useId();
  useEffect(() => {
    const element = dialog.current;
    if (!element) return;
    if (typeof element.showModal === "function") element.showModal();
    else element.setAttribute("open", "");
    close.current?.focus();
    return () => { if (typeof element.close === "function") element.close(); };
  }, []);

  return <dialog id={id} ref={dialog} className="profile-catalogue-drawer" aria-labelledby={title}
    onCancel={(event) => { event.preventDefault(); onClose(); }}
    onKeyDown={(event) => {
      if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); onClose(); }
    }}
    onClick={(event) => { if (event.target === event.currentTarget) onClose(); }}>
    <div className="profile-catalogue-sheet">
      <header className="profile-toolbar">
        <h2 id={title}>Supported Simulators</h2>
        <button ref={close} type="button" className="button" onClick={onClose}>Close</button>
      </header>
      <div className="stack profile-catalogue-content">
        <p className="muted">Browse approved recipes. Catalogue support does not guarantee local installation or provider availability.</p>
        <CapabilityNotice error={error} onRetry={onRetry} capability="Simulator catalogue" />
        {loading && !entries.length ? <p role="status">Loading simulators…</p> : null}
        {!loading && !error && !entries.length ? <p>No approved simulators were returned.</p> : null}
        <ul className="plain-list stack">{entries.map((item) => {
          const availability = localAvailability(item);
          return <li key={item.catalogue_profile_id} className="stack profile-catalogue-card">
            <div className="profile-toolbar">
              <h3>{item.display_name}</h3>
              <span className="badge">{item.experimental ? "Experimental" : "Supported"}</span>
            </div>
            {item.description ? <p>{item.description}</p> : null}
            <dl className="kv-grid">
              <dt>HDL Standards</dt><dd>{item.hdl_standards.join(", ") || "Not specified"}</dd>
              <dt>Trace Formats</dt><dd>{item.trace_formats.join(", ") || "No trace output"}</dd>
              <dt>Supported Workflows</dt><dd>Simulation{item.coverage ? ", coverage with collection enabled" : ""}.
                Other stages are not specified by the catalogue.</dd>
              <dt>Local execution</dt><dd>{item.local_runnable ? "Supported by recipe" : "Not supported by recipe"}</dd>
              {availability ? <><dt>Local availability</dt><dd>{availability}</dd></> : null}
            </dl>
            {onSelect ? <div className="row wrap">
              <button type="button" className="button" aria-label={`Use This Simulator: ${item.display_name}`}
                onClick={() => onSelect(item.catalogue_profile_id)}>Use This Simulator</button>
              {selected === item.catalogue_profile_id ? <span className="muted">Selected in profile</span> : null}
            </div> : null}
          </li>;
        })}</ul>
      </div>
    </div>
  </dialog>;
}

function integerDraft(value: string): number | null {
  if (!/^\d+$/.test(value)) return null;
  const parsed = Number(value);
  return Number.isSafeInteger(parsed) ? parsed : null;
}

function normalizeIntegerDraft(value: string): string {
  return value.replace(/^0+(?=\d)/, "");
}

function describe(cause: unknown): string {
  if (cause instanceof ApiError) {
    return `${cause.code || "REQUEST_FAILED"} (${cause.status}) ${cause.message}`;
  }
  return cause instanceof Error ? cause.message : "Request failed.";
}

function short(value: string | null | undefined, width = 14): string {
  if (!value) return "—";
  return value.length > width ? `${value.slice(0, width)}…` : value;
}

export function SimulatorProfileManager({ vf, canManage, compact = false }: { vf: IdeVerificationClient; canManage: boolean; compact?: boolean }) {
  const profiles = useAbortableLoad((signal) => vf.simulatorProfiles({ limit: 50 }, signal), [vf]);
  const catalogue = useAbortableLoad((signal) => vf.simulatorCatalogue(true, signal), [vf]);
  const action = useAction();
  const keys = useOperationKey();

  const [selectedId, setSelectedId] = useState("");
  const [view, setView] = useState<"profiles" | "draft">(compact ? "profiles" : "draft");
  const [report, setReport] = useState<{ title: string; validation: IdeProfileValidation; draftKey?: string } | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [adjustment, setAdjustment] = useState("");
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const drawerId = useId();
  const simulatorId = useId();
  const drawerTrigger = useRef<HTMLButtonElement>(null);
  const newProfileTrigger = useRef<HTMLButtonElement>(null);
  const [feedback, setFeedback] = useState("");
  const [formError, setFormError] = useState("");

  const [name, setName] = useState("");
  const [customLabel, setCustomLabel] = useState<string | null>(null);
  const [description, setDescription] = useState("");
  const [message, setMessage] = useState("");
  const [entryId, setEntryId] = useState("");
  const [hdl, setHdl] = useState("");
  const [trace, setTrace] = useState<IdeTraceChoice>("none");
  const [coverage, setCoverage] = useState(false);
  const [stages, setStages] = useState<IdeStageKind[]>(["simulation"]);
  // 编辑时保留空字符串，避免清空输入框时自动变成零。
  const [cpus, setCpus] = useState("2");
  const [memoryMib, setMemoryMib] = useState("2048");
  const [timeoutS, setTimeoutS] = useState("600");
  const [providerId, setProviderId] = useState("");
  const [notes, setNotes] = useState("");

  const entries = useMemo(() => catalogue.data?.items ?? [], [catalogue.data]);
  const entry: IdeSimulatorCatalogueEntry | null = useMemo(
    () => entries.find((item) => item.catalogue_profile_id === entryId) ?? null,
    [entries, entryId],
  );
  const hdlOptions = useMemo(() => entry?.hdl_standards ?? [], [entry]);
  const traceOptions = traceChoices(entry);
  const profileLabel = customLabel ?? (entry ? `${entry.display_name} Profile`.slice(0, 128) : "");
  const baseSlug = profileSlug(profileLabel) || profileSlug(entryId);
  const usedNames = new Set(profiles.data?.items.map((item) => item.name));
  let suggestedSlug = baseSlug;
  for (let suffix = 2; suggestedSlug && usedNames.has(suggestedSlug); suffix++) {
    const tail = `-${suffix}`;
    suggestedSlug = `${baseSlug.slice(0, 64 - tail.length)}${tail}`;
  }

  const spec: IdeProfileSpec = {
    schema: 1,
    catalogue_profile_id: entryId,
    hdl_standard: hdl as IdeHdlStandard,
    trace_format: trace,
    coverage,
    // simulation 永远在列：服务端把这条写死（判定门槛必须落在真实仿真证据上）。
    stages: Array.from(new Set([...stages, "simulation" as IdeStageKind])).sort() as IdeStageKind[],
    resources: {
      cpus: integerDraft(cpus) ?? 0,
      memory_mib: integerDraft(memoryMib) ?? 0,
      timeout_s: integerDraft(timeoutS) ?? 0,
    },
    provider_id: providerId.trim() || null,
    notes,
  };

  const createPayload = {
    schema: 1 as const, name: name.trim() || suggestedSlug, display_name: profileLabel.trim(), description, spec, message,
  };
  const draftKey = JSON.stringify([selectedId, entry?.digest, createPayload]);
  const visibleReport = report?.draftKey === undefined || report.draftKey === draftKey ? report : null;

  const detail = useAbortableLoad(
    async (signal) => (selectedId ? vf.profile(selectedId, signal) : null),
    [vf, selectedId],
  );
  const versions = useAbortableLoad(
    async (signal) => (selectedId ? vf.profileVersions(selectedId, { limit: 20 }, signal) : null),
    [vf, selectedId],
  );
  const detailBody = detail.data?.body.profile_id === selectedId ? detail.data.body : null;
  const etag = detailBody ? detail.data?.etag ?? "" : "";

  function refreshAll() {
    profiles.refresh();
    catalogue.refresh();
    detail.refresh();
    versions.refresh();
  }

  function clearDraftFeedback() {
    setFormError("");
    setFeedback("");
    setReport((current) => current?.draftKey === undefined ? current : null);
  }

  function resetDraft() {
    setName(""); setCustomLabel(null); setDescription(""); setMessage("");
    setEntryId(""); setHdl(""); setTrace("none"); setCoverage(false); setStages(["simulation"]);
    setCpus("2"); setMemoryMib("2048"); setTimeoutS("600"); setProviderId(""); setNotes("");
    setAdvancedOpen(false); setAdjustment(""); setFormError(""); setReport(null); setFeedback("");
  }

  function closeDrawer() {
    setDrawerOpen(false);
    // 等原生对话框离开顶层后，再将焦点还给入口。
    requestAnimationFrame(() => drawerTrigger.current?.focus());
  }

  function selectSimulator(id: string) {
    if (id === entryId && entry) return;
    const next = entries.find((item) => item.catalogue_profile_id === id);
    const nextHdl = next?.hdl_standards.includes(hdl) ? hdl : next?.hdl_standards[0] ?? "";
    const nextTrace = traceChoices(next).includes(trace) ? trace : "none";
    const nextCoverage = !!next?.coverage && coverage;
    const changes: string[] = [];
    if (hdl && hdl !== nextHdl) changes.push(`HDL Standard changed to ${nextHdl || "no selection"}`);
    if (trace !== nextTrace) changes.push("Trace Format reset to none");
    if (coverage && !nextCoverage) changes.push("coverage collection turned off");
    if (!next?.coverage && stages.includes("coverage")) {
      setStages(stages.filter((stage) => stage !== "coverage"));
      changes.push("coverage workflow disabled");
    }
    setEntryId(id); setHdl(nextHdl); setTrace(nextTrace); setCoverage(nextCoverage);
    setAdjustment(changes.length ? `Simulator changed: ${changes.join("; ")}.` : "");
    clearDraftFeedback();
  }

  function validConfiguration(): boolean {
    if (!validResourceLimits()) return false;
    if (!entry || !hdlOptions.includes(hdl) || !traceOptions.includes(trace)
      || (coverage && !entry.coverage) || (stages.includes("coverage") && !coverage)) {
      setFormError("Choose a simulator and settings supported by the current catalogue.");
      return false;
    }
    if (!selectedId && !profileLabel.trim()) {
      setFormError("Enter a Profile Name.");
      return false;
    }
    if (!selectedId && !NAME_PATTERN.test(createPayload.name)) {
      setAdvancedOpen(true);
      setFormError("The internal ID must be lowercase, start with a letter, and use at most 64 letters, digits, dots, underscores or hyphens.");
      return false;
    }
    return true;
  }

  function checkSpec() {
    clearDraftFeedback();
    if (!validConfiguration()) return;
    void action.perform(
      () => vf.previewProfile(spec),
      (resource) => setReport({ title: "Configuration check · nothing saved", validation: resource.body, draftKey }),
      (cause) => setFormError(describe(cause)),
    );
  }

  function createProfile() {
    clearDraftFeedback();
    if (!validConfiguration()) return;
    void action.perform(
      () => vf.createProfile(createPayload, keys.get(`profile-create:${JSON.stringify(createPayload)}`)),
      (resource) => {
        resetDraft();
        setReport({ title: `${resource.body.created ? "Created" : "Existing profile"}: ${resource.body.profile.name}`, validation: resource.body.validation });
        setFeedback(resource.body.created
          ? `Profile ${short(resource.body.profile.profile_id, 20)} created with version v${resource.body.version.version}.`
          : `Replayed the earlier create for the same name and body — created=false, nothing was written twice.`);
        setSelectedId(resource.body.profile.profile_id);
        keys.clear();
        refreshAll();
      },
      (cause) => setFormError(describe(cause)),
    );
  }

  function addVersion() {
    clearDraftFeedback();
    if (!validConfiguration()) return;
    if (!selectedId || !etag) {
      setFeedback("Reload the selected profile so its current ETag is available; the write needs it.");
      return;
    }
    void action.perform(
      () => vf.addProfileVersion(selectedId, { schema: 1, spec, message, set_default: true }, etag),
      (resource) => {
        setReport({ title: `Version v${resource.body.version.version} of ${resource.body.profile.name}`, validation: resource.body.validation });
        setFeedback(resource.body.created
          ? `Added v${resource.body.version.version} (checksum ${short(resource.body.version.checksum, 16)}).`
          : `Version v${resource.body.version.version} already had this exact body — created=false, no duplicate was written.`);
        refreshAll();
      },
      (cause) => setFormError(describe(cause)),
    );
  }

  function setStatus(status: IdeProfileStatus) {
    if (!selectedId || !etag) {
      setFeedback("No fresh ETag for this profile; reload it before changing the status.");
      return;
    }
    void action.perform(
      () => vf.patchProfile(selectedId, { schema: 1, status }, etag),
      (resource) => {
        setFeedback(`${resource.body.name} is now ${resource.body.status}.`);
        refreshAll();
      },
      (cause) => setFeedback(describe(cause)),
    );
  }

  function setDefault(version: number) {
    if (!selectedId || !etag) {
      setFeedback("No fresh ETag for this profile; reload it before moving the default pointer.");
      return;
    }
    void action.perform(
      () => vf.patchProfile(selectedId, { schema: 1, default_version: version }, etag),
      (resource) => {
        setFeedback(`Default version is now v${resource.body.default_version}.`);
        refreshAll();
      },
      (cause) => setFeedback(describe(cause)),
    );
  }

  function setVersionStatus(version: number, status: "active" | "retired") {
    if (!selectedId || !etag) {
      setFeedback("No fresh ETag for this profile; version writes are bound to the profile head.");
      return;
    }
    void action.perform(
      () => vf.setProfileVersionStatus(selectedId, version, status, etag),
      () => {
        setFeedback(`Version v${version} is now ${status}.`);
        refreshAll();
      },
      (cause) => setFeedback(describe(cause)),
    );
  }

  function validateStored(version?: number) {
    if (!selectedId) {
      return;
    }
    void action.perform(
      () => vf.validateProfile(selectedId, version),
      (resource) => setReport({
        title: `Stored version ${version ?? detailBody?.default_version ?? "head"} re-checked against the live catalogue and host`,
        validation: resource.body,
      }),
      (cause) => setFeedback(describe(cause)),
    );
  }

  function validResourceLimits(): boolean {
    const cpuValue = integerDraft(cpus);
    const memoryValue = integerDraft(memoryMib);
    const timeoutValue = integerDraft(timeoutS);
    const valid = cpuValue !== null && cpuValue >= 1 && cpuValue <= 64
      && memoryValue !== null && memoryValue >= 256 && memoryValue <= 262144
      && timeoutValue !== null && timeoutValue >= 1 && timeoutValue <= 86400;
    if (!valid) {
      setAdvancedOpen(true);
      setFormError("Enter whole numbers within the allowed ranges: CPU 1–64, memory 256–262144 MiB, timeout 1–86400 s.");
    }
    return valid;
  }

  function startNewProfile() {
    if (selectedId) resetDraft();
    setSelectedId("");
    setView("draft");
  }

  function returnToProfiles() {
    resetDraft();
    setSelectedId("");
    setView("profiles");
    requestAnimationFrame(() => newProfileTrigger.current?.focus());
  }

  const loadError = profiles.error || catalogue.error;
  const editing = canManage && view === "draft";
  const browseButton = <button ref={drawerTrigger} type="button" className="button" aria-haspopup="dialog"
    aria-controls={drawerOpen ? drawerId : undefined} onClick={() => setDrawerOpen(true)}>
    Supported Simulators
  </button>;
  return <section className={`stack profile-admin${compact ? " profile-admin-compact" : ""}`} aria-label="Simulator profiles">
    {compact ? <div className="profile-toolbar">
      <nav className="profile-tabs" aria-label="Simulator configuration">
        <button type="button" disabled={action.busy} aria-current={view === "profiles" ? "page" : undefined}
          onClick={() => setView("profiles")}>Profiles</button>
        {canManage ? <button ref={newProfileTrigger} type="button" disabled={action.busy}
          aria-current={view === "draft" && !selectedId ? "page" : undefined} onClick={startNewProfile}>New Profile</button> : null}
        {selectedId ? <button type="button" disabled={action.busy} aria-current={view === "draft" ? "page" : undefined}
          onClick={() => setView("draft")}>Profile details</button> : null}
      </nav>
      <div className="row wrap">
        {!editing ? browseButton : null}
        <button type="button" className="button" disabled={profiles.loading || catalogue.loading} onClick={refreshAll}>Refresh</button>
      </div>
    </div> : <>
      <h2 id="profile-admin-heading">Simulator profiles (workspace)</h2>
      <p className="muted">A profile pins the recipe, HDL standard, trace format and resource limits.</p>
      {!editing ? <div>{browseButton}</div> : null}
      {canManage && view === "profiles" ? <div><button ref={newProfileTrigger} type="button" className="button"
        onClick={startNewProfile}>New Profile</button></div> : null}
    </>}

    {compact && loadError ? <div className="profile-error" role="alert">
      <span>{loadError instanceof ApiError && loadError.status === 404
        ? "Simulator API unavailable (404). Check the server configuration and workspace access."
        : `Simulator configuration could not be loaded. ${describe(loadError)}`}</span>
      <button type="button" className="button" onClick={refreshAll}>Retry</button>
    </div> : null}
    {!compact ? <><CapabilityNotice error={profiles.error} onRetry={profiles.refresh} capability="Simulator profiles" />
      <CapabilityNotice error={catalogue.error} onRetry={catalogue.refresh} capability="Simulator catalogue" /></> : null}

    <div className="profile-admin-columns">
      <div className="stack">
        <div className="stack" hidden={compact && view !== "profiles"}>
        <h3>Profiles in this workspace</h3>
        {profiles.loading && !profiles.data ? <p role="status">Loading profiles…</p> : null}
        {profiles.data ? (profiles.data.items.length ? <div className="table-scroll">
          <table className="table">
            <thead><tr><th>Profile</th><th>Status</th><th>Default</th><th>Head</th><th>Updated</th><th></th></tr></thead>
            <tbody>{profiles.data.items.map((item: IdeSimulatorProfile) => <tr key={item.profile_id}
              className={item.profile_id === selectedId ? "profile-admin-row-selected" : ""}>
              <td><strong>{item.display_name}</strong><div className="muted mono">{item.name} · {short(item.profile_id, 20)}</div></td>
              <td><span className={`badge badge-${item.status}`}>{item.status}</span></td>
              <td>v{item.default_version}</td>
              <td>v{item.head_version}</td>
              <td className="muted">{new Date(item.updated_at).toLocaleString()}<div>{item.updated_by}</div></td>
              <td><button type="button" className="button" disabled={action.busy} onClick={() => {
                if (item.profile_id !== selectedId) resetDraft();
                setSelectedId(item.profile_id); setView("draft");
              }}>Open</button></td>
            </tr>)}
            {profiles.data.has_more ? <tr><td colSpan={6} className="muted">More profiles exist; this page shows the first 50.</td></tr> : null}
            </tbody>
          </table>
        </div> : <p className="muted">No simulator profile has been created in this workspace yet.</p>) : null}

        </div>
      </div>

      <div className="stack" hidden={view !== "draft"}>
        {selectedId || canManage ? <h3>{selectedId ? `Selected: ${detailBody?.name ?? "loading…"}` : "New Profile"}</h3> : null}
        {detail.error ? <CapabilityNotice error={detail.error} onRetry={detail.refresh} capability="Simulator profile detail" /> : null}
        {selectedId && detailBody ? <div className="stack profile-admin-detail">
          <p className="muted">{detailBody.description || "No description."}</p>
          <dl className="kv-grid">
            <dt>Availability</dt><dd><span className={`badge badge-${detailBody.availability}`}>{detailBody.availability}</span>
              {" "}(probed for this request)</dd>
            <dt>Default / head</dt><dd>v{detailBody.default_version} / v{detailBody.head_version} · row v{detailBody.version}</dd>
            <dt>Checksum</dt><dd><code>{short(detailBody.checksum, 20)}</code></dd>
            <dt>ETag</dt><dd><code>{short(etag, 20)}</code>{!etag ? " — reload the profile before writing" : ""}</dd>
          </dl>
          <div className="row wrap">
            <button type="button" className="button" disabled={action.busy} onClick={() => validateStored()}>Re-validate default</button>
            {canManage && detailBody.status !== "active" ? <button type="button" className="button" disabled={!etag || action.busy}
              onClick={() => setStatus("active")}>Enable</button> : null}
            {canManage && detailBody.status === "active" ? <button type="button" className="button" disabled={!etag || action.busy}
              onClick={() => setStatus("disabled")}>Disable</button> : null}
            {canManage && detailBody.status !== "archived" ? <button type="button" className="button" disabled={!etag || action.busy}
              onClick={() => setStatus("archived")}>Archive</button> : null}
            <button type="button" className="button" disabled={action.busy} onClick={returnToProfiles}>Close</button>
          </div>

          <h4>Versions</h4>
          {versions.data ? (versions.data.items.length ? <div className="table-scroll"><table className="table">
            <thead><tr><th>Version</th><th>Simulator</th><th>Standard</th><th>Status</th><th>Runnable</th><th>Message</th><th></th></tr></thead>
            <tbody>{versions.data.items.map((item) => <tr key={item.profile_version_id}>
              <td>v{item.version}{item.version === detailBody.default_version ? <span className="badge"> default</span> : null}</td>
              <td>{item.simulator}</td>
              <td>{item.hdl_standard}</td>
              <td><span className={`badge badge-${item.status}`}>{item.status}</span></td>
              <td>{item.local_runnable ? "yes" : "no"}</td>
              <td className="muted">{item.message || "—"}<div>{item.created_by} · {short(item.checksum, 16)}</div></td>
              <td className="row wrap">
                <button type="button" className="button" disabled={!canManage || !etag || action.busy}
                  onClick={() => validateStored(item.version)}>Validate</button>
                {canManage && item.version !== detailBody.default_version ? <button type="button" className="button"
                  disabled={!etag || action.busy} onClick={() => setDefault(item.version)}>Make default</button> : null}
                {/* 这个按钮是双向的：retired 行提的是「重新启用」，所以不能拿当前状态当禁用条件。 */}
                {canManage ? <button type="button" className="button" disabled={!etag || action.busy}
                  onClick={() => setVersionStatus(item.version, item.status === "active" ? "retired" : "active")}>
                  {item.status === "active" ? "Retire" : "Reactivate"}</button> : null}
              </td>
            </tr>)}</tbody>
          </table></div> : <p className="muted">No version rows were returned.</p>) : <p className="muted">Loading versions…</p>}
        </div> : null}

        {canManage ? <form noValidate className="stack profile-draft-form" onChange={clearDraftFeedback}
          onSubmit={(event) => { event.preventDefault(); if (!action.busy) selectedId ? addVersion() : createProfile(); }}>
          {selectedId ? <h4>Add a version to the selected profile</h4> : null}
          <fieldset className="profile-form-section" disabled={action.busy}>
            <legend>Basic Information</legend>
            <div className="profile-simulator-field">
              <label htmlFor={simulatorId}>Simulator</label>
              <div className="profile-simulator-picker">
                <select id={simulatorId} required value={entryId} onChange={(event) => selectSimulator(event.target.value)}>
                  <option value="">{catalogue.loading && !entries.length ? "Loading simulators…" : "Choose a simulator"}</option>
                  {entryId && !entry ? <option value={entryId} disabled>Previously selected simulator is unavailable</option> : null}
                  {entries.map((item) => <option key={item.catalogue_profile_id} value={item.catalogue_profile_id}>
                    {item.display_name}{item.experimental ? " · Experimental" : ""}
                  </option>)}
                </select>
                {editing ? browseButton : null}
              </div>
            </div>
            {!selectedId ? <>
              <label>Profile Name<input required value={profileLabel} maxLength={128}
                onChange={(event) => setCustomLabel(event.target.value)} /></label>
              <label>Description<input value={description} maxLength={500}
                onChange={(event) => setDescription(event.target.value)} /></label>
            </> : null}
            {entry?.experimental ? <p className="muted profile-form-wide">Experimental recipe. Set an approved remote Provider ID in Advanced Settings.</p> : null}
            {adjustment ? <p className="muted profile-form-wide" role="status">{adjustment}</p> : null}
          </fieldset>
          <fieldset className="profile-form-section" disabled={action.busy || !entry}>
            <legend>Simulation Settings</legend>
            <label>HDL Standard
              <select value={hdlOptions.includes(hdl) ? hdl : ""} onChange={(event) => setHdl(event.target.value)}>
                {!hdlOptions.includes(hdl) ? <option value="" disabled>Select an HDL standard</option> : null}
                {hdlOptions.map((option) => <option key={option} value={option}>{option}</option>)}
              </select></label>
            <label>Trace Format
              <select value={traceOptions.includes(trace) ? trace : ""} onChange={(event) => setTrace(event.target.value as IdeTraceChoice)}>
                {!traceOptions.includes(trace) ? <option value="" disabled>Select a trace format</option> : null}
                {traceOptions.map((option) => <option key={option} value={option}>{option === "none" ? "None" : option}</option>)}
              </select></label>
            <fieldset className="profile-admin-stages profile-form-wide">
              <legend>Enabled Workflows</legend>
              <label><input type="checkbox" checked disabled /> Simulation (required)</label>
              <label><input type="checkbox" checked={stages.includes("coverage")} disabled={!entry?.coverage}
                onChange={(event) => {
                  if (event.target.checked) setCoverage(true);
                  setStages(event.target.checked ? [...stages, "coverage"] : stages.filter((item) => item !== "coverage"));
                }} /> Coverage</label>
              {entry ? <p className="muted">{entry.coverage ? "Enabling the coverage workflow also enables collection."
                : "This simulator does not declare coverage support."}</p> : null}
            </fieldset>
            <fieldset className="profile-admin-stages profile-form-wide">
              <legend>Additional Workflow Permissions</legend>
              {ADDITIONAL_STAGES.map((stage) => <label key={stage}><input type="checkbox" checked={stages.includes(stage)}
                onChange={(event) => setStages(event.target.checked ? [...stages, stage] : stages.filter((item) => item !== stage))}
              /> {stage[0]!.toUpperCase() + stage.slice(1)}</label>)}
              <p className="muted">Additional workflows may require separate EDA tools.</p>
            </fieldset>
          </fieldset>
          <details className="profile-advanced" open={advancedOpen} onToggle={(event) => setAdvancedOpen(event.currentTarget.open)}>
            <summary>Advanced Settings</summary>
            <fieldset className="profile-form-section" disabled={action.busy} aria-label="Advanced profile fields">
              <div className="profile-form-wide profile-admin-resources">
                <label><span>CPU cores</span><input type="number" min={1} max={64} step={1} value={cpus}
                  aria-invalid={cpus !== "" && (integerDraft(cpus) === null || integerDraft(cpus)! < 1 || integerDraft(cpus)! > 64)}
                  onChange={(event) => setCpus(normalizeIntegerDraft(event.target.value))} /></label>
                <label><span>Memory (MiB)</span><input type="number" min={256} max={262144} step={1} value={memoryMib}
                  aria-invalid={memoryMib !== "" && (integerDraft(memoryMib) === null || integerDraft(memoryMib)! < 256 || integerDraft(memoryMib)! > 262144)}
                  onChange={(event) => setMemoryMib(normalizeIntegerDraft(event.target.value))} /></label>
                <label><span>Timeout (s)</span><input type="number" min={1} max={86400} step={1} value={timeoutS}
                  aria-invalid={timeoutS !== "" && (integerDraft(timeoutS) === null || integerDraft(timeoutS)! < 1 || integerDraft(timeoutS)! > 86400)}
                  onChange={(event) => setTimeoutS(normalizeIntegerDraft(event.target.value))} /></label>
              </div>
              {!selectedId ? <label>Internal ID<input value={name} maxLength={64} placeholder={suggestedSlug}
                onChange={(event) => setName(event.target.value)} /><small className="muted">Leave blank to generate from the profile name.</small></label> : null}
              <label>Provider ID<input value={providerId} maxLength={128}
                placeholder={entry?.experimental ? "Required for this recipe" : "Optional"}
                onChange={(event) => setProviderId(event.target.value)} /></label>
              <label>Notes<input value={notes} maxLength={500} onChange={(event) => setNotes(event.target.value)} /></label>
              <label>Message<input value={message} maxLength={500} placeholder="Initial version or change summary"
                onChange={(event) => setMessage(event.target.value)} /></label>
              <label className="profile-checkbox"><input type="checkbox" checked={coverage}
                disabled={!entry?.coverage || stages.includes("coverage")}
                onChange={(event) => setCoverage(event.target.checked)} /> Collect coverage</label>
            </fieldset>
          </details>
          {selectedId ? <p className="muted">Adding a version requires the profile ETag. Identical bodies are deduplicated by the server.</p> : null}
          {formError ? <p role="alert" className="inline-error">{formError}</p> : null}
          <div className="row wrap profile-form-actions">
            {!selectedId ? <button type="button" className="button" disabled={action.busy} onClick={returnToProfiles}>Cancel</button> : null}
            <button type="button" className="button" disabled={!entry || action.busy} onClick={checkSpec}>Check Configuration</button>
            <button type="submit" className="button button-primary" disabled={!entry || action.busy || (!!selectedId && !etag)}>
              {selectedId ? "Add version" : "Create Profile"}</button>
          </div>
        </form> : <p className="muted">Your role can read simulator profiles but cannot create or change them.</p>}

        {feedback ? <p role="status" className="profile-admin-feedback">{feedback}</p> : null}
        {visibleReport ? <article className="panel stack profile-admin-report" aria-live="polite">
          <h4>{visibleReport.title}</h4>
          {visibleReport.validation.valid ? <p className="verify-ok">Configuration is valid.</p>
            : <p role="alert" className="inline-error">Configuration is not valid.</p>}
          <p className="muted">Simulator: <code>{visibleReport.validation.simulator ?? "Unresolved"}</code> · Catalogue digest:{" "}
            <code>{short(visibleReport.validation.catalogue_digest, 20)}</code></p>
          {localAvailability(visibleReport.validation) ? <p className="muted">Local availability: {localAvailability(visibleReport.validation)}. This is separate from configuration validity.</p> : null}
          {visibleReport.validation.errors.length ? <div><strong>Errors</strong><ul className="plain-list workflow-finding-error">
            {visibleReport.validation.errors.map((item, index) => <li key={`e-${index}`}><code>{item.code}</code>{item.field ? ` · ${item.field}` : ""} · {item.message}</li>)}
          </ul></div> : null}
          {visibleReport.validation.warnings.length ? <div><strong>Warnings</strong><ul className="plain-list workflow-finding-warning">
            {visibleReport.validation.warnings.map((item, index) => <li key={`w-${index}`}><code>{item.code}</code>{item.field ? ` · ${item.field}` : ""} · {item.message}</li>)}
          </ul></div> : null}
          {visibleReport.validation.clamped.length ? <div><strong>Resource Adjustments</strong><ul className="plain-list">
            {visibleReport.validation.clamped.map((item, index) => <li key={`c-${index}`}>
              {item.field}: requested <code>{item.requested}</code> → approved <code>{item.approved}</code> (source: {item.source})</li>)}
          </ul></div> : null}
          <p className="muted">Enabled Workflows: {visibleReport.validation.capabilities.stages.join(", ") || "none"} ·{" "}
            trace {visibleReport.validation.capabilities.trace_formats.join("/") || "none"} ·{" "}
            coverage {visibleReport.validation.capabilities.coverage ? "on" : "off"}</p>
        </article> : null}
      </div>
    </div>
    {drawerOpen ? <SimulatorCatalogueDrawer id={drawerId} entries={entries} loading={catalogue.loading}
      error={catalogue.error} selected={entryId} onRetry={catalogue.refresh} onClose={closeDrawer}
      onSelect={editing ? (id) => { selectSimulator(id); closeDrawer(); } : undefined} /> : null}
  </section>;
}
