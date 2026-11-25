/** 向导草稿仅在浏览器本地保存；不包含连接令牌或模型密钥，也不上传。 */
import { initialForm, isDesignId, type RunFormState } from "./options";

export const RUN_DRAFT_KEY = "cda.new-run-draft.v1";

export function readRunDraft(storage: Pick<Storage, "getItem">): RunFormState | null {
  try {
    const raw: unknown = JSON.parse(storage.getItem(RUN_DRAFT_KEY) || "null");
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
    const draft = raw as Record<string, unknown>;
    if (typeof draft.design !== "string" || !isDesignId(draft.design)) return null;
    const defaults = initialForm(draft.design);
    for (const [key, value] of Object.entries(defaults)) {
      if (typeof value === "string" || typeof value === "boolean") {
        if (typeof draft[key] !== typeof value) return null;
      }
    }
    if (!["registered", "inline", "bundle", "generate"].includes(String(draft.rtlKind))
        || !["registered", "llm", "structured"].includes(String(draft.specSource))
        || !["legacy", "enhanced-v1"].includes(String(draft.verificationPackage))
        || !["", "small", "medium", "large"].includes(String(draft.resourceProfile))
        || !["", "live", "record", "replay"].includes(String(draft.llmMode))
        || !["none", "vcd", "fst"].includes(String(draft.traceFormat))
        || !["report-only", "required"].includes(String(draft.coverageMode))
        || !["report-only", "required"].includes(String(draft.mutationMode))) return null;
    if (!Array.isArray(draft.formalTasks) || !draft.formalTasks.every((item) => typeof item === "string")
        || !Array.isArray(draft.includeDirs) || !draft.includeDirs.every((item) => typeof item === "string")
        || !Array.isArray(draft.bundleFiles) || !draft.bundleFiles.every((item) => item && typeof item === "object"
          && typeof item.path === "string" && typeof item.text === "string" && ["source", "header"].includes(item.role))
        || !draft.parameters || typeof draft.parameters !== "object" || Array.isArray(draft.parameters)
        || !Object.values(draft.parameters).every(Number.isSafeInteger)) return null;
    const result = Object.fromEntries(Object.keys(defaults).map((key) => [key, draft[key]])) as unknown as RunFormState;
    result.bundleFiles = result.bundleFiles.map(({ path, text, role }) => ({ path, text, role }));
    return result;
  } catch { return null; }
}

export function writeRunDraft(storage: Pick<Storage, "setItem">, form: RunFormState): boolean {
  try {
    const fields = Object.fromEntries(Object.keys(initialForm(form.design)).map((key) => [key, form[key as keyof RunFormState]]));
    fields.bundleFiles = form.bundleFiles.map(({ path, text, role }) => ({ path, text, role }));
    storage.setItem(RUN_DRAFT_KEY, JSON.stringify(fields));
    return true;
  }
  catch { return false; }
}
