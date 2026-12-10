/**
 * RevisionFileDiff：并排对比必须真的去读两侧正文，读不到不能说成「没有差异」。
 *
 * 服务端 diff 端点只给预算内的 hunks（不含全文），所以这里断言的是：
 * 请求带的 `?revision_id=` 恰好是 diff 响应的 before/after、路径按段编码、
 * added/removed 只读存在的那一侧、binary 不发出任何读取、失败走权限/能力文案。
 * Monaco 分支在 jsdom 下不执行（`MODE === "test"` 直接走纯文本回退），
 * 因此这里覆盖的是回退路径与请求口径，不是 DiffEditor 的视觉效果。
 */
import { fireEvent, render, screen, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { createEnterpriseClient } from "../../api/enterprise";
import type { IdeSourceChange, IdeSourceFileView } from "../../api/ideDesigns";
import { HunkLines, RevisionFileDiff } from "./RevisionFileDiff";

const scope = { tenant: "tenant", project: "project", workspace: "main" };
const apiRoot = `/api/v3/workspaces/${scope.tenant}/${scope.project}/${scope.workspace}`;
const designId = "d".repeat(32);
const rev2 = "2".repeat(32);
const rev3 = "3".repeat(32);
const filesRoot = `${apiRoot}/designs/${designId}/files`;
const basePath = `${filesRoot}/rtl/fifo_top.sv?revision_id=${rev2}`;
const comparePath = `${filesRoot}/rtl/fifo_top.sv?revision_id=${rev3}`;
const baseText = "module fifo_top;\n  logic wr;\nendmodule\n";
const compareText = "module fifo_top;\n  logic rd;\nendmodule\n";
const baseChecksum = `sha256:${"1".repeat(64)}`;
const compareChecksum = `sha256:${"2".repeat(64)}`;

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function fileView(text: string, checksum: string, revisionId: string): IdeSourceFileView {
  return { schema: 1, design_id: designId, path: "rtl/fifo_top.sv", role: "source", text, checksum,
    size_bytes: text.length, source_version: null, source_checksum: null, revision_id: revisionId };
}

function change(overrides: Partial<IdeSourceChange> = {}): IdeSourceChange {
  return { path: "rtl/fifo_top.sv", change: "modified",
    before: { size_bytes: baseText.length }, after: { size_bytes: compareText.length },
    text_changed: true, hunks: ["@@ -1,3 +1,3 @@\n module fifo_top;\n-  logic wr;\n+  logic rd;\n endmodule\n"],
    omitted_reason: null, ...overrides };
}

function mount(target: IdeSourceChange, handler: (url: string, method: string) => Response) {
  const fetchImpl = vi.fn<typeof fetch>(async (input, init = {}) => {
    const url = String(input);
    const method = init.method ?? "GET";
    if (init.signal?.aborted) throw new DOMException("aborted", "AbortError");
    return handler(url, method);
  });
  const ide = createEnterpriseClient({ fetchImpl }).ide(scope);
  render(<RevisionFileDiff ide={ide} designId={designId} change={target} baseRevisionId={rev2}
    compareRevisionId={rev3} baseLabel="Base · Revision 2" compareLabel="Compare · Revision 3" />);
  return fetchImpl;
}

function readPaths(fetchImpl: ReturnType<typeof vi.fn>): string[] {
  return fetchImpl.mock.calls.map(([input]) => String(input));
}

it("reads both stored versions at exactly the revisions the diff was computed for", async () => {
  const fetchImpl = mount(change(), (url) => {
    if (url === basePath) return json(fileView(baseText, baseChecksum, rev2));
    if (url === comparePath) return json(fileView(compareText, compareChecksum, rev3));
    throw new Error(`Unexpected request: ${url}`);
  });
  fireEvent.click(screen.getByRole("button", { name: "Compare side by side" }));
  const panel = await screen.findByText("Base · Revision 2");
  expect(readPaths(fetchImpl)).toEqual([basePath, comparePath]);
  const sides = panel.closest(".revision-file-sides") as HTMLElement;
  expect(within(sides).getByRole("heading", { name: "Compare · Revision 3" })).toBeTruthy();
  expect(within(sides).getByRole("heading", { name: "Base · Revision 2" })).toBeTruthy();
  // 两侧正文各自成块：不能把两份文本拼在一起冒充并排。
  expect(within(sides).getAllByText(/module fifo_top;/)).toHaveLength(2);
  expect(within(sides).getByText(/logic wr;/)).toBeTruthy();
  expect(within(sides).getByText(/logic rd;/)).toBeTruthy();
  expect(screen.getByText(`Checksums ${baseChecksum} → ${compareChecksum}`)).toBeTruthy();
  expect(screen.getByRole("button", { name: "Hide side-by-side comparison" }).getAttribute("aria-expanded")).toBe("true");
  expect(fetchImpl.mock.calls.every(([, init]) => (init?.method ?? "GET") === "GET")).toBe(true);
});

it("reads only the side that exists when the file was added", async () => {
  const fetchImpl = mount(change({ change: "added", before: null, hunks: ["@@ -0,0 +1,3 @@\n+module fifo_top;\n"] }), (url) => {
    if (url === comparePath) return json(fileView(compareText, compareChecksum, rev3));
    throw new Error(`Unexpected request: ${url}`);
  });
  fireEvent.click(screen.getByRole("button", { name: "Compare side by side" }));
  const panel = await screen.findByText("Base · Revision 2");
  expect(readPaths(fetchImpl)).toEqual([comparePath]);
  const sides = panel.closest(".revision-file-sides") as HTMLElement;
  expect(within(sides).getByText("This revision has no such file.")).toBeTruthy();
  expect(within(sides).getByText(/logic rd;/)).toBeTruthy();
  expect(screen.getByText(`Checksums absent → ${compareChecksum}`)).toBeTruthy();
});

it("reports a denied file read as a failure instead of an empty comparison", async () => {
  const fetchImpl = mount(change(), (url) => {
    if (url === basePath) return json({ code: "FORBIDDEN", message: "no read scope" }, 403);
    if (url === comparePath) return json(fileView(compareText, compareChecksum, rev3));
    throw new Error(`Unexpected request: ${url}`);
  });
  fireEvent.click(screen.getByRole("button", { name: "Compare side by side" }));
  expect(await screen.findByText("You do not have permission to read this resource.")).toBeTruthy();
  expect(screen.queryByText("Base · Revision 2")).toBeNull();
  expect(screen.queryByText(/module fifo_top;/)).toBeNull();
  // Promise.all 会把两侧都发出去，失败的是读取结果而不是请求本身。
  expect(readPaths(fetchImpl)).toEqual([basePath, comparePath]);
});

it("refuses to compare a file the server will not treat as text", () => {
  const fetchImpl = mount(change({ omitted_reason: "binary", hunks: [], text_changed: true }), () => {
    throw new Error("no request is allowed for a binary file");
  });
  expect(screen.getByText(/no textual comparison is offered/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: /side-by-side/ })).toBeNull();
  expect(fetchImpl.mock.calls).toHaveLength(0);
});

