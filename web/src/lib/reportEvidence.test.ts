import { beforeEach, expect, it, vi } from "vitest";
import { readBoundedBlob } from "../api/shared";
import { checksum, installEvidenceBrowserApis, reportFixture, runId, scope, xml } from "../test/reportFixtures";
import { parseManifest, parseResultsXml, stageDownloads, verifyDownload } from "./reportEvidence";

beforeEach(installEvidenceBrowserApis);
it("accepts schema v2 identities and lists all native evidence, including traces and receipts", () => {
  const fixture = reportFixture();
  const value = parseManifest(fixture.value, runId, 4, scope);
  expect(stageDownloads(value.stages[0]!.publication).map((ref) => ref.name)).toEqual(["results", "tool_execution", "input_receipt"]);
});
it.each([
  ["unknown version", (v: Record<string, unknown>) => { v.schema_version = 3; }],
  ["wrong generation", (v: Record<string, unknown>) => { v.generation = 8; }],
  ["missing stages", (v: Record<string, unknown>) => { delete v.stages; }],
])("rejects %s before rendering evidence", (_, mutate) => {
  const value = reportFixture().value;
  mutate(value);
  expect(() => parseManifest(value, runId, 4, scope)).toThrow();
});
it("rejects wrong workspace, duplicate stages, and mismatched attempt identities", () => {
  const a = reportFixture().value;
  expect(() => parseManifest(a, runId, 4, { ...scope, workspace: "other" })).toThrow(/identity/);
  a.stages.push(a.stages[0]!);
  expect(() => parseManifest(a, runId, 4, scope)).toThrow();
  const b = structuredClone(reportFixture().value);
  b.stages[0]!.publication.simulation.result.attempt.run_id = "b".repeat(32);
  expect(() => parseManifest(b, runId, 4, scope)).toThrow();
});
it("rejects a passed publication with invalid expected test counts", () => {
  const a = reportFixture().value;
  a.stages[0]!.publication.simulation.expected_tests = 7;
  expect(() => parseManifest(a, runId, 4, scope)).toThrow();
});
it("recomputes SHA-256 instead of trusting response headers", async () => {
  const file = { blob: new Blob([xml]), filename: "results.xml", checksum: checksum(xml), version: "2" };
  await expect(verifyDownload(file, checksum(xml), 2, file.blob.size)).resolves.toBe(file);
  await expect(verifyDownload({ ...file, blob: new Blob(["damaged"]) }, checksum(xml), 2)).rejects.toThrow(/byte checksum/);
  await expect(verifyDownload(file, checksum(xml), 3)).rejects.toThrow(/version/);
  await expect(verifyDownload(file, checksum(xml), 2, 1)).rejects.toThrow(/size/);
});
it("fails closed without WebCrypto and honors cancellation before hashing", async () => {
  const file = { blob: new Blob([xml]), filename: "results.xml", checksum: checksum(xml), version: "2" };
  const controller = new AbortController(); controller.abort();
  await expect(verifyDownload(file, file.checksum, 2, undefined, controller.signal)).rejects.toThrow();
  vi.stubGlobal("crypto", {});
  await expect(verifyDownload(file, file.checksum, 2)).rejects.toThrow(/secure browser/);
});
it("parses native testcase rows and distinguishes failure, error, skipped and unknown timing", () => {
  const text = '<testsuites><testsuite name="suite" tests="4" failures="1" errors="1" skipped="1"><testcase name="a" time="0.1"/><testcase name="b"><failure message="x &lt; y">trace</failure></testcase><testcase name="c" time="NaN"><error>tool</error></testcase><testcase name="d"><skipped/></testcase></testsuite></testsuites>';
  const parsed = parseResultsXml(text, { tests: 4, failures: 2, skipped: 1 });
  expect(parsed.consistent).toBe(true);
  expect(parsed.cases.map((c) => c.status)).toEqual(["PASSED", "FAILED", "ERROR", "SKIPPED"]);
  expect(parsed.cases[1]!.detail).toBe("x < y\ntrace");
  expect(parsed.cases[2]!.seconds).toBeNull();
});
it.each(['<!DOCTYPE testsuite [<!ENTITY x "expanded">]><testsuite/>', "<html/>", "<testsuite>", '<!ENTITY x SYSTEM "file:///secret"><testsuite/>'])("rejects unsafe or malformed XML: %s", (value) => {
  expect(() => parseResultsXml(value, { tests: 0, failures: 0, skipped: 0 })).toThrow();
});
it("reports mismatched counters without manufacturing missing testcase rows", () => {
  const parsed = parseResultsXml(xml, { tests: 7, failures: 0, skipped: 0 });
  expect(parsed.consistent).toBe(false);
  expect(parsed.cases).toHaveLength(1);
  expect(parseResultsXml(xml.replace('tests="1"', 'tests="9"'), { tests: 1, failures: 0, skipped: 0 }).consistent).toBe(false);
});
it("bounds streams without trusting Content-Length and cancels readers on overflow", async () => {
  const cancel = vi.fn();
  const response = new Response(new ReadableStream({ start(c) { c.enqueue(new Uint8Array(9)); }, cancel }));
  await expect(readBoundedBlob(response, 8)).rejects.toThrow(/limit/);
  expect(cancel).toHaveBeenCalledOnce();
  await expect(readBoundedBlob(new Response("1234", { headers: { "Content-Length": "100" } }), 8)).rejects.toThrow(/limit/);
});
it("cancels a pending stream read and never returns a partial blob", async () => {
  const cancel = vi.fn();
  const response = new Response(new ReadableStream({ cancel }));
  const controller = new AbortController();
  const loading = readBoundedBlob(response, 8, controller.signal);
  controller.abort();
  await expect(loading).rejects.toThrow();
  expect(cancel).toHaveBeenCalledOnce();
});
