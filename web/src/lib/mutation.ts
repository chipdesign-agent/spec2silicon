/** 只根据已归档的脱敏 campaign 展示结果；缺条目不能得到百分比分数。 */
import type { MutationClass, MutationEvidence } from "../api/types";

const classes: MutationClass[] = ["acceptance", "data_path", "boundary", "reset", "timing",
  "output_hold", "configuration_hold", "concurrency"];
const digest = (value: string | null | undefined) => typeof value === "string" && /^sha256:[0-9a-f]{64}$/.test(value);

export function mutationMetrics(evidence: MutationEvidence) {
  const entries = evidence.entries ?? [];
  const inventory = entries.length === 8 && new Set(entries.map((entry) => entry.id)).size === 8
    && entries.every((entry, index) => entry.category === classes[index] && digest(entry.evidence_digest));
  const readable = entries.filter((entry) => entry.verdict === "KILLED" || entry.verdict === "SURVIVED").length;
  const killed = entries.filter((entry) => entry.verdict === "KILLED").length;
  const control = evidence.control;
  const complete = inventory && readable === 8 && entries.every((entry) => digest(entry.candidate_digest))
    && control?.status === "PASSED" && digest(control.golden_digest) && digest(control.evidence_digest)
    && Number.isSafeInteger(control.expected_suites) && control.expected_suites > 0
    && control.completed_suites === control.expected_suites
    && digest(evidence.bundle_digest) && digest(evidence.verification_digest) && digest(evidence.specification_digest)
    && evidence.quality_status === "evaluated" && evidence.report?.kind === "REPORT";
  return { total: 8, registered: entries.length, readable, killed, complete,
    score: complete ? killed * 100 / 8 : null };
}

export function mutationQuality(evidence: MutationEvidence): string {
  const metrics = mutationMetrics(evidence);
  if (!metrics.complete || metrics.score === null) return "unknown";
  const threshold = evidence.policy?.minimum_score;
  if (threshold == null) return "evaluated / no threshold configured";
  if (!Number.isFinite(threshold) || threshold < 0 || threshold > 100
      || evidence.quality_passed !== (metrics.score >= threshold)) return "unknown";
  return evidence.quality_passed ? "evaluated / met" : "evaluated / not met";
}
