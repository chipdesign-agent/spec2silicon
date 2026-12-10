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
import { useMemo, useState } from "react";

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
const STAGE_CHOICES: readonly IdeStageKind[] = [
  "lint", "simulation", "formal", "coverage", "mutation", "synthesis", "netlist", "schematic",
];

const NAME_PATTERN = /^[a-z][a-z0-9._-]{0,63}$/;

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

export function SimulatorProfileManager({ vf, canManage }: { vf: IdeVerificationClient; canManage: boolean }) {
  const profiles = useAbortableLoad((signal) => vf.simulatorProfiles({ limit: 50 }, signal), [vf]);
  const catalogue = useAbortableLoad((signal) => vf.simulatorCatalogue(true, signal), [vf]);
  const action = useAction();
  const keys = useOperationKey();

  const [selectedId, setSelectedId] = useState("");
  const [report, setReport] = useState<{ title: string; validation: IdeProfileValidation } | null>(null);
  const [feedback, setFeedback] = useState("");
  const [formError, setFormError] = useState("");

  const [name, setName] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [description, setDescription] = useState("");
  const [message, setMessage] = useState("");
  const [entryId, setEntryId] = useState("");
  const [hdl, setHdl] = useState("");
  const [trace, setTrace] = useState<IdeTraceChoice>("none");
  const [coverage, setCoverage] = useState(false);
  const [stages, setStages] = useState<IdeStageKind[]>(["simulation"]);
  const [cpus, setCpus] = useState(2);
  const [memoryMib, setMemoryMib] = useState(2048);
  const [timeoutS, setTimeoutS] = useState(600);
  const [providerId, setProviderId] = useState("");
  const [notes, setNotes] = useState("");

  const entries = useMemo(() => catalogue.data?.items ?? [], [catalogue.data]);
  const entry: IdeSimulatorCatalogueEntry | null = useMemo(
    () => entries.find((item) => item.catalogue_profile_id === entryId) ?? null,
    [entries, entryId],
  );
  const hdlOptions = useMemo(() => entry?.hdl_standards ?? [], [entry]);
  const traceOptions = useMemo<IdeTraceChoice[]>(
    () => ["none", ...(entry?.trace_formats ?? []).filter((format) => format === "vcd" || format === "fst")],
    [entry],
  );

  const spec: IdeProfileSpec = {
    schema: 1,
    catalogue_profile_id: entryId,
    hdl_standard: (hdl || hdlOptions[0] || "verilog-2005") as IdeHdlStandard,
    trace_format: trace,
    coverage,
    // simulation 永远在列：服务端把这条写死（判定门槛必须落在真实仿真证据上）。
    stages: Array.from(new Set([...stages, "simulation" as IdeStageKind])).sort() as IdeStageKind[],
    resources: { cpus, memory_mib: memoryMib, timeout_s: timeoutS },
    provider_id: providerId.trim() || null,
    notes,
  };

  const detail = useAbortableLoad(
    async (signal) => (selectedId ? vf.profile(selectedId, signal) : null),
    [vf, selectedId],
  );
  const versions = useAbortableLoad(
    async (signal) => (selectedId ? vf.profileVersions(selectedId, { limit: 20 }, signal) : null),
    [vf, selectedId],
  );
  const etag = detail.data?.etag ?? "";
  const detailBody = detail.data?.body ?? null;

  function refreshAll() {
    profiles.refresh();
    detail.refresh();
    versions.refresh();
  }

  function checkSpec() {
    setFormError("");
    if (!entryId) {
      setFormError("Choose an approved catalogue entry first.");
      return;
    }
    void action.perform(
      () => vf.previewProfile(spec),
      (resource) => setReport({ title: "Draft checked against the catalogue (nothing was saved)", validation: resource.body }),
      (cause) => setFeedback(describe(cause)),
    );
  }

  function createProfile() {
    setFormError("");
    if (!NAME_PATTERN.test(name)) {
      setFormError("The profile name must be lowercase, start with a letter, and stay under 64 characters.");
      return;
    }
    if (!displayName.trim() || !entryId) {
      setFormError("A display name and a catalogue entry are required.");
      return;
    }
    void action.perform(
      () => vf.createProfile({
        schema: 1, name, display_name: displayName.trim(), description, spec, message,
      }, keys.get(`profile-create:${name}:${spec.catalogue_profile_id}:${spec.hdl_standard}`)),
      (resource) => {
        setReport({ title: `Created ${resource.body.profile.name}`, validation: resource.body.validation });
        setFeedback(resource.body.created
          ? `Profile ${short(resource.body.profile.profile_id, 20)} created with version v${resource.body.version.version}.`
          : `Replayed the earlier create for the same name and body — created=false, nothing was written twice.`);
        setSelectedId(resource.body.profile.profile_id);
        keys.clear();
        refreshAll();
      },
      (cause) => setFeedback(describe(cause)),
    );
  }

  function addVersion() {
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
      (cause) => setFeedback(describe(cause)),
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

  return <section className="stack profile-admin" aria-labelledby="profile-admin-heading">
    <h2 id="profile-admin-heading">Simulator profiles (workspace)</h2>
    <p className="muted">A profile pins the recipe identity, HDL standard, trace format, coverage flag and resource
      {" "}ceiling for a set of stages. Versions are immutable; the recipe itself always comes from the approved catalogue.</p>

    <CapabilityNotice error={profiles.error} onRetry={profiles.refresh} capability="Simulator profiles" />
    <CapabilityNotice error={catalogue.error} onRetry={catalogue.refresh} capability="Simulator catalogue" />

    <div className="profile-admin-columns">
      <div className="stack">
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
              <td><button type="button" className="button" onClick={() => { setSelectedId(item.profile_id); setFeedback(""); setReport(null); }}>Open</button></td>
            </tr>)}
            {profiles.data.has_more ? <tr><td colSpan={6} className="muted">More profiles exist; this page shows the first 50.</td></tr> : null}
            </tbody>
          </table>
        </div> : <p className="muted">No simulator profile has been created in this workspace yet.</p>) : null}

        <h3>Approved catalogue</h3>
        {catalogue.data ? (catalogue.data.items.length ? <ul className="plain-list">
          {catalogue.data.items.map((item) => <li key={item.catalogue_profile_id}>
            <strong>{item.display_name}</strong> <code>{item.catalogue_profile_id}</code>
            {" "}<span className={`badge badge-${item.availability}`}>{item.availability}</span>
            {item.experimental ? <span className="badge">experimental</span> : null}
            <div className="muted">{item.simulator} · {item.top_level_lang} · {item.hdl_standards.join(", ")} ·{" "}
              trace {item.trace_formats.join("/") || "none"} · {item.coverage ? "coverage capable" : "no coverage"} ·{" "}
              {item.local_runnable ? "runs on this host" : "not runnable here"}</div>
            <div className="muted">{item.description}</div>
          </li>)}
        </ul> : <p className="muted">The catalogue returned no entries; no profile can be created until one is approved.</p>)
          : <p className="muted">Loading the catalogue…</p>}
      </div>

      <div className="stack">
        <h3>{selectedId ? `Selected: ${detailBody?.name ?? "loading…"}` : "Draft a profile"}</h3>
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
            <button type="button" className="button" onClick={() => { setSelectedId(""); setReport(null); setFeedback(""); }}>Close</button>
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

        {canManage ? <form className="stack" onSubmit={(event) => { event.preventDefault(); selectedId ? addVersion() : createProfile(); }}>
          <h4>{selectedId ? "Add a version to the selected profile" : "New profile"}</h4>
          {!selectedId ? <>
            <label><span>Name</span><input value={name} maxLength={64} onChange={(event) => setName(event.target.value.trim())}
              placeholder="verilator-default" /></label>
            <label><span>Display name</span><input value={displayName} maxLength={128}
              onChange={(event) => setDisplayName(event.target.value)} placeholder="Verilator (default)" /></label>
            <label><span>Description</span><input value={description} maxLength={500}
              onChange={(event) => setDescription(event.target.value)} /></label>
          </> : null}
          <label><span>Catalogue entry</span>
            <select value={entryId} onChange={(event) => { setEntryId(event.target.value); setHdl(""); setTrace("none"); setCoverage(false); }}>
              <option value="">Choose an approved entry</option>
              {entries.map((item) => <option key={item.catalogue_profile_id} value={item.catalogue_profile_id}>
                {item.display_name} · {item.availability}{item.local_runnable ? "" : " · not runnable here"}
              </option>)}
            </select></label>
          <p className="muted">The simulator binary, arguments and image are never typed here; the server resolves them
            {" "}from the catalogue id and reports what it found.</p>
          <label><span>HDL standard</span>
            <select value={spec.hdl_standard} disabled={!entry} onChange={(event) => setHdl(event.target.value)}>
              {hdlOptions.map((option) => <option key={option} value={option}>{option}</option>)}
            </select></label>
          <label><span>Trace format</span>
            <select value={trace} disabled={!entry} onChange={(event) => setTrace(event.target.value as IdeTraceChoice)}>
              {traceOptions.map((option) => <option key={option} value={option}>{option}</option>)}
            </select></label>
          <label><input type="checkbox" checked={coverage} disabled={!entry?.coverage}
            onChange={(event) => setCoverage(event.target.checked)} /> Collect coverage</label>
          <fieldset className="profile-admin-stages">
            <legend>Approved stages</legend>
            {STAGE_CHOICES.map((stage) => <label key={stage}><input type="checkbox" checked={stages.includes(stage) || stage === "simulation"}
              disabled={stage === "simulation" || !canManage}
              onChange={(event) => setStages((current) => event.target.checked
                ? Array.from(new Set([...current, stage]))
                : current.filter((item) => item !== stage))} /> {stage}</label>)}
            <p className="muted">simulation is fixed on: a profile that does not approve it could not produce a verdict.</p>
          </fieldset>
          <div className="row wrap profile-admin-resources">
            <label><span>CPUs</span><input type="number" min={1} max={64} value={cpus}
              onChange={(event) => setCpus(Math.trunc(Number(event.target.value) || 0))} /></label>
            <label><span>Memory (MiB)</span><input type="number" min={256} max={262144} value={memoryMib}
              onChange={(event) => setMemoryMib(Math.trunc(Number(event.target.value) || 0))} /></label>
            <label><span>Timeout (s)</span><input type="number" min={1} max={86400} value={timeoutS}
              onChange={(event) => setTimeoutS(Math.trunc(Number(event.target.value) || 0))} /></label>
          </div>
          <label><span>Provider id (optional)</span><input value={providerId} maxLength={128}
            placeholder="blank keeps the stage local" onChange={(event) => setProviderId(event.target.value)} /></label>
          <p className="muted">A provider id must already be registered and approved; an unknown id is rejected by the
            {" "}server rather than silently falling back to local execution.</p>
          <label><span>Notes</span><input value={notes} maxLength={500} onChange={(event) => setNotes(event.target.value)} /></label>
          <label><span>Message</span><input value={message} maxLength={500}
            placeholder="Why this profile/version was written" onChange={(event) => setMessage(event.target.value)} /></label>
          {formError ? <p role="alert" className="inline-error">{formError}</p> : null}
          <div className="row wrap">
            <button type="button" className="button" disabled={!entryId || action.busy} onClick={checkSpec}>Check draft</button>
            <button type="submit" className="button button-primary" disabled={!entryId || action.busy || (!!selectedId && !etag)}>
              {selectedId ? "Add version" : "Create profile"}</button>
          </div>
          {selectedId ? <p className="muted">Adding a version needs the profile ETag shown above. Identical bodies are
            {" "}deduplicated by the server, so pressing twice does not create two versions.</p> : null}
        </form> : <p className="muted">Your role can read simulator profiles but cannot create or change them.</p>}

        {feedback ? <p role="status" className="profile-admin-feedback">{feedback}</p> : null}
        {report ? <article className="panel stack profile-admin-report">
          <h4>{report.title}</h4>
          <p className="muted">simulator <code>{report.validation.simulator}</code> · {report.validation.local_runnable
            ? "locally runnable" : "not runnable on this host"} · availability <strong>{report.validation.availability}</strong>{" "}
            · catalogue digest <code>{short(report.validation.catalogue_digest, 20)}</code></p>
          {report.validation.valid ? <p className="verify-ok">The catalogue accepted the draft.</p>
            : <p role="alert" className="inline-error">The draft is not valid; nothing was saved.</p>}
          {report.validation.errors.length ? <ul className="plain-list workflow-finding-error">
            {report.validation.errors.map((item, index) => <li key={`e-${index}`}><code>{item.code}</code>{item.field ? ` · ${item.field}` : ""} · {item.message}</li>)}
          </ul> : null}
          {report.validation.warnings.length ? <ul className="plain-list workflow-finding-warning">
            {report.validation.warnings.map((item, index) => <li key={`w-${index}`}><code>{item.code}</code>{item.field ? ` · ${item.field}` : ""} · {item.message}</li>)}
          </ul> : null}
          {report.validation.clamped.length ? <ul className="plain-list">
            {report.validation.clamped.map((item, index) => <li key={`c-${index}`}>
              {item.field}: requested <code>{item.requested}</code> → approved <code>{item.approved}</code> (source: {item.source})</li>)}
          </ul> : <p className="muted">No resource was clamped for this draft.</p>}
          <p className="muted">Approved stages: {report.validation.capabilities.stages.join(", ") || "none"} ·{" "}
            trace {report.validation.capabilities.trace_formats.join("/") || "none"} ·{" "}
            coverage {report.validation.capabilities.coverage ? "on" : "off"}</p>
        </article> : null}
      </div>
    </div>
  </section>;
}
