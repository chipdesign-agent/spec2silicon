/**
 * UD/tasks/:taskId/workflow：独立的 Verification Workflow 画布。
 *
 * 与 RTL 结构画布的边界（方案 §3.1）：不同的图模型、不同的草稿存储、不同的 API，
 * 只共享 Design / Revision 的只读上下文。这里改动草稿永远不会碰到已发布版本，
 * 发布用的图一律取自服务端草稿 head（If-Match 绑它），客户端传不进第二张图。
 *
 * 三态分栏是刻意的：结构错误（errorNodes）／环境未就绪（blockedNodes）／
 * 能力未知（readiness=unknown）在界面上不可能被读成同一件事，
 * 因为「没探测」永远不等于「能跑」。
 */
import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";

import type { IdeDesignClient } from "../api/ideDesigns";
import type {
  IdeControlEdge,
  IdeDataEdge,
  IdeVerificationClient,
  IdeWorkflowCapability,
  IdeWorkflowGraph,
  IdeWorkflowValidation,
  IdeWorkflowVersion,
} from "../api/ideVerification";
import type { WorkspaceClient } from "../api/workspace";
import { ApiError } from "../api/shared";
import { CapabilityNotice } from "../components/CapabilityNotice";
import { DesignShell } from "../components/design/DesignShell";
import { UnsavedChangesDialog } from "../components/UnsavedChangesDialog";
import { WorkflowSurface, type WorkflowRuntimeState, type WorkflowSurfaceSelection } from "../components/workflow/WorkflowSurface";
import { useAbortableLoad } from "../hooks/useAbortableLoad";
import { useAction } from "../hooks/useAction";
import { useUnsavedGuard } from "../hooks/useUnsavedGuard";
import {
  addNode,
  autoPosition,
  connectControl,
  connectData,
  controlEdgeKey,
  dataEdgeKey,
  disconnectControl,
  disconnectData,
  emptyGraph,
  findNode,
  graphEquals,
  layoutFromBatches,
  moveNode,
  orderBatches,
  patchNode,
  removeNode,
  renameNode,
  setTrigger,
  starterGraph,
  WORKFLOW_MAX_NODES,
} from "../lib/workflow/model";

interface Props {
  vf: IdeVerificationClient;
  api: WorkspaceClient;
  ide: IdeDesignClient;
  root: string;
  designId: string;
  taskId: string;
  canManage: boolean;
}

interface ConsoleEntry {
  level: "info" | "error";
  text: string;
  time: string;
}

const STARTER_KINDS = ["lint", "simulation"] as const;

function describe(cause: unknown): string {
  if (cause instanceof ApiError) {
    return `${cause.code || "REQUEST_FAILED"} (${cause.status}) ${cause.message}`;
  }
  return cause instanceof Error ? cause.message : "Request failed.";
}

/** 骨架只在目录里 lint 与 simulation 同时存在、且还放得下两个节点时可用。 */
function canInsertStarter(graph: IdeWorkflowGraph, capabilities: readonly IdeWorkflowCapability[]): boolean {
  const hasBoth = ["lint", "simulation"].every((kind) => capabilities.some((entry) => entry.kind === kind));
  return hasBoth && graph.nodes.length + 2 <= WORKFLOW_MAX_NODES;
}

