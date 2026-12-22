import type { WaveformSignalView } from "../api/workspace";
import type { ManifestValue } from "./reportEvidence";
import type { RtlIndex } from "./rtlIndex";

export interface RtlEvidenceSignal {
  scope: string[];
  name: string;
  width: number;
}

export function requireRevisionEvidence(manifest: ManifestValue, index: Pick<RtlIndex, "design_id" | "revision_id" | "snapshot_hash">) {
  const run = manifest.run;
  if (run.design_id !== index.design_id || run.design_revision_id !== index.revision_id || run.snapshot_hash !== index.snapshot_hash) {
    throw new Error("This evidence belongs to a different RTL snapshot.");
  }
}

/** Allow a testbench prefix only when the entire RTL path, including its top, is present. */
export function matchingWaveforms(signals: WaveformSignalView[], top: string, target: RtlEvidenceSignal) {
  const path = [top, ...target.scope, target.name].join(".");
  return signals.filter(signal => signal.width === target.width && signal.name === target.name
    && (signal.path === path || signal.path.endsWith(`.${path}`)));
}
