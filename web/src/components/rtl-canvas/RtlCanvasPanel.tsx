/**
 * RTL Canvas 容器：加载双视图与锚点，挂接提案/计划接口。
 *
 * 所有动作都只调用只读或"归档提案/计划"的接口；确认不会启动 run，
 * 真正执行仍由既有 run 提交入口完成（保持 required 阶段与身份校验）。
 */
import { useEffect, useState } from "react";

import type {
  CanvasConfirmRequestBodyV3,
  CanvasConfirmViewV3,
  CanvasPlanViewV3,
  CanvasProposalDetailViewV3,
  CanvasProposalRequestBodyV3,
  EnterpriseClient,
  SpaceRefV3,
} from "../../api/enterprise";
import { useAbortableLoad } from "../../hooks/useAbortableLoad";
import { defaultNodeId } from "../../lib/canvas";
import { errorMessage } from "../../lib/errors";
import { Panel } from "../Panel";
import { AnchorPanel } from "./AnchorPanel";
import { PlanSummary } from "./PlanSummary";
import { ProposalPanel } from "./ProposalPanel";
import { StructureView } from "./StructureView";
import { TrajectoryView } from "./TrajectoryView";

interface RtlCanvasPanelProps {
  client: EnterpriseClient;
  space: SpaceRefV3;
  runId: string;
  attempt?: number;
}

export function RtlCanvasPanel({ client, space, runId, attempt = 1 }: RtlCanvasPanelProps) {
  const state = useAbortableLoad(
    (signal) => client.canvas(space, runId, attempt, signal),
    [client, space.tenant, space.project, space.workspace, runId, attempt],
  );
  const view = state.data;

  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [planView, setPlanView] = useState<CanvasPlanViewV3 | null>(null);
  const [planError, setPlanError] = useState<string | null>(null);
  const [planBusy, setPlanBusy] = useState(false);
  const [refineOpen, setRefineOpen] = useState(false);
  // 工具或资源声明变化只影响重跑计划，不降低 required 阶段。
  const [toolChanged, setToolChanged] = useState(false);
  const [resourcesChanged, setResourcesChanged] = useState(false);

  useEffect(() => {
    if (view === null) {
      return;
    }
    if (selectedNodeId === null || !view.anchors.some((anchor) => anchor.node_id === selectedNodeId)) {
      setSelectedNodeId(defaultNodeId(view));
    }
  }, [view, selectedNodeId]);

  const anchor = view?.anchors.find((item) => item.node_id === selectedNodeId) ?? null;

  const planRerun = async () => {
    if (anchor === null) {
      return;
    }
    setPlanBusy(true);
    setPlanError(null);
    try {
      const plan = await client.canvasRerunPlan(
        space,
        runId,
        {
          node_id: anchor.node_id,
          tool_changed: toolChanged,
          resources_changed: resourcesChanged,
        },
        attempt,
      );
      setPlanView(plan);
    } catch (cause) {
      setPlanError(errorMessage(cause));
    } finally {
      setPlanBusy(false);
    }
  };

  const fallback = async () => {
    setPlanBusy(true);
    setPlanError(null);
    try {
      const plan = await client.canvasFallback(space, runId, attempt);
      setPlanView(plan);
    } catch (cause) {
      setPlanError(errorMessage(cause));
    } finally {
      setPlanBusy(false);
    }
  };

  const createProposal = (
    body: CanvasProposalRequestBodyV3,
  ): Promise<CanvasProposalDetailViewV3> =>
    client.createCanvasProposal(space, runId, body, attempt);

  const confirmProposal = (
    proposalId: string,
    body: CanvasConfirmRequestBodyV3,
  ): Promise<CanvasConfirmViewV3> =>
    client.confirmCanvasProposal(space, runId, proposalId, body);

  const onConfirmed = (_result: CanvasConfirmViewV3) => {
    // 刷新后 modified 标签由服务端按已确认提案重算；不在这里伪造节点状态。
    state.refresh();
  };

  return (
    <Panel
      title="Enterprise canvas (read-only)"
      hint="Server-built from the archived report; read-only. Layout and zoom never change identity or gates."
      actions={
        <div className="row">
          <button type="button" className="button" onClick={state.refresh} disabled={state.loading}>
            {state.loading ? "Refreshing…" : "Refresh"}
          </button>
          <button
            type="button"
            className="button"
            onClick={fallback}
            disabled={planBusy || view === null}
            title="Rebuild from the previous bundle as a new run; history is preserved."
          >
            Fallback to old bundle
          </button>
        </div>
      }
    >
      {state.error ? <p className="inline-error">{errorMessage(state.error)}</p> : null}
      {view === null ? (
        <p className="muted">{state.loading ? "Loading Canvas…" : "Canvas is unavailable for this run."}</p>
      ) : (
        <div className="stack">
          <div className="canvas-views">
            <section>
              <h3>Structure</h3>
              <StructureView projection={view.structure} />
            </section>
            <section>
              <h3>Trajectory</h3>
              <TrajectoryView
                nodes={view.trajectory}
                edges={view.edges}
                selectedNodeId={selectedNodeId}
                onSelectNode={(nodeId) => {
                  setSelectedNodeId(nodeId);
                  setRefineOpen(false);
                  setPlanView(null);
                  setPlanError(null);
                }}
              />
            </section>
          </div>

          <section>
            <h3>Node anchor</h3>
            {anchor === null ? (
              <p className="muted">Select a stage node to inspect its anchor.</p>
            ) : (
              <AnchorPanel
                anchor={anchor}
                view={view}
                onRefine={() => setRefineOpen(true)}
                onPlanRerun={planRerun}
                planBusy={planBusy}
              />
            )}
            <div className="row">
              <label className="row">
                <input
                  type="checkbox"
                  checked={toolChanged}
                  onChange={(event) => setToolChanged(event.target.checked)}
                />
                <span>Tool binding changed</span>
              </label>
              <label className="row">
                <input
                  type="checkbox"
                  checked={resourcesChanged}
                  onChange={(event) => setResourcesChanged(event.target.checked)}
                />
                <span>Resource request changed</span>
              </label>
              <span className="muted">
                Declared changes rerun dependent stages; gates never drop.
              </span>
            </div>
          </section>

          {planError ? <p className="inline-error">{planError}</p> : null}
          {planView ? (
            <section>
              <div className="row">
                <h3>Plan</h3>
                <span className="grow" />
                <button type="button" className="button" onClick={() => setPlanView(null)}>
                  Dismiss
                </button>
              </div>
              <PlanSummary view={planView} />
            </section>
          ) : null}

          {anchor !== null && refineOpen ? (
            <ProposalPanel
              key={anchor.node_id}
              view={view}
              anchor={anchor}
              createProposal={createProposal}
              confirmProposal={confirmProposal}
              onConfirmed={onConfirmed}
              onClose={() => setRefineOpen(false)}
            />
          ) : null}

          <ul className="canvas-notes">
            {view.notes.map((note) => (
              <li key={note} className="muted">
                {note}
              </li>
            ))}
          </ul>
        </div>
      )}
    </Panel>
  );
}