export function DesignWorkflowPage({ vf, api, ide, root, designId, taskId, canManage }: Props) {
  const params = useParams();
  const taskHref = `${root}/designs/${encodeURIComponent(designId)}/tasks/${encodeURIComponent(params.taskId ?? taskId)}`;
  const capabilities = useAbortableLoad((signal) => vf.workflowCapabilities(taskId, signal), [vf, taskId]);
  const draft = useAbortableLoad((signal) => vf.workflowDraft(taskId, signal), [vf, taskId]);
  const versions = useAbortableLoad((signal) => vf.workflowVersions(taskId, { limit: 20 }, signal), [vf, taskId]);
  const binding = useAbortableLoad((signal) => vf.binding(taskId, signal), [vf, taskId]);
  const revisions = useAbortableLoad((signal) => ide.revisions(designId, { limit: 20 }, signal), [ide, designId]);
  const plans = useAbortableLoad((signal) => api.plans(taskId, signal), [api, taskId]);
  const profiles = useAbortableLoad((signal) => vf.simulatorProfiles({ status: "active", limit: 50 }, signal), [vf]);
  const runs = useAbortableLoad((signal) => api.taskRuns(taskId, signal), [api, taskId]);
  const action = useAction();

  const [graph, setGraph] = useState<IdeWorkflowGraph | null>(null);
  const [baseline, setBaseline] = useState<IdeWorkflowGraph | null>(null);
  const [etag, setEtag] = useState("");
  const [message, setMessage] = useState("");
  const [validation, setValidation] = useState<IdeWorkflowValidation | null>(null);
  const [selection, setSelection] = useState<WorkflowSurfaceSelection>({ nodeId: null, dataKey: null, controlKey: null });
  const [runtime, setRuntime] = useState<WorkflowRuntimeState | null>(null);
  const [runtimeGap, setRuntimeGap] = useState(0);
  const [overlayRun, setOverlayRun] = useState("");
  const [console_, setConsole] = useState<ConsoleEntry[]>([]);
  const [viewing, setViewing] = useState<IdeWorkflowVersion | null>(null);
  const loadedFor = useRef<string | null>(null);
  const reloadPending = useRef(false);

  function note(level: ConsoleEntry["level"], text: string) {
    setConsole((prev) => [...prev.slice(-79), { level, text, time: new Date().toLocaleTimeString() }]);
  }

  // 草稿只在服务端 head 真的换掉时才覆盖本地：手动刷新不能吞掉未保存的编辑。
  useEffect(() => {
    const resource = draft.data;
    if (!resource) {
      return;
    }
    const stamp = `${taskId}:${resource.body.version}:${resource.body.checksum}`;
    if (loadedFor.current === stamp) {
      // head 没变：只给一条确认，画布上的本地改动原样保留。
      if (reloadPending.current) {
        reloadPending.current = false;
        note("info", dirtyRef.current
          ? `Server draft head is unchanged (v${resource.body.version}); the unsaved local edits were kept.`
          : `Reloaded the draft head (v${resource.body.version}); the canvas already matched it.`);
      }
      return;
    }
    if (reloadPending.current && dirtyRef.current) {
      note("error", `The server draft head moved to v${resource.body.version}; the unsaved local edits were replaced.`);
    }
    reloadPending.current = false;
    loadedFor.current = stamp;
    const next = resource.body.graph ?? emptyGraph();
    setGraph(next);
    setBaseline(next);
    setEtag(resource.etag ?? "");
    setValidation(resource.body.validation);
    if (!resource.body.graph) {
      note("info", "No saved draft for this task yet; the canvas starts empty.");
    }
  }, [draft.data, taskId]);

  const dirty = graph !== null && baseline !== null && !graphEquals(graph, baseline);
  const dirtyRef = useRef(dirty);
  dirtyRef.current = dirty;
  const guard = useUnsavedGuard(dirty, (target) => `Leaving for ${target} discards the unsaved workflow edits on this canvas.`);

  const capabilityList = useMemo(() => capabilities.data?.items ?? [], [capabilities.data]);
  const editable = canManage && graph !== null;

  const apply = useCallback((mutation: { graph: IdeWorkflowGraph; error: string | null }) => {
    if (mutation.error) {
      note("error", mutation.error);
      return;
    }
    setGraph(mutation.graph);
  }, []);

  // Delete / Backspace 删掉当前选中的节点或边；输入控件里的按键不算。
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Delete" && event.key !== "Backspace") {
        return;
      }
      const target = event.target as HTMLElement | null;
      if (!editable || !graph || !target || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName)) {
        return;
      }
      if (selection.nodeId) {
        event.preventDefault();
        apply(removeNode(graph, selection.nodeId));
        setSelection({ nodeId: null, dataKey: null, controlKey: null });
      } else if (selection.dataKey) {
        event.preventDefault();
        apply(disconnectData(graph, selection.dataKey));
        setSelection({ nodeId: null, dataKey: null, controlKey: null });
      } else if (selection.controlKey) {
        event.preventDefault();
        apply(disconnectControl(graph, selection.controlKey));
        setSelection({ nodeId: null, dataKey: null, controlKey: null });
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [apply, editable, graph, selection]);

  function save() {
    if (!graph) {
      return;
    }
    void action.perform(
      () => vf.saveWorkflowDraft(taskId, graph, message.trim(), etag),
      (resource) => {
        const next = resource.body.graph ?? emptyGraph();
        loadedFor.current = `${taskId}:${resource.body.version}:${resource.body.checksum}`;
        setGraph(next);
        setBaseline(next);
        setEtag(resource.etag ?? "");
        setValidation(resource.body.validation);
        note("info", `Saved draft v${resource.body.version} (${resource.body.graph?.nodes.length ?? 0} node(s), checksum ${resource.body.checksum.slice(0, 12)}…).`);
        versions.refresh();
      },
      (cause) => note("error", describe(cause)),
    );
  }

  function validate() {
    void action.perform(
      () => vf.validateWorkflow(taskId, dirty && graph ? graph : undefined),
      (result) => {
        const report = result.body;
        setValidation(report);
        const errors = report.errors.length;
        const blocked = report.blocked.length;
        note(errors ? "error" : "info", `Server validation: ${errors} structural error(s), ${report.warnings.length} warning(s), ${blocked} node(s) not runnable here.`);
      },
      (cause) => note("error", describe(cause)),
    );
  }

  function publish() {
    void action.perform(
      () => vf.publishWorkflow(taskId, message.trim(), etag),
      (resource) => {
        const created = resource.body.created ? "published" : "already published";
        note("info", `Workflow v${resource.body.version.version} ${created} · DAG ${resource.body.version.dag_checksum.slice(0, 18)}…`);
        setValidation(resource.body.validation);
        draft.refresh();
        versions.refresh();
      },
      (cause) => note("error", describe(cause)),
    );
  }

  function loadVersion(versionId: string) {
    void action.perform(
      () => vf.workflowVersion(taskId, versionId),
      (detail) => setViewing(detail),
      (cause) => note("error", describe(cause)),
    );
  }

  function bind(next: { revision_id: string; plan_version_id: string | null; workflow_version_id: string | null; simulator_profile_id: string | null }) {
    const current = binding.data;
    if (!current?.etag) {
      note("error", "Binding ETag is unavailable; reload the task before changing pointers.");
      return;
    }
    void action.perform(
      () => vf.setBinding(taskId, { schema: 1, ...next }, current.etag ?? ""),
      () => {
        note("info", "Task binding updated.");
        binding.refresh();
      },
      (cause) => note("error", describe(cause)),
    );
  }

  function loadOverlay(runId: string) {
    setOverlayRun(runId);
    if (!runId) {
      setRuntime(null);
      setRuntimeGap(0);
      return;
    }
    void action.perform(
      () => api.run(runId),
      (detail) => {
        const byNode: WorkflowRuntimeState["byNode"] = {};
        let unmatched = 0;
        detail.stages.forEach((stage) => {
          if (graph && findNode(graph, stage.stage_id)) {
            byNode[stage.stage_id] = { state: stage.state, label: stage.state };
            return;
          }
          unmatched += 1;
        });
        setRuntime({ byNode });
        setRuntimeGap(unmatched);
        note("info", `Overlay from run ${runId.slice(0, 12)}…: ${Object.keys(byNode).length} node(s) matched, ${unmatched} stage(s) had no node on this canvas.`);
      },
      (cause) => note("error", describe(cause)),
    );
  }

  function autoLayout() {
    if (!graph) {
      return;
    }
    setGraph(layoutFromBatches(graph, validation?.batches?.length ? validation.batches : orderBatches(graph)));
    note("info", "Layout recomputed from the compiled batch order (layout only; structure unchanged).");
  }

  /**
   * 空图时直接落到骨架；非空图时逐个追加节点，绝不整图替换 ——
   * 否则一次点击就能把用户已经画好的图吞掉，而这个画布没有撤销栈。
   */
  function insertStarter() {
    if (!graph) {
      return;
    }
    if (!graph.nodes.length) {
      const seeded = starterGraph(capabilityList);
      if (!seeded) {
        note("error", "The server catalogue does not offer both lint and simulation; nothing was inserted.");
        return;
      }
      setGraph(seeded);
      setSelection({ nodeId: null, dataKey: null, controlKey: null });
      note("info", "Inserted the lint → simulation skeleton. The artifact ports are still yours to wire.");
      return;
    }
    let next = graph;
    const added: string[] = [];
    STARTER_KINDS.forEach((kind) => {
      const mutation = addNode(next, kind, capabilityList, autoPosition(next.nodes.length));
      if (mutation.error) {
        note("error", mutation.error);
        return;
      }
      next = mutation.graph;
      const node = next.nodes.at(-1);
      if (node) {
        added.push(node.id);
      }
    });
    const [lintId, simulationId] = added;
    if (lintId && simulationId) {
      const linked = connectControl(next, capabilityList, {
        source: lintId, target: simulationId, trigger: "on_success",
      });
      if (!linked.error) {
        next = linked.graph;
      } else {
        note("error", linked.error);
      }
    }
    setGraph(next);
    note("info", `Appended ${added.length} node(s) to the existing graph instead of replacing it.`);
  }

  const blockedNodes = useMemo(() => new Set((validation?.blocked ?? []).map((item) => item.node_id)), [validation]);
  const errorNodes = useMemo(() => new Set((validation?.errors ?? []).map((item) => item.node_id ?? "").filter(Boolean)), [validation]);
  const bindingBody = binding.data?.body ?? null;

  if (draft.error && !draft.data) {
    return <DesignShell root={root} designId={designId} current="tasks" eyebrow="Design task" title="Verification workflow"
      description="The task-level workflow canvas could not be loaded.">
      <CapabilityNotice error={draft.error} onRetry={draft.refresh} capability="Verification workflow draft" />
      <Link className="button" to={taskHref}>Back to the task</Link>
    </DesignShell>;
  }

  return <DesignShell root={root} designId={designId} current="tasks" eyebrow="Design task"
    title="Verification workflow"
    description="A verification-workflow@1 graph for this task: nodes are server-resolved recipes, never commands."
    context={<>task <code>{taskId}</code> · draft v{draft.data?.body.version ?? 0} · published revisions are never edited by this canvas</>}
    actions={<>
      <Link className="button" to={taskHref}>← Task</Link>
      <Link className="button" to={`${taskHref}/verify`}>Verify preflight</Link>
      <button type="button" className="button" onClick={() => { reloadPending.current = true; draft.refresh(); binding.refresh(); versions.refresh(); }}>Reload draft</button>
    </>}>
    <UnsavedChangesDialog guard={guard} />
    <CapabilityNotice error={capabilities.error} onRetry={capabilities.refresh} capability="Workflow node catalogue" />
    <CapabilityNotice error={action.error} capability="Workflow operations" />
    {draft.loading && !draft.data ? <p role="status">Loading the workflow draft…</p> : null}
    <div className="workflow-layout">
      <aside className="stack workflow-library" aria-labelledby="workflow-library-heading">
        <h2 id="workflow-library-heading">Node library</h2>
        <p className="muted">Port sets, artifact types and configuration limits come from the server catalogue.
          {" "}{capabilityList.length ? `Compiler v${capabilities.data?.compiler_version ?? "?"}.` : ""}</p>
        {capabilityList.length ? capabilityList.map((entry) => (
          <CapabilityCard key={entry.kind} entry={entry} disabled={!editable || !graph}
            onAdd={() => graph && apply(addNode(graph, entry.kind, capabilityList))} />
        )) : <p className="muted">No node kinds were returned.</p>}
      </aside>
      <main className="stack workflow-board">
        <div className="row wrap workflow-actions">
          <button type="button" className="button button-primary" disabled={!editable || !dirty || !etag || action.busy} onClick={save}>Save draft</button>
          <button type="button" className="button" disabled={!graph || action.busy} onClick={validate}>Validate</button>
          <button type="button" className="button" disabled={!editable || dirty || !etag || action.busy} onClick={publish}
            title={dirty ? "Publishing uses the saved draft head; save first." : undefined}>Publish version</button>
          <button type="button" className="button" disabled={!graph} onClick={autoLayout}>Auto layout</button>
          <button type="button" className="button" disabled={!editable || !graph || !canInsertStarter(graph, capabilityList)}
            onClick={insertStarter} title="Replaces an empty canvas, or appends the two nodes to the current graph">
            Insert lint → simulation</button>
          <label className="workflow-message"><span>Message</span>
            <input maxLength={500} value={message} onChange={(event) => setMessage(event.target.value)}
              placeholder="Why this draft changed" disabled={!editable} /></label>
        </div>
        <p role="status" className="muted">
          {dirty ? "Unsaved local edits. Saving writes the draft head only." : "Canvas matches the saved draft."}
          {" "}{graph ? `${graph.nodes.length} node(s), ${graph.data_edges.length} data edge(s), ${graph.control_edges.length} control edge(s).` : ""}
        </p>
        {graph ? <WorkflowSurface
          graph={viewing ? viewing.graph : graph}
          capabilities={capabilityList}
          selection={selection}
          runtime={runtime}
          blockedNodes={blockedNodes}
          errorNodes={errorNodes}
          readOnly={!editable || !!viewing}
          onSelect={setSelection}
          onMoveNode={(id, x, y) => graph && !viewing && apply(moveNode(graph, id, { x, y }))}
          onLink={(kind, edge) => {
            if (!graph || viewing) {
              return;
            }
            apply(kind === "data" ? connectData(graph, capabilityList, edge as IdeDataEdge) : connectControl(graph, capabilityList, edge as IdeControlEdge));
          }}
        /> : <p className="muted">Loading the canvas…</p>}
        {viewing ? <p role="status" className="dev-mode-banner">
          Showing published version v{viewing.version} read-only · <button type="button" className="button-link" onClick={() => setViewing(null)}>back to the draft</button>
        </p> : null}
        <section className="workflow-console" aria-labelledby="workflow-console-heading">
          <h2 id="workflow-console-heading">Console</h2>
          {validation ? <ul className="plain-list workflow-findings">
            {validation.errors.map((item, index) => <li key={`e-${index}`} className="workflow-finding-error">
              <code>{item.code}</code>{item.node_id ? ` · ${item.node_id}` : ""} · {item.message}</li>)}
            {validation.warnings.map((item, index) => <li key={`w-${index}`} className="workflow-finding-warning">
              <code>{item.code}</code>{item.node_id ? ` · ${item.node_id}` : ""} · {item.message}</li>)}
            {validation.blocked.map((item, index) => <li key={`b-${index}`} className="workflow-finding-blocked">
              <code>blocked</code> · {item.node_id} · {item.message}</li>)}
            {!validation.errors.length && !validation.warnings.length && !validation.blocked.length
              ? <li>Server validation reported no findings for {validation.valid ? "this graph." : "the last checked graph."}</li> : null}
          </ul> : <p className="muted">No validation result yet. Validate reads the saved head, or the canvas as it
            currently stands when you have unsaved edits.</p>}
          <ol className="workflow-console-log">
            {console_.length ? console_.map((entry, index) => <li key={index} className={`workflow-console-${entry.level}`}>
              <span className="muted">{entry.time}</span> {entry.text}</li>) : <li className="muted">No local operations recorded.</li>}
          </ol>
        </section>
      </main>
      <aside className="stack workflow-side" aria-labelledby="workflow-side-heading">
        <h2 id="workflow-side-heading" className="sr-title">Task context</h2>
        <WorkflowInspector
          graph={viewing ? viewing.graph : graph}
          capabilities={capabilityList}
          selection={selection}
          editable={editable && !viewing}
          onNodeChange={(mutation) => graph && apply(mutation)}
          onEdgeChange={(mutation) => graph && apply(mutation)}
          onDeleteData={() => selection.dataKey && graph && apply(disconnectData(graph, selection.dataKey))}
          onDeleteControl={() => selection.controlKey && graph && apply(disconnectControl(graph, selection.controlKey))}
        />
        <section className="panel stack" aria-labelledby="workflow-binding-heading">
          <h3 id="workflow-binding-heading">Task binding</h3>
          <p className="muted">The binding holds the pointers a run is built from. PUT replaces the whole set.</p>
          {binding.error ? <CapabilityNotice error={binding.error} onRetry={binding.refresh} capability="Task binding" /> : null}
          {bindingBody ? <BindingForm
            binding={bindingBody}
            revisions={revisions.data?.items ?? []}
            plans={plans.data?.items ?? []}
            versions={versions.data?.items ?? []}
            profiles={profiles.data?.items ?? []}
            editable={canManage && !!binding.data?.etag}
            onSave={bind} /> : <p className="muted">Loading the binding…</p>}
        </section>
        <section className="panel stack" aria-labelledby="workflow-versions-heading">
          <h3 id="workflow-versions-heading">Published versions</h3>
          <CapabilityNotice error={versions.error} onRetry={versions.refresh} capability="Workflow versions" />
          {versions.loading && !versions.data ? <p role="status">Loading versions…</p> : null}
          {versions.data ? (versions.data.items.length ? <ul className="plain-list">
            {versions.data.items.map((item) => <li key={item.workflow_version_id}>
              <button type="button" className="button-link" onClick={() => loadVersion(item.workflow_version_id)}>v{item.version}</button>
              {" "}· {item.node_count} nodes · DAG <code>{item.dag_checksum.slice(0, 14)}…</code>
              {" "}{new Date(item.created_at).toLocaleString()}
              {item.workflow_version_id === bindingBody?.workflow_version_id ? <span className="badge"> bound</span> : null}
            </li>)}
            {versions.data.has_more ? <li className="muted">More versions exist; the list is capped at 20 per page.</li> : null}
          </ul> : <p className="muted">Nothing published yet. Validate, then publish the saved draft.</p>) : null}
        </section>
        <section className="panel stack" aria-labelledby="workflow-runtime-heading">
          <h3 id="workflow-runtime-heading">Run overlay</h3>
          <p className="muted">Overlay stage states from one real run. Runtime state is never stored in the draft.</p>
          <label><span>Run</span>
            <select value={overlayRun} onChange={(event) => loadOverlay(event.target.value)}>
              <option value="">No overlay</option>
              {(runs.data ?? []).map((run) => <option key={run.run_id} value={run.run_id}>
                {run.run_id.slice(0, 12)}… · {run.state}</option>)}
            </select>
          </label>
          {runtimeGap ? <p className="muted">{runtimeGap} stage(s) in that run have no node on this canvas; they are
            listed here rather than drawn onto an unrelated node.</p> : null}
          <CapabilityNotice error={runs.error} onRetry={runs.refresh} capability="Task runs" />
        </section>
      </aside>
    </div>
  </DesignShell>;
}

