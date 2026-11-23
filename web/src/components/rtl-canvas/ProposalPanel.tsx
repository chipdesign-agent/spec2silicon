/**
 * 局部 patch 提案面板：自然语言 + 逐文件 Diff + 显式跨文件确认。
 *
 * 服务端才是权威：路径/版本/checksum 由锚点与工程清单校验；确认前再次校验
 * graph/bundle 身份。确认只归档 patch、计划与复现 manifest，不启动 run。
 */
import { useMemo, useState } from "react";

import { ApiError } from "../../api/client";
import type {
  CanvasBundleFileV3,
  CanvasConfirmRequestBodyV3,
  CanvasConfirmViewV3,
  CanvasNodeAnchorV3,
  CanvasPatchChangeV3,
  CanvasProposalDetailViewV3,
  CanvasProposalRequestBodyV3,
  CanvasViewV3,
} from "../../api/enterprise";
import {
  composeChange,
  identityDrift,
  instructionError,
  isCrossFile,
  shortDigest,
} from "../../lib/canvas";
import { DiffView } from "./DiffView";

interface ProposalPanelProps {
  view: CanvasViewV3;
  anchor: CanvasNodeAnchorV3;
  createProposal: (body: CanvasProposalRequestBodyV3) => Promise<CanvasProposalDetailViewV3>;
  confirmProposal: (
    proposalId: string,
    body: CanvasConfirmRequestBodyV3,
  ) => Promise<CanvasConfirmViewV3>;
  onConfirmed?: (result: CanvasConfirmViewV3) => void;
  onClose?: () => void;
}

function bundleFile(
  view: CanvasViewV3,
  anchor: CanvasNodeAnchorV3,
  path: string,
): CanvasBundleFileV3 | undefined {
  return view.files.find((file) => file.path === path) ?? anchor.files.find((file) => file.path === path);
}

