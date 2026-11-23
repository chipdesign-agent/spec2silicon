/** 独立变异政策输入；不预设六设计质量基线。 */
import type { MutationPolicyDraft } from "../lib/options";

interface Props {
  draft: MutationPolicyDraft;
  enhanced: boolean;
  onChange: (patch: Partial<MutationPolicyDraft>) => void;
}

export function MutationPolicyFields({ draft, enhanced, onChange }: Props) {
  return <fieldset className="stack">
    <legend>Independent mutation assessment</legend>
    <label className="check-row"><input type="checkbox" checked={draft.mutation} disabled={!enhanced}
      onChange={(event) => onChange({ mutation: event.target.checked })} />Enable mutation (enhanced-v1 only)</label>
    {draft.mutation ? <div className="form-grid">
      <label className="field"><span>Mutation policy</span>
        <select value={draft.mutationMode} onChange={(event) => onChange({ mutationMode: event.target.value as MutationPolicyDraft["mutationMode"] })}>
          <option value="report-only">report-only — does not block delivery</option>
          <option value="required">required — explicit quality gate</option>
        </select>
      </label>
      <label className="field"><span>Minimum score (%)</span><input inputMode="decimal"
        placeholder="Not configured" value={draft.mutationMinimum}
        onChange={(event) => onChange({ mutationMinimum: event.target.value })} /></label>
    </div> : null}
    <p className="muted">Eight registered transforms per design. Golden public and hidden controls must pass first.
      Incomplete campaigns remain unknown; survived does not prove equivalence. No repair-rate gate is used.</p>
  </fieldset>;
}