function CapabilityCard({ entry, disabled, onAdd }: {
  entry: IdeWorkflowCapability; disabled: boolean; onAdd: () => void;
}) {
  return <article className="workflow-capability">
    <header>
      <strong>{entry.display}</strong>
      <span className={`badge badge-${entry.readiness}`}>{entry.readiness.replace("_", " ")}</span>
    </header>
    <p className="muted mono">{entry.kind}{entry.execution_stage ? ` · stage ${entry.execution_stage}` : " · orchestration only"}</p>
    <p className="muted workflow-capability-ports">
      in: {entry.inputs.length ? entry.inputs.map((port) => `${port.port} (${port.artifact_type}${port.required ? ", required" : ""})`).join(", ") : "none"}
      {" · "}out: {entry.outputs.length ? entry.outputs.map((port) => `${port.port} (${port.artifact_type})`).join(", ") : "none"}
    </p>
    {entry.requires_approval ? <p className="workflow-finding-warning">Needs human approval at run time.</p> : null}
    {entry.requires_simulation_evidence ? <p className="muted">Its conclusion cannot stand without simulation evidence.</p> : null}
    <button type="button" className="button" disabled={disabled} onClick={onAdd}>Add {entry.display}</button>
  </article>;
}

function WorkflowInspector({ graph, capabilities, selection, editable, onNodeChange, onEdgeChange, onDeleteData, onDeleteControl }: {
  graph: IdeWorkflowGraph | null;
  capabilities: readonly IdeWorkflowCapability[];
  selection: WorkflowSurfaceSelection;
  editable: boolean;
  onNodeChange: (mutation: { graph: IdeWorkflowGraph; error: string | null }) => void;
  onEdgeChange: (mutation: { graph: IdeWorkflowGraph; error: string | null }) => void;
  onDeleteData: () => void;
  onDeleteControl: () => void;
}) {
  const node = graph && selection.nodeId ? findNode(graph, selection.nodeId) : null;
  const dataEdge = graph && selection.dataKey
    ? graph.data_edges.find((edge) => dataEdgeKey(edge) === selection.dataKey) ?? null : null;
  const controlEdge = graph && selection.controlKey
    ? graph.control_edges.find((edge) => controlEdgeKey(edge) === selection.controlKey) ?? null : null;
  const capability = node ? capabilities.find((entry) => entry.kind === node.kind) ?? null : null;

  return <section className="panel stack" aria-labelledby="workflow-inspector-heading">
    <h3 id="workflow-inspector-heading">Inspector</h3>
    {!node && !dataEdge && !controlEdge ? <p className="muted">Select a node, a data link or a trigger link.</p> : null}
    {node ? <div className="stack">
      <label><span>Node id</span>
        <input value={node.id} disabled={!editable} maxLength={48}
          onChange={(event) => onNodeChange(renameNode(graph as IdeWorkflowGraph, node.id, event.target.value))} /></label>
      <label><span>Label</span>
        <input value={node.label} disabled={!editable} maxLength={120}
          onChange={(event) => onNodeChange(patchNode(graph as IdeWorkflowGraph, node.id, { label: event.target.value }))} /></label>
      <label><span>Gate</span>
        <select value={node.gate} disabled={!editable}
          onChange={(event) => onNodeChange(patchNode(graph as IdeWorkflowGraph, node.id, { gate: event.target.value as "all" | "any" }))}>
          <option value="all">all upstream</option>
          <option value="any">any upstream</option>
        </select></label>
      <p className="muted">{capability?.config_schema?.properties
        ? "Configuration is limited to the server-declared fields."
        : "This node kind declares no configuration."}</p>
      {capability ? Object.entries(capability.config_schema.properties ?? {}).map(([key, schema]) => (
        <ConfigField key={key} name={key} kind={schema.type ?? (schema.anyOf ? "optional" : "unknown")}
          enumValues={schema.enum} minimum={schema.minimum} maximum={schema.maximum}
          value={node.config[key]} disabled={!editable}
          onChange={(value) => onNodeChange(patchNode(graph as IdeWorkflowGraph, node.id, {
            config: { ...node.config, [key]: value },
          }))} />
      )) : null}
      {editable ? <button type="button" className="button" onClick={() => onNodeChange(removeNode(graph as IdeWorkflowGraph, node.id))}>
        Delete node</button> : null}
    </div> : null}
    {dataEdge ? <div className="stack">
      <p><code>{dataEdgeKey(dataEdge)}</code></p>
      <p className="muted">A data edge carries one artifact between compatible ports and may have a single driver.</p>
      {editable ? <button type="button" className="button" onClick={onDeleteData}>Delete data link</button> : null}
    </div> : null}
    {controlEdge ? <div className="stack">
      <p><code>{controlEdgeKey(controlEdge)}</code></p>
      <label><span>Trigger</span>
        <select value={controlEdge.trigger} disabled={!editable}
          onChange={(event) => onEdgeChange(setTrigger(graph as IdeWorkflowGraph, controlEdgeKey(controlEdge), event.target.value as IdeControlEdge["trigger"]))}>
          <option value="on_success">on_success</option>
          <option value="on_failure">on_failure</option>
          <option value="on_terminal">on_terminal</option>
        </select></label>
      <p className="muted">on_failure is only offered for nodes the server marks as verdict sources.</p>
      {editable ? <button type="button" className="button" onClick={onDeleteControl}>Delete trigger link</button> : null}
    </div> : null}
  </section>;
}