export function ProposalPanel({
  view,
  anchor,
  createProposal,
  confirmProposal,
  onConfirmed,
  onClose,
}: ProposalPanelProps) {
  // 工程清单优先；锚点文件结构兼容 BundleFile，仅在其缺失时兜底。
  const fileOptions = useMemo<CanvasBundleFileV3[]>(
    () => (view.files.length > 0 ? view.files : anchor.files),
    [view.files, anchor.files],
  );

  const [instruction, setInstruction] = useState("");
  const [path, setPath] = useState(anchor.files[0]?.path ?? fileOptions[0]?.path ?? "");
  const [diff, setDiff] = useState("");
  const [crossFile, setCrossFile] = useState(false);
  const [changes, setChanges] = useState<CanvasPatchChangeV3[]>([]);
  const [proposal, setProposal] = useState<CanvasProposalDetailViewV3 | null>(null);
  const [result, setResult] = useState<CanvasConfirmViewV3 | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [stale, setStale] = useState(false);

  const inputProblem = instructionError(instruction);
  const hasCrossChange = changes.some((change) => isCrossFile(change, anchor));
  const proposalDrift = proposal === null
    ? null
    : identityDrift(view, {
        graph_revision: proposal.graph_revision,
        bundle_digest: proposal.bundle_digest,
      });

  const addChange = () => {
    setError(null);
    const file = bundleFile(view, anchor, path);
    if (file === undefined) {
      setError("Select a file that belongs to this run's bundle.");
      return;
    }
    if (diff.trim().length === 0) {
      setError("Paste a unified diff before adding a file change.");
      return;
    }
    if (changes.some((change) => change.path === file.path)) {
      setError("This file already has a change; remove it before editing again.");
      return;
    }
    const change = composeChange(file, diff);
    if (isCrossFile(change, anchor) && !crossFile) {
      setError("This file is outside the anchor: tick the cross-file declaration first.");
      return;
    }
    setChanges((current) => [...current, change]);
    setDiff("");
  };

  const removeChange = (target: string) => {
    setChanges((current) => current.filter((change) => change.path !== target));
  };

  const submitProposal = async () => {
    setError(null);
    if (inputProblem !== null) {
      setError(inputProblem);
      return;
    }
    if (changes.length === 0) {
      setError("Add at least one file change.");
      return;
    }
    if (hasCrossChange && !crossFile) {
      setError("Cross-file changes must be declared explicitly.");
      return;
    }
    setBusy(true);
    try {
      const created = await createProposal({
        graph_revision: view.graph_revision,
        bundle_digest: view.bundle_digest,
        node_id: anchor.node_id,
        instruction: instruction.trim(),
        changes,
        cross_file: hasCrossChange,
      });
      setProposal(created);
      setStale(false);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
      if (cause instanceof ApiError && cause.status === 409) {
        setStale(true);
      }
    } finally {
      setBusy(false);
    }
  };

  const confirm = async () => {
    if (proposal === null) {
      return;
    }
    setError(null);
    setBusy(true);
    try {
      const confirmed = await confirmProposal(proposal.proposal_id, {
        graph_revision: view.graph_revision,
        bundle_digest: view.bundle_digest,
      });
      setResult(confirmed);
      onConfirmed?.(confirmed);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
      if (cause instanceof ApiError && cause.status === 409) {
        setStale(true);
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="canvas-proposal">
      <div className="row">
        <strong>Local patch proposal</strong>
        <span className="badge badge-muted">anchor {anchor.node_id}</span>
        <span className="grow" />
        {onClose ? (
          <button type="button" className="button" onClick={onClose} disabled={busy}>
            Close
          </button>
        ) : null}
      </div>

      <p className="muted">
        Tests, reference models, formal assets and hidden material cannot be patched. Interface or
        parameter changes must start a new run.
      </p>

      <label>
        <span>Instruction (≤ 8 KiB)</span>
        <textarea
          value={instruction}
          onChange={(event) => setInstruction(event.target.value)}
          rows={3}
          placeholder="Fix the FIFO write pointer wrap without changing the interface"
          disabled={busy || proposal !== null}
        />
      </label>
      {instruction.length > 0 && inputProblem !== null ? (
        <p className="inline-error">{inputProblem}</p>
      ) : null}

      {proposal === null ? (
        <>
          <div className="row">
            <label>
              <span>File</span>
              <select value={path} onChange={(event) => setPath(event.target.value)} disabled={busy}>
                {fileOptions.map((file) => (
                  <option key={file.path} value={file.path}>
                    {file.path} (v{file.artifact.version})
                  </option>
                ))}
              </select>
            </label>
            <label className="row">
              <input
                type="checkbox"
                checked={crossFile}
                onChange={(event) => setCrossFile(event.target.checked)}
                disabled={busy}
              />
              <span>Declare cross-file change</span>
            </label>
          </div>

          <label>
            <span>Unified diff</span>
            <textarea
              value={diff}
              onChange={(event) => setDiff(event.target.value)}
              rows={6}
              className="mono"
              placeholder={"--- a/rtl/fifo.sv\n+++ b/rtl/fifo.sv\n@@ -1,1 +1,1 @@\n-...\n+..."}
              disabled={busy}
            />
          </label>
          <div className="row">
            <button type="button" className="button" onClick={addChange} disabled={busy}>
              Add file change
            </button>
            <button
              type="button"
              className="button"
              onClick={submitProposal}
              disabled={busy || changes.length === 0}
            >
              Propose patch
            </button>
          </div>

          {changes.length > 0 ? (
            <ul className="canvas-change-list">
              {changes.map((change) => (
                <li key={change.path}>
                  <div className="row">
                    <span className="mono">{change.path}</span>
                    <span className="badge badge-muted">base v{change.base_version}</span>
                    <span className="mono muted" title={change.base_checksum}>
                      {shortDigest(change.base_checksum)}
                    </span>
                    <span className="grow" />
                    <button type="button" className="button" onClick={() => removeChange(change.path)}>
                      Remove
                    </button>
                  </div>
                  <DiffView diff={change.diff} />
                </li>
              ))}
            </ul>
          ) : null}
        </>
      ) : null}

      {error ? <p className="inline-error">{error}</p> : null}
      {stale ? <p className="inline-error">Stale identity: reload Canvas before confirming.</p> : null}

      {proposal !== null ? (
        <div className="canvas-proposal-detail">
          <div className="row">
            <span className={`badge badge-${proposal.status === "proposed" ? "info" : "muted"}`}>
              {proposal.status}
            </span>
            <span className="mono">{proposal.proposal_id}</span>
            <span className="mono muted" title={proposal.checksum}>
              {shortDigest(proposal.checksum)}
            </span>
            {proposal.cross_file ? <span className="badge badge-warn">cross-file</span> : null}
          </div>
          <p>{proposal.instruction}</p>
          {proposal.cross_file_paths.length > 0 ? (
            <p className="muted mono">Declared extra files: {proposal.cross_file_paths.join(", ")}</p>
          ) : null}
          <ul className="canvas-change-list">
            {proposal.changes.map((change) => (
              <li key={change.path}>
                <div className="row">
                  <span className="mono">{change.path}</span>
                  <span className="badge badge-muted">base v{change.base_version}</span>
                  <span className="mono muted" title={change.base_checksum}>
                    {shortDigest(change.base_checksum)}
                  </span>
                </div>
                <DiffView diff={change.diff} />
              </li>
            ))}
          </ul>
          {proposal.notes.length > 0 ? (
            <ul className="canvas-notes">
              {proposal.notes.map((note) => (
                <li key={note} className="muted">
                  {note}
                </li>
              ))}
            </ul>
          ) : null}
          {proposalDrift ? <p className="inline-error">{proposalDrift}</p> : null}
          <div className="row">
            <button
              type="button"
              className="button"
              onClick={confirm}
              disabled={busy || stale || proposalDrift !== null || proposal.status !== "proposed"}
            >
              Confirm patch and archive plan
            </button>
            <span className="muted">
              Confirmation archives the patch, rerun plan and reproduction manifest; it does not
              start a run.
            </span>
          </div>
        </div>
      ) : null}

      {result !== null ? (
        <div className="canvas-plan">
          <div className="row">
            <span className="badge badge-info">patch confirmed</span>
            <span className="badge badge-muted">entry: {result.plan.entry}</span>
            <span className="badge badge-muted">no execution started</span>
          </div>
          <p>
            Manifest <span className="mono">{shortDigest(result.manifest.checksum)}</span> · required{" "}
            <span className="mono">{result.plan.required_stages.join(", ") || "none"}</span>
          </p>
          <p className="muted">{result.note}</p>
        </div>
      ) : null}
    </div>
  );
}
