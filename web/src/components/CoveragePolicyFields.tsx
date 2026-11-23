/** 新建及续跑共享的质量政策输入；空阈值不自动补基线。 */
import type { CoveragePolicyDraft } from "../lib/options";

interface Props {
  draft: CoveragePolicyDraft;
  enhanced: boolean;
  onChange: (patch: Partial<CoveragePolicyDraft>) => void;
}

export function CoveragePolicyFields({ draft, enhanced, onChange }: Props) {
  return (
    <fieldset className="stack">
      <legend>Coverage quality policy</legend>
      <label className="field">
        <span>Policy</span>
        <select value={draft.coverageMode} onChange={(event) => onChange({
          coverageMode: event.target.value as CoveragePolicyDraft["coverageMode"],
        })}>
          <option value="report-only">report-only — quality does not block delivery</option>
          <option value="required">required — explicit quality requirements must pass</option>
        </select>
      </label>
      <div className="form-grid">
        <label className="field">
          <span>Line minimum (%)</span>
          <input type="number" min="0" max="100" step="any" value={draft.coverageLineMin}
            placeholder="Not configured" onChange={(event) => onChange({ coverageLineMin: event.target.value })} />
        </label>
        <label className="field">
          <span>Toggle minimum (%)</span>
          <input type="number" min="0" max="100" step="any" value={draft.coverageToggleMin}
            placeholder="Not configured" onChange={(event) => onChange({ coverageToggleMin: event.target.value })} />
        </label>
      </div>
      <label>
        <input type="checkbox" disabled={!enhanced} checked={draft.functionalRequired}
          onChange={(event) => onChange({ functionalRequired: event.target.checked })} />
        Require every registered mandatory functional bin
      </label>
      <p className="muted">
        XML execution and quality are separate. Thresholds apply to every registered public suite;
        missing reports and zero denominators are unknown. No default quality baseline is assumed.
      </p>
    </fieldset>
  );
}