function ConfigField({ name, kind, enumValues, minimum, maximum, value, disabled, onChange }: {
  name: string;
  kind: string;
  enumValues?: unknown[];
  minimum?: number;
  maximum?: number;
  value: unknown;
  disabled: boolean;
  onChange: (value: unknown) => void;
}) {
  const label = name.replace(/_/g, " ");
  if (enumValues?.length) {
    return <label><span>{label}</span>
      <select value={String(value ?? enumValues[0])} disabled={disabled}
        onChange={(event) => onChange(event.target.value)}>
        {enumValues.map((option) => <option key={String(option)} value={String(option)}>{String(option)}</option>)}
      </select></label>;
  }
  if (kind === "boolean") {
    return <label><input type="checkbox" checked={value === true} disabled={disabled}
      onChange={(event) => onChange(event.target.checked)} /> {label}</label>;
  }
  if (kind === "integer" || kind === "number") {
    return <label><span>{label}</span>
      <input type="number" value={typeof value === "number" ? value : ""} min={minimum} max={maximum} disabled={disabled}
        onChange={(event) => {
          const raw = event.target.value;
          onChange(raw === "" ? undefined : kind === "integer" ? Math.trunc(Number(raw)) : Number(raw));
        }} /></label>;
  }
  if (kind === "string") {
    return <label><span>{label}</span>
      <input value={typeof value === "string" ? value : ""} disabled={disabled}
        onChange={(event) => onChange(event.target.value)} /></label>;
  }
  return <p className="muted">{label}: unsupported field type "{kind}"; edit it only through the documented configuration.</p>;
}

