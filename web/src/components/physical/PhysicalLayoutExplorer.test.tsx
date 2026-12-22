/**
 * PhysicalLayoutExplorer：下载 → 校验 → 解析 → 出图这条链路的行为与诚实性。
 *
 * 纯函数部分钉校验口径（响应头 / 字节重算 / 无 SubtleCrypto 降级），
 * 组件部分钉「什么情况下绝不假装画出了版图」：
 * 1. 名单里没有版图正文 → 只说名单里没有，不去猜文件名、不发请求；
 * 2. ODB 没有读取器 → NOT_AVAILABLE，不硬当文本解析；
 * 3. 校验不一致 → REFUSED，且**不解析不出图**；
 * 4. 出图后层面板、行数、版本、可信度措辞都来自真实下载的那批字节；
 * 5. 换实例画法只重新展平内存里的 GDS，不再走网络；
 * 6. 外壳给的宽度不够时纵向堆叠——固定宽度的层面板不能把 WebGL 画布挤成几十像素。
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { webcrypto } from "node:crypto";
import { createRef, useMemo } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../../api/shared";
import type { OrfsArtifactView } from "../../api/orfs";
import type { WorkspaceClient } from "../../api/workspace";
import { I18nProvider, useI18n } from "../../i18n/I18nContext";
import { parseDef } from "../../lib/physical/def";
import { sampleDefBytes, sampleGdsBytes } from "../../test/layoutFixture";
import { gridTracks } from "../../test/gridStyle";
import {
  decodeDefText,
  digestBytes,
  headerChecksumState,
  layoutFormat,
  type LayoutNavigator,
  MIN_SPLIT_WIDTH,
  pickLayoutArtifact,
  PhysicalLayoutExplorer,
  verifyArtifact,
} from "./PhysicalLayoutExplorer";

const HEX64 = "a".repeat(64);

function row(name: string, overrides: Partial<OrfsArtifactView> = {}): OrfsArtifactView {
  return {
    name,
    checksum: `sha256:${HEX64}`,
    filename: name,
    version: 1,
    size_bytes: 1024,
    media_type: "application/octet-stream",
    kind: "backend",
    ...overrides,
  };
}

/** 十六进制摘要：与组件里同一套算法，用来构造「真的对得上」的样本。 */
async function shaHex(bytes: Uint8Array): Promise<string> {
  const digest = await webcrypto.subtle.digest("SHA-256", bytes as unknown as ArrayBuffer);
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

/** 没有 SubtleCrypto 的环境（非安全上下文）：`digestBytes` 必须承认算不出来。 */
function withoutSubtle(): void {
  vi.stubGlobal("crypto", { getRandomValues: (view: Uint8Array) => view });
}

const defBytes = sampleDefBytes();

describe("layoutFormat / pickLayoutArtifact", () => {
  it("按后缀分格式，大小写不影响判定", () => {
    expect(layoutFormat("6_final.def")).toBe("def");
    expect(layoutFormat("WORK/Top.GDS")).toBe("gds");
    expect(layoutFormat("6_final.odb.tar")).toBe("unknown");
    expect(layoutFormat("flow.log")).toBe("unknown");
  });

  it("DEF 优先于 GDS，GDS 优先于 ODB，同类里 final 优先", () => {
    const picked = pickLayoutArtifact([
      row("4_place.odb"),
      row("5_cts.gds"),
      row("6_final.gds"),
      row("3_elab.def"),
    ]);
    // 只有 3_elab.def 是 DEF：哪怕它不是最后一步，信息量也比纯几何的 GDS 大。
    expect(picked?.name).toBe("3_elab.def");

    expect(pickLayoutArtifact([row("5_cts.gds"), row("6_final.gds")])?.name).toBe("6_final.gds");
    expect(pickLayoutArtifact([row("4_place.odb"), row("6_final.gds")])?.name).toBe("6_final.gds");
  });

  it("名单里没有版图正文时返回 null，不猜文件名", () => {
    expect(pickLayoutArtifact([row("6_report.json"), row("fifo.sv")])).toBeNull();
    expect(pickLayoutArtifact([])).toBeNull();
  });
});

describe("校验口径", () => {
  it("响应头比对：前缀与大小写都归一，缺任一侧记为未校验", () => {
    expect(headerChecksumState(`sha256:${HEX64}`, HEX64.toUpperCase())).toBe("match");
    expect(headerChecksumState(`sha256:${HEX64}`, `sha256:${"b".repeat(64)}`)).toBe("mismatch");
    expect(headerChecksumState(null, HEX64)).toBe("unverified");
    expect(headerChecksumState(`sha256:${HEX64}`, "   ")).toBe("unverified");
  });

  it("digestBytes：有 SubtleCrypto 就算得出，没有就返回 null 而不是编一个", async () => {
    expect(await digestBytes(defBytes)).toBe(await shaHex(defBytes));
    withoutSubtle();
    expect(await digestBytes(defBytes)).toBeNull();
  });

  it("verifyArtifact：头部不一致直接拒绝，不看字节", async () => {
    const check = await verifyArtifact(defBytes, `sha256:${HEX64}`, `sha256:${"b".repeat(64)}`);
    expect(check).toEqual({ state: "header", rejected: true });
  });

  it("verifyArtifact：字节重算一致才算已校验，对不上就拒绝", async () => {
    const expected = await shaHex(defBytes);
    expect(await verifyArtifact(defBytes, `sha256:${expected}`, `sha256:${expected}`)).toEqual({ state: "bytes", rejected: false });

    const wrong = new Uint8Array(defBytes.length + 1);
    wrong.set(defBytes);
    expect(await verifyArtifact(wrong, `sha256:${expected}`, `sha256:${expected}`)).toEqual({ state: "bytes", rejected: true });
  });

  it("verifyArtifact：没有 SubtleCrypto 时降级成 header，不冒充 bytes", async () => {
    withoutSubtle();
    const expected = await shaHex(defBytes);
    expect(await verifyArtifact(defBytes, `sha256:${expected}`, `sha256:${expected}`)).toEqual({ state: "header", rejected: false });
    expect(await verifyArtifact(defBytes, null, null)).toEqual({ state: "unverified", rejected: false });
  });

  it("decodeDefText 按 windows-1252 解单字节，不让坏字节混成替换符", () => {
    // DEF 正文规范上是 ASCII；差异只落在注释里的非 ASCII 字节。
    // 0xE9 在 utf-8 里是个开头字节（会出 U+FFFD），在 windows-1252 里就是 é。
    const bytes = Uint8Array.from([0x23, 0x20, 0xe9]);
    expect(decodeDefText(bytes)).toBe("# é");
    expect(decodeDefText(Uint8Array.from([0xff]))).toBe("ÿ");
  });
});

describe("PhysicalLayoutExplorer", () => {
  /** 每次下载都记一笔，用来证明「切实例画法不再走网络」。 */
  let downloads: string[];

  function apiReturning(artifact: {
    bytes: Uint8Array;
    checksum?: string | null;
    version?: string | null;
    filename?: string;
  }): WorkspaceClient {
    return {
      orfsArtifact: vi.fn(async (runId: string, name: string) => {
        downloads.push(`${runId}/${name}`);
        return {
          blob: new Blob([artifact.bytes as unknown as BlobPart]),
          filename: artifact.filename ?? name,
          checksum: artifact.checksum ?? null,
          version: artifact.version === undefined ? "1" : artifact.version,
        };
      }),
    } as unknown as WorkspaceClient;
  }

  function renderExplorer(props: {
    api: WorkspaceClient;
    artifacts: readonly OrfsArtifactView[] | null;
    runId?: string;
  }) {
    return render(
      <I18nProvider initialLang="en">
        <PhysicalLayoutExplorer api={props.api} runId={props.runId ?? "run-1"} artifacts={props.artifacts} />
      </I18nProvider>,
    );
  }

  beforeEach(() => {
    downloads = [];
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("uses the bounded worker preview budget for routed DEF and rejects the same size of GDS", async () => {
    vi.stubGlobal("Worker", class {});
    const checksum = `sha256:${await shaHex(defBytes)}`;
    const api = { orfsArtifact: vi.fn(async (runId: string) => {
      downloads.push(`${runId}/6_final.def`);
      return await new Promise<never>(() => undefined);
    }) } as unknown as WorkspaceClient;
    const large = { size_bytes: 86 * 1024 ** 2 };
    renderExplorer({ api, artifacts: [row("6_final.def", { ...large, checksum }), row("6_final.gds", large)] });
    await waitFor(() => expect(api.orfsArtifact).toHaveBeenCalledWith(
      "run-1", "6_final.def", expect.any(AbortSignal), 128 * 1024 ** 2,
    ));
    fireEvent.change(screen.getByLabelText("Layout body"), { target: { value: "6_final.gds" } });
    expect(await screen.findByText(/6_final\.gds .* exceeds the layout preview limit/)).toBeTruthy();
    expect(downloads).toEqual(["run-1/6_final.def"]);
  });

  it("does not re-query a DEF tile after applying the returned viewport", async () => {
    const large = new Uint8Array(defBytes.length + 1024 * 1024);
    large.set(defBytes);
    const checksum = `sha256:${await shaHex(large)}`;
    const metadata = parseDef(new TextDecoder().decode(defBytes));
    let queries = 0;
    class WorkerStub {
      onmessage: ((event: MessageEvent) => void) | null = null;
      onerror: ((event: ErrorEvent) => void) | null = null;
      onmessageerror: (() => void) | null = null;
      postMessage(message: { id: number; type: string }) {
        if (message.type === "index") {
          queueMicrotask(() => this.onmessage?.({ data: {
            id: message.id, type: "indexed", design: { ...metadata, shapes: [] },
            parsedShapes: metadata.stats.shapes, vertices: metadata.stats.vertices,
            incomplete: false, elapsedMs: 1,
          } } as MessageEvent));
        } else {
          queries += 1;
          queueMicrotask(() => this.onmessage?.({ data: {
            id: message.id, type: "tile", shapes: metadata.shapes,
            tiles: 1, lod: "detail", candidates: metadata.shapes.length, truncated: false,
          } } as MessageEvent));
        }
      }
      terminate() {}
    }
    vi.stubGlobal("Worker", WorkerStub);
    const api = apiReturning({ bytes: large, checksum });
    renderExplorer({ api, artifacts: [row("6_final.def", { checksum, size_bytes: large.byteLength })] });

    expect(await screen.findByText(/detail .* shapes/)).toBeTruthy();
    await waitFor(() => expect(screen.queryByText(/updating/)).toBeNull());
    expect(queries).toBe(1);
  });

  it("名单里没有版图正文时只说没有，不发任何下载请求", async () => {
    const api = { orfsArtifact: vi.fn() } as unknown as WorkspaceClient;
    renderExplorer({ api, artifacts: [row("6_report.json"), row("fifo.sv")] });

    expect(await screen.findByText("This inventory has no layout body (GDS/DEF/ODB), so only the list above exists.")).toBeTruthy();
    expect(api.orfsArtifact).not.toHaveBeenCalled();
    // 目标下拉此时没有可选项，必须禁用而不是让用户选到一个不存在的键。
    expect((screen.getByLabelText("Layout body") as HTMLSelectElement).disabled).toBe(true);
    expect(screen.getByText("No parseable layout body in this inventory")).toBeTruthy();
    // 没有正文就谈不上出图：既没有画布也没有层行。
    expect(screen.queryByText("Metal2 10/0")).toBeNull();
  });

  it("只有 ODB 时报 NOT_AVAILABLE，不把目录型二进制硬当文本解析", async () => {
    const api = { orfsArtifact: vi.fn(async () => { throw new Error("should not download"); }) } as unknown as WorkspaceClient;
    renderExplorer({ api, artifacts: [row("4_place.odb")] });

    expect(await screen.findByText(/NOT_AVAILABLE: 4_place\.odb/)).toBeTruthy();
    expect(api.orfsArtifact).not.toHaveBeenCalled();
    expect(screen.queryByText("Layers")).toBeNull();
  });

  it("没有 runId 时不请求正文", () => {
    const api = { orfsArtifact: vi.fn() } as unknown as WorkspaceClient;
    renderExplorer({ api, artifacts: [row("6_final.def")], runId: "" });
    expect(api.orfsArtifact).not.toHaveBeenCalled();
  });

  it("DEF 正文下载后解析出真实层与网络，并把版本与可信度原样上屏", async () => {
    const expected = await shaHex(defBytes);
    const api = apiReturning({ bytes: defBytes, checksum: `sha256:${expected}` });
    renderExplorer({ api, artifacts: [row("6_final.def", { checksum: `sha256:${expected}`, size_bytes: defBytes.length })] });

    expect(await screen.findByText(/Read 6_final\.def · .* version 1\./)).toBeTruthy();
    expect(screen.getByText(/SHA-256 recomputed over the downloaded bytes/)).toBeTruthy();
    // 层面板与画面同源：DEF 里的 Metal2 必须列出来，行里的计数就是该层的真实几何。
    const metal2 = screen.getByText("Metal2 10/0").closest("li");
    expect(metal2).not.toBeNull();
    expect(within(metal2 as HTMLElement).getByText(/^\d+ shapes · \d+ vertices/)).toBeTruthy();
    // 检视器与口径栏都在，且口径栏说的是「还没构建」而不是 0。
    expect(screen.getByText("Selection")).toBeTruthy();
    expect(screen.getByText(/No scene has been built for this design\./)).toBeTruthy();
    expect(downloads).toEqual(["run-1/6_final.def"]);
  });

  it("locates the requested quadrant in verified DEF coordinates and clears the Copilot target", async () => {
    const checksum = 'sha256:' + await shaHex(defBytes);
    const api = apiReturning({ bytes: defBytes, checksum });
    const navigatorRef = createRef<LayoutNavigator>();
    const onRegion = vi.fn(), onAskExplain = vi.fn(), onAskChange = vi.fn();
    render(<I18nProvider initialLang="en">
      <PhysicalLayoutExplorer api={api} runId="run-1" navigatorRef={navigatorRef} onRegion={onRegion}
        onAskExplain={onAskExplain} onAskChange={onAskChange}
        artifacts={[row("6_final.def", { checksum, size_bytes: defBytes.length })]} />
    </I18nProvider>);
    expect(navigatorRef.current?.locate("NE")).toBe(false);
    await screen.findByRole("button", { name: "Box by coordinates" });
    act(() => { expect(navigatorRef.current?.locate("NE")).toBe(true); });
    expect(onRegion.mock.calls.at(-1)?.[0].region).toEqual({
      bbox_dbu: { minX: 10000, minY: 10000, maxX: 20000, maxY: 20000 },
      def_checksum: checksum, um_per_dbu: 0.001,
    });
    fireEvent.click(screen.getByRole("button", {name:"Analyze selection"}));
    fireEvent.click(screen.getByRole("button", {name:"Ask for changes in region"}));
    expect(onAskExplain).toHaveBeenCalledTimes(1);
    expect(onAskChange).toHaveBeenCalledTimes(1);
    act(() => { navigatorRef.current?.locate("whole"); });
    expect(onRegion).toHaveBeenLastCalledWith(null);
    expect(screen.queryByRole("button", {name:"Analyze selection"})).toBeNull();
  });

  it("坐标框选拒绝反向矩形，并按最终 DEF 的单位和摘要生成选区", async () => {
    const checksum = `sha256:${await shaHex(defBytes)}`;
    const api = apiReturning({ bytes: defBytes, checksum });
    const onRegion = vi.fn();
    render(<I18nProvider initialLang="en">
      <PhysicalLayoutExplorer api={api} runId="run-1" onRegion={onRegion}
        artifacts={[row("6_final.def", { checksum, size_bytes: defBytes.length })]} />
    </I18nProvider>);
    const open = await screen.findByRole('button', { name: 'Box by coordinates' });
    const dialog = document.querySelector('dialog')!;
    dialog.showModal = () => dialog.setAttribute('open', '');
    dialog.close = () => dialog.removeAttribute('open');
    fireEvent.click(open);
    const inputs = within(dialog).getAllByRole('spinbutton');
    ['3', '1', '2', '2.5'].forEach((value, i) => fireEvent.input(inputs[i]!, { target: { value } }));
    fireEvent.click(within(dialog).getByText('Apply box'));
    expect(dialog.open).toBe(true);
    expect(onRegion).toHaveBeenLastCalledWith(null);
    fireEvent.input(inputs[0]!, { target: { value: '0.125' } });
    fireEvent.click(within(dialog).getByText('Apply box'));
    expect(dialog.open).toBe(false);
    expect(onRegion.mock.calls.at(-1)?.[0].region).toMatchObject({
      bbox_dbu: { minX: 125, minY: 1000, maxX: 2000, maxY: 2500 },
      def_checksum: checksum, um_per_dbu: 0.001,
    });
  });

  it("报告里的 checksum 与返回字节对不上时拒绝出图", async () => {
    const api = apiReturning({ bytes: defBytes, checksum: `sha256:${HEX64}` });
    renderExplorer({ api, artifacts: [row("6_final.def", { checksum: `sha256:${HEX64}` })] });

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("REFUSED: the bytes returned for 6_final.def");
    // 拒绝就不是「画了但画错了」：不解析、不列层、不给下载已校验字节的机会。
    expect(screen.queryByText("Metal2 10/0")).toBeNull();
    expect(screen.queryByText("Layers")).toBeNull();
    expect((screen.getByRole("button", { name: "Save raw file" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("报告没有 checksum 时明说这批字节未获校验", async () => {
    const api = apiReturning({ bytes: defBytes, checksum: null });
    renderExplorer({ api, artifacts: [row("6_final.def", { checksum: null })] });

    expect(await screen.findByText(/The report lists no checksum, so these bytes are unverified\./)).toBeTruthy();
    expect(screen.getByText("Metal2 10/0")).toBeTruthy();
  });

  it("默认高细节，按需校验同运行 GDS，并复用联合视图", async () => {
    const def = new TextEncoder().encode(new TextDecoder().decode(sampleDefBytes()).replace("DESIGN sample", "DESIGN TOP"));
    const gds = sampleGdsBytes();
    const defHash = `sha256:${await shaHex(def)}`, gdsHash = `sha256:${await shaHex(gds)}`;
    const api = apiReturning({bytes: def, checksum: defHash});
    const extra = apiReturning({bytes: gds, checksum: gdsHash});
    const first = api.orfsArtifact;
    api.orfsArtifact = (run, key, signal) => (key.endsWith(".gds") ? extra.orfsArtifact : first)(run, key, signal);
    renderExplorer({api, artifacts: [row("6_final.def", {checksum: defHash}), row("6_final.gds", {checksum: gdsHash})]});
    const mode = await screen.findByLabelText("Display mode") as HTMLSelectElement;
    expect(mode.value).toBe("full");
    for (const value of ["performance", "routing"]) fireEvent.change(mode, {target: {value}});
    expect(downloads).toEqual(["run-1/6_final.def"]);
    fireEvent.change(mode, {target: {value: "silicon"}});
    expect(await screen.findByText(/DEF \+ GDS · SHA-256/)).toBeTruthy();
    fireEvent.change(mode, {target: {value: "full"}});
    fireEvent.change(mode, {target: {value: "silicon"}});
    expect(downloads).toEqual(["run-1/6_final.def", "run-1/6_final.gds"]);
  });

  it("GDS 走同一套链路：切「展开几何」只重新展平，不再下载", async () => {
    const bytes = sampleGdsBytes();
    const expected = await shaHex(bytes);
    const api = apiReturning({ bytes, checksum: `sha256:${expected}` });
    renderExplorer({ api, artifacts: [row("6_final.gds", { checksum: `sha256:${expected}` })] });

    expect(await screen.findByText(/Read 6_final\.gds/)).toBeTruthy();
    const instances = (await screen.findByLabelText("Instances")) as HTMLSelectElement;
    // 默认是「单元轮廓」：实例只画外框，展开几何是用户明确要才做。
    expect(instances.value).toBe("outlines");

    // 展开几何后 Metal1（只存在于被实例化的 inv 里）才会出现。
    fireEvent.change(instances, { target: { value: "shapes" } });
    await waitFor(() => expect(screen.getByText("Metal1 8/0")).toBeTruthy());
    expect(downloads).toEqual(["run-1/6_final.gds"]);
    expect(api.orfsArtifact).toHaveBeenCalledTimes(1);
  });

  it("下载失败时把错误码与状态原样报出来，不退回空名单", async () => {
    const api = {
      orfsArtifact: vi.fn(async () => {
        throw new ApiError(404, "ARTIFACT_NOT_FOUND", "The artifact is not in the run inventory.", null);
      }),
    } as unknown as WorkspaceClient;
    renderExplorer({ api, artifacts: [row("6_final.def")] });

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("ARTIFACT_NOT_FOUND (404)");
    expect(screen.queryByText("Metal2 10/0")).toBeNull();
  });

  it("Save raw file 下载的是刚校验过的那批字节", async () => {
    const expected = await shaHex(defBytes);
    const api = apiReturning({ bytes: defBytes, checksum: `sha256:${expected}`, filename: "6_final.def" });
    renderExplorer({ api, artifacts: [row("6_final.def", { checksum: `sha256:${expected}` })] });

    await screen.findByText(/Read 6_final\.def/);
    const save = screen.getByRole("button", { name: "Save raw file" }) as HTMLButtonElement;
    expect(save.disabled).toBe(false);

    const clicks: string[] = [];
    const anchor = document.createElement("a");
    const create = vi.spyOn(URL, "createObjectURL").mockImplementation(() => "blob:explorer-stub");
    const realCreate = document.createElement.bind(document);
    vi.spyOn(document, "createElement").mockImplementation((tag: string) => {
      if (tag === "a") {
        anchor.addEventListener("click", () => clicks.push(anchor.download));
        return anchor;
      }
      return realCreate(tag);
    });

    fireEvent.click(save);
    expect(create).toHaveBeenCalledTimes(1);
    expect(clicks).toEqual(["6_final.def"]);
  });

  /** 带语言切换入口的宿主：Provider 类型与位置不变，所以换 runId 时语言状态保留。 */
  function Explorer({ api, runId, checksum }: { api: WorkspaceClient; runId: string; checksum: string }) {
    const { setLang } = useI18n();
    // 名单引用必须稳定（真实调用方也是从缓存里拿同一份），否则「换语言」根本测不出多余下载。
    const artifacts = useMemo(() => [row("6_final.def", { checksum })], [checksum]);
    return (
      <>
        <button type="button" onClick={() => setLang("zh")}>
          to zh
        </button>
        <PhysicalLayoutExplorer api={api} runId={runId} artifacts={artifacts} />
      </>
    );
  }

  it("换 run 会重新下载，换语言不会", async () => {
    const checksum = await shaHex(defBytes);
    const api = apiReturning({ bytes: defBytes, checksum });
    const view = render(
      <I18nProvider initialLang="en">
        <Explorer api={api} runId="run-1" checksum={checksum} />
      </I18nProvider>,
    );
    await screen.findByText(/Read 6_final\.def/);

    view.rerender(
      <I18nProvider initialLang="en">
        <Explorer api={api} runId="run-2" checksum={checksum} />
      </I18nProvider>,
    );
    await waitFor(() => expect(downloads).toEqual(["run-1/6_final.def", "run-2/6_final.def"]));

    // 只换文案语言：下载计数必须停在上一步，不因为重渲染再走一次网络。
    fireEvent.click(screen.getByRole("button", { name: "to zh" }));
    expect(await screen.findByText(/已读取 6_final\.def/)).toBeTruthy();
    expect(downloads).toEqual(["run-1/6_final.def", "run-2/6_final.def"]);
    expect(api.orfsArtifact).toHaveBeenCalledTimes(2);
  });

  /**
   * 替 jsdom 报出外壳宽度：jsdom 里 `clientWidth` 恒为 0，量不到布局，
   * 所以只在「画布有没有被侧栏挤掉」这一组用例里伪造容器宽度。
   */
  function stubHostWidth(width: number): () => void {
    const owner = [Element.prototype, HTMLElement.prototype].find(
      (proto) => Object.getOwnPropertyDescriptor(proto, "clientWidth") !== undefined,
    );
    expect(owner).toBeDefined();
    const original = Object.getOwnPropertyDescriptor(owner!, "clientWidth")!;
    Object.defineProperty(owner!, "clientWidth", { ...original, configurable: true, get: () => width });
    return () => Object.defineProperty(owner!, "clientWidth", original);
  }

  /** 等到真的出图（网格只在有版图时渲染），返回该网格。 */
  async function mountAtWidth(width: number): Promise<HTMLDivElement> {
    const restore = stubHostWidth(width);
    try {
      const checksum = await shaHex(defBytes);
      renderExplorer({
        api: apiReturning({ bytes: defBytes, checksum }),
        artifacts: [row("6_final.def", { checksum })],
      });
      return (await screen.findByTestId("physical-grid")) as HTMLDivElement;
    } finally {
      restore();
    }
  }

  it("外壳够宽时画布与层面板并排，画布列仍可收缩到零", async () => {
    const grid = await mountAtWidth(MIN_SPLIT_WIDTH + 200);
    expect(gridTracks(grid)).toBe("minmax(0, 1fr) minmax(240px, 320px)");
    expect(screen.getByText("Layers")).toBeTruthy();
  });

  it("外壳窄于阈值时改成单列，层面板不再占掉画布宽度", async () => {
    // 实测过的塌陷场景：外壳只有 ~350px 时两列会算成 22px / 320px，3D 等于没画。
    const grid = await mountAtWidth(MIN_SPLIT_WIDTH - 300);
    expect(gridTracks(grid)).toBe("minmax(0, 1fr)");
    // 堆叠不是隐藏：层面板与画布都还得在，只是各占一行。
    expect(screen.getByText("Layers")).toBeTruthy();
    expect(screen.getByText("Metal2 10/0")).toBeTruthy();
  });
});
