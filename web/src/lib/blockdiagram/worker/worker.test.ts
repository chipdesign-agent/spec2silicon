import { describe, expect, it } from "vitest";
import { emptyDoc } from "../doc";
import { addBlockOps, applyOps } from "../ops";
import { layoutMoves } from "../layout";
import {
  computeTask,
  createLocalTaskRunner,
  createWorkerTaskRunner,
  dispatchTask,
  type TaskRequest,
  type TaskResponse,
  type WorkerPort,
} from "./index";
import type { CanvasDoc } from "../types";

function demoDoc(): CanvasDoc {
  const empty = emptyDoc("worker");
  const first = addBlockOps(empty, null, "logic", { x: 0, y: 0 }, { name: "a" });
  const withFirst = applyOps(empty, first.ops);
  const second = addBlockOps(withFirst, null, "register", { x: 400, y: 0 }, { name: "b" });
  return applyOps(withFirst, second.ops);
}

class FakeWorker implements WorkerPort {
  onmessage: ((event: { data: unknown }) => void) | null = null;
  onerror: ((event: unknown) => void) | null = null;
  readonly sent: TaskRequest[] = [];
  terminated = false;

  postMessage(message: unknown): void {
    this.sent.push(message as TaskRequest);
  }

  reply(response: TaskResponse): void {
    this.onmessage?.({ data: response });
  }

  terminate(): void {
    this.terminated = true;
  }
}

describe("computeTask", () => {
  it("布局 / 校验 / 路由三种任务都返回可克隆结果", () => {
    const doc = demoDoc();
    const plan = computeTask("layout", { doc, scopeId: null });
    expect(Object.keys(plan.positions).sort()).toEqual(["m1", "m2"]);
    expect(layoutMoves(plan)).toHaveLength(2);
    const issues = computeTask("lint", { doc, scopeId: null });
    expect(Array.isArray(issues)).toBe(true);
    const routes = computeTask("route", {
      endpoints: { n1: { from: { x: 0, y: 0 }, to: { x: 100, y: 40 } } },
    });
    expect(routes["n1"]).toBeDefined();
  });

  it("dispatchTask 包装异常，响应形状稳定", () => {
    const response = dispatchTask({
      id: 7,
      kind: "layout",
      payload: { doc: null as unknown as CanvasDoc, scopeId: null },
    });
    expect(response.ok).toBe(false);
    if (!response.ok) {
      expect(typeof response.error).toBe("string");
      expect(response.error.length).toBeGreaterThan(0);
    }
    expect(response.id).toBe(7);
  });
});

describe("createLocalTaskRunner", () => {
  it("没有 Worker 也能得到与纯函数一致的结果", async () => {
    const runner = createLocalTaskRunner();
    const doc = demoDoc();
    const plan = await runner.run("layout", { doc, scopeId: null });
    expect(plan.positions["m1"]).toEqual(computeTask("layout", { doc, scopeId: null }).positions["m1"]);
    const issues = await runner.run("lint", { doc, scopeId: null });
    expect(Array.isArray(issues)).toBe(true);
    runner.dispose();
  });
});

describe("createWorkerTaskRunner", () => {
  it("优先走 Worker，响应回灌后 resolve", async () => {
    const worker = new FakeWorker();
    const runner = createWorkerTaskRunner(() => worker, { timeoutMs: 1000 });
    const pending = runner.run("route", {
      endpoints: { n1: { from: { x: 0, y: 0 }, to: { x: 60, y: 30 } } },
    });
    const request = worker.sent[0];
    expect(request?.kind).toBe("route");
    if (request === undefined) {
      throw new Error("request missing");
    }
    worker.reply({ id: request.id, ok: true, result: { n1: [{ x: 0, y: 0 }, { x: 30, y: 0 }, { x: 30, y: 30 }, { x: 60, y: 30 }] } });
    await expect(pending).resolves.toEqual({
      n1: [{ x: 0, y: 0 }, { x: 30, y: 0 }, { x: 30, y: 30 }, { x: 60, y: 30 }],
    });
    runner.dispose();
  });

  it("Worker 构造失败时回退本地", async () => {
    const runner = createWorkerTaskRunner(() => {
      throw new Error("no worker");
    });
    const result = await runner.run("route", {
      endpoints: { n1: { from: { x: 0, y: 0 }, to: { x: 80, y: 40 } } },
    });
    expect(result["n1"]).toHaveLength(4);
    runner.dispose();
  });

  it("Worker 超时时回退本地并停用 Worker", async () => {
    const worker = new FakeWorker();
    const runner = createWorkerTaskRunner(() => worker, { timeoutMs: 5 });
    const doc = demoDoc();
    const plan = await runner.run("layout", { doc, scopeId: null });
    expect(Object.keys(plan.positions).sort()).toEqual(["m1", "m2"]);
    expect(worker.terminated).toBe(true);
    runner.dispose();
  });

  it("Worker 返回错误结果时回退本地", async () => {
    const worker = new FakeWorker();
    const runner = createWorkerTaskRunner(() => worker, { timeoutMs: 1000 });
    const pending = runner.run("route", {
      endpoints: { n1: { from: { x: 0, y: 0 }, to: { x: 50, y: 10 } } },
    });
    const request = worker.sent[0];
    if (request === undefined) {
      throw new Error("request missing");
    }
    worker.reply({ id: request.id, ok: false, error: "boom" });
    await expect(pending).resolves.toEqual({ n1: [{ x: 0, y: 0 }, { x: 25, y: 0 }, { x: 25, y: 10 }, { x: 50, y: 10 }] });
    runner.dispose();
  });
});