function BindingForm({ binding, revisions, plans, versions, profiles, editable, onSave }: {
  binding: { revision_id: string | null; plan_version_id: string | null; workflow_version_id: string | null; simulator_profile_id: string | null; binding_version: number };
  revisions: { revision_id: string; seq: number }[];
  plans: { plan_version_id: string; version: number }[];
  versions: { workflow_version_id: string; version: number }[];
  profiles: { profile_id: string; display_name: string; status: string }[];
  editable: boolean;
  onSave: (next: { revision_id: string; plan_version_id: string | null; workflow_version_id: string | null; simulator_profile_id: string | null }) => void;
}) {
  const [revision, setRevision] = useState(binding.revision_id ?? "");
  const [plan, setPlan] = useState(binding.plan_version_id ?? "");
  const [workflow, setWorkflow] = useState(binding.workflow_version_id ?? "");
  const [profile, setProfile] = useState(binding.simulator_profile_id ?? "");
  useEffect(() => {
    setRevision(binding.revision_id ?? "");
    setPlan(binding.plan_version_id ?? "");
    setWorkflow(binding.workflow_version_id ?? "");
    setProfile(binding.simulator_profile_id ?? "");
  }, [binding.binding_version, binding.revision_id, binding.plan_version_id, binding.workflow_version_id, binding.simulator_profile_id]);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    onSave({
      revision_id: revision,
      plan_version_id: plan || null,
      workflow_version_id: workflow || null,
      simulator_profile_id: profile || null,
    });
  }

  return <form className="stack" onSubmit={submit}>
    <p className="muted">Binding v{binding.binding_version}. Revision is required; empty pointers are cleared.</p>
    <label><span>Design revision</span>
      <select required value={revision} disabled={!editable} onChange={(event) => setRevision(event.target.value)}>
        <option value="">Choose a committed revision</option>
        {revisions.map((item) => <option key={item.revision_id} value={item.revision_id}>seq {item.seq} · {item.revision_id.slice(0, 12)}…</option>)}
      </select></label>
    <label><span>Plan version</span>
      <select value={plan} disabled={!editable} onChange={(event) => setPlan(event.target.value)}>
        <option value="">None</option>
        {plans.map((item) => <option key={item.plan_version_id} value={item.plan_version_id}>v{item.version}</option>)}
      </select></label>
    <label><span>Workflow version</span>
      <select value={workflow} disabled={!editable} onChange={(event) => setWorkflow(event.target.value)}>
        <option value="">None</option>
        {versions.map((item) => <option key={item.workflow_version_id} value={item.workflow_version_id}>v{item.version}</option>)}
      </select></label>
    <label><span>Simulator profile</span>
      <select value={profile} disabled={!editable} onChange={(event) => setProfile(event.target.value)}>
        <option value="">None</option>
        {profiles.map((item) => <option key={item.profile_id} value={item.profile_id}>{item.display_name} ({item.status})</option>)}
      </select></label>
    <div><button type="submit" className="button button-primary" disabled={!editable || !revision}>Save binding</button></div>
    {!editable ? <p className="muted">Your role can read the binding but cannot change it.</p> : null}
  </form>;
}
