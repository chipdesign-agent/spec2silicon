import { describe, expect, it } from "vitest";

import type { BundleSource } from "../api/types";
import { buildRequest, formFromRequest, initialForm, MAX_BUNDLE_BYTES, MAX_SOURCE_BYTES, validateBundle, validateForm } from "./options";

const files: BundleSource[] = [
  { path: "rtl/fifo.sv", role: "source", text: "module fifo; endmodule" },
  { path: "include/config.svh", role: "header", text: "`define WIDTH 8" },
];

describe("多文件输入契约", () => {
  it("保留 legacy 默认请求形状", () => {
    const request = buildRequest({ ...initialForm(), requirement: "同步FIFO需求" });
    expect(request.verification_package).toBeUndefined();
    expect(request.parameters).toBeUndefined();
    expect(request.rtl).toEqual({ kind: "registered" });
  });

  it("构造并恢复完整清单、参数和顺序", () => {
    const form = { ...initialForm(), requirement: "同步FIFO需求", rtlKind: "bundle" as const,
      verificationPackage: "enhanced-v1" as const, bundleFiles: files,
      entryFile: "rtl/fifo.sv", includeDirs: [".", "include"] };
    expect(validateForm(form, undefined)).toEqual([]);
    const request = buildRequest(form);
    expect(request.rtl).toEqual({ kind: "bundle", top: "fifo", files, entry_file: "rtl/fifo.sv",
      include_dirs: [".", "include"], parameters: { DATA_WIDTH: 8, DEPTH: 16 } });
    const restored = formFromRequest(request);
    expect(restored.bundleFiles).toEqual(files);
    expect(restored.includeDirs).toEqual(form.includeDirs);
    expect(restored.verificationPackage).toBe("enhanced-v1");
  });

  it.each(["../escape.sv", "C:/escape.sv", "a b.sv", "NUL.sv", "-a.sv", "a$(x).sv"])("拒绝路径 %s", (path) => {
    expect(validateBundle([{ path, role: "source", text: "x" }], path, ["."])).not.toEqual([]);
  });

  it("拒绝目录大小写碰撞、角色错配和非source入口", () => {
    expect(validateBundle([...files, { path: "RTL/child.sv", role: "source", text: "x" }], "rtl/fifo.sv", ["."])).not.toEqual([]);
    expect(validateBundle([{ path: "a.svh", role: "source", text: "x" }], "a.svh", ["."])).not.toEqual([]);
    expect(validateBundle(files, "include/config.svh", ["."])).not.toEqual([]);
  });

  it("按UTF-8字节计数并保留固定限额", () => {
    const oversized: BundleSource = { path: "top.sv", role: "source", text: "汉".repeat(Math.floor(MAX_SOURCE_BYTES / 3) + 1) };
    expect(validateBundle([oversized], "top.sv", ["."])).not.toEqual([]);
    const exact = Array.from({ length: 8 }, (_, index): BundleSource => ({ path: `s${index}.sv`, role: "source", text: "x".repeat(MAX_SOURCE_BYTES) }));
    expect(MAX_BUNDLE_BYTES).toBe(8 * MAX_SOURCE_BYTES);
    expect(validateBundle(exact, "s0.sv", ["."])).toEqual([]);
    expect(validateBundle([...exact, { path: "extra.sv", role: "source", text: "x" }], "s0.sv", ["."])).not.toEqual([]);
  });

  it("结构化规格与整数参数格式无效时阻断提交", () => {
    const base = { ...initialForm(), requirement: "同步FIFO需求", specSource: "structured" as const };
    expect(validateForm({ ...base, specificationText: "{}" }, undefined)).not.toEqual([]);
    expect(validateForm({ ...base, specificationText: "not JSON" }, undefined)).not.toEqual([]);
    expect(validateForm({ ...initialForm(), requirement: "同步FIFO需求", parameters: { DEPTH: NaN } }, undefined)).not.toEqual([]);
  });
});
