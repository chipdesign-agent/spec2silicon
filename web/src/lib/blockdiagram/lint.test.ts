/**
 * 本地校验契约：只报图上事实、无驱动警告按块聚合、位宽不匹配可定位到线。
 */
import { describe, expect, it } from "vitest";

import { fifoStarterDesign } from "../rtlDesign";
import { docFromLegacy, emptyDoc } from "./doc";
import { countIssues, groupIssues, lintDoc, lintScope, syncValidation } from "./lint";
import { addBlockOps, applyOps, connectOps, patchBlockOps } from "./ops";
import type { CanvasBlock, CanvasDoc } from "./types";

function portId(block: CanvasBlock, direction: "input" | "output", index = 0): string {
  const ports = block.ports.filter((port) => port.direction === direction);
  const port = ports[index];
  if (port === undefined) {
    throw new Error(`missing ${direction} port`);
  }
  return port.id;
}

function withBlocks(...specs: Array<{ kind: "register" | "logic"; x: number; width?: number }>): CanvasDoc {
  let doc = emptyDoc("fifo");
  for (const spec of specs) {
    const result = addBlockOps(doc, null, spec.kind, { x: spec.x, y: 0 }, {
      ...(spec.width === undefined ? {} : { width: spec.width }),
    });
    doc = applyOps(doc, result.ops);
  }
  return doc;
}

describe("lintDoc", () => {
  it("reports nothing for the FIFO template", () => {
    const doc = docFromLegacy(fifoStarterDesign());
    expect(lintDoc(doc)).toEqual([]);
    expect(countIssues(lintDoc(doc))).toEqual({ errors: 0, warnings: 0, infos: 0 });
  });

  it("groups undriven pins per block instead of one warning per port", () => {
    const doc = withBlocks({ kind: "register", x: 0 });
    const [block] = Object.values(doc.blocks);
    expect(block).toBeDefined();
    if (block === undefined) {
      return;
    }
    const inputs = block.ports.filter((port) => port.direction === "input");
    expect(inputs.length).toBeGreaterThan(1);
    const issues = lintScope(doc, null);
    const warnings = issues.filter((issue) => issue.severity === "warning");
    expect(warnings).toHaveLength(2);
    const openInputs = warnings.find((issue) => issue.code === "input-open");
    expect(openInputs?.ports).toHaveLength(inputs.length);
    expect(openInputs?.block_id).toBe(block.id);
    expect(openInputs?.message).toContain(`${inputs.length} inputs have no driver`);
  });

  it("flags a width mismatch with net and port ids", () => {
    const doc = withBlocks({ kind: "register", x: 0, width: 8 }, { kind: "register", x: 300, width: 16 });
    const [source, sink] = Object.values(doc.blocks);
    if (source === undefined || sink === undefined) {
      return;
    }
    const connected = connectOps(doc, null, { block: source.id, port: portId(source, "output") }, {
      block: sink.id,
      port: portId(sink, "input"),
    });
    const wired = applyOps(doc, connected.ops);
    const issues = lintDoc(wired);
    const widthIssue = issues.find((issue) => issue.code === "net-width");
    expect(widthIssue).toBeDefined();
    expect(widthIssue?.severity).toBe("error");
    expect(widthIssue?.net_id).toBe("n1");
    expect(widthIssue?.block_id).toBe(sink.id);
    expect(widthIssue?.port_id).toBe(portId(sink, "input"));
    expect(countIssues(issues).errors).toBe(1);
  });

  it("detects duplicate names inside one scope", () => {
    const doc = withBlocks({ kind: "register", x: 0 }, { kind: "register", x: 300 });
    const ids = Object.keys(doc.blocks);
    const sourceName = doc.blocks[ids[0] ?? ""]?.name ?? "";
    const renamed = applyOps(doc, patchBlockOps(doc, ids[1] ?? "", { name: sourceName }));
    const issues = lintDoc(renamed);
    expect(issues.some((issue) => issue.code === "name-duplicate")).toBe(true);
  });

  it("reports an empty diagram as info", () => {
    const issues = lintDoc(emptyDoc("fifo"));
    expect(issues).toHaveLength(1);
    expect(issues[0]?.code).toBe("empty-scope");
    expect(issues[0]?.severity).toBe("info");
  });
});

describe("groupIssues", () => {
  it("collapses all issues of one block into a single group", () => {
    const doc = withBlocks({ kind: "register", x: 0 });
    const issues = lintDoc(doc);
    const groups = groupIssues(doc, issues);
    expect(groups).toHaveLength(1);
    expect(groups[0]?.issues).toHaveLength(issues.length);
    expect(groups[0]?.title).toBe(Object.values(doc.blocks)[0]?.name);
    expect(groups[0]?.severity).toBe("warning");
  });

  it("orders error groups before warning groups", () => {
    const doc = withBlocks({ kind: "register", x: 0, width: 8 }, { kind: "register", x: 300, width: 16 });
    const [source, sink] = Object.values(doc.blocks);
    if (source === undefined || sink === undefined) {
      return;
    }
    const wired = applyOps(doc, connectOps(doc, null, {
      block: source.id,
      port: portId(source, "output"),
    }, {
      block: sink.id,
      port: portId(sink, "input"),
    }).ops);
    const groups = groupIssues(wired, lintDoc(wired));
    expect(groups[0]?.severity).toBe("error");
  });

  it("exposes the synchronous validation service", () => {
    expect(syncValidation.kind).toBe("sync");
    expect(syncValidation.validate(emptyDoc("fifo"))).toHaveLength(1);
  });
});