it("keeps the truncation disclosed while the full text is being read", async () => {
  mount(change({ omitted_reason: "output_budget" }), (url) => {
    if (url === basePath) return json(fileView(baseText, baseChecksum, rev2));
    if (url === comparePath) return json(fileView(compareText, compareChecksum, rev3));
    throw new Error(`Unexpected request: ${url}`);
  });
  fireEvent.click(screen.getByRole("button", { name: "Compare side by side" }));
  expect(await screen.findByText(/cut short \(output_budget\)/)).toBeTruthy();
  expect(await screen.findByText("Base · Revision 2")).toBeTruthy();
});

it("says metadata changed rather than inventing a text difference", async () => {
  mount(change({ text_changed: false, hunks: [] }), (url) => {
    if (url === basePath) return json(fileView(baseText, baseChecksum, rev2));
    if (url === comparePath) return json(fileView(baseText, baseChecksum, rev3));
    throw new Error(`Unexpected request: ${url}`);
  });
  fireEvent.click(screen.getByRole("button", { name: "Compare side by side" }));
  expect(await screen.findByText("Only file metadata changed; the stored text is the same on both sides.")).toBeTruthy();
  const panel = await screen.findByText("Base · Revision 2");
  const sides = panel.closest(".revision-file-sides") as HTMLElement;
  // 两侧正文仍然如实呈现（它们确实相同），不因为「只看得到 hunks」而被略过。
  expect(within(sides).getAllByText(/module fifo_top;/)).toHaveLength(2);
  expect(screen.queryByText(/diff omitted/)).toBeNull();
});

it("colors server hunks by line prefix without rewriting a single character", () => {
  render(<HunkLines hunks={["@@ -1,2 +1,2 @@\n", " context\n", "-removed\n", "+added\n"]} />);
  const block = screen.getByText("@@ -1,2 +1,2 @@").closest("pre") as HTMLElement;
  const lines = [...block.querySelectorAll("span")];
  expect(lines.map((line) => line.textContent)).toEqual(["@@ -1,2 +1,2 @@", " context", "-removed", "+added"]);
  expect(lines[0]?.className).toContain("diff-hunk");
  expect(lines[1]?.className).toBe("canvas-diff-line ");
  expect(lines[2]?.className).toContain("diff-remove");
  expect(lines[3]?.className).toContain("diff-add");
});
