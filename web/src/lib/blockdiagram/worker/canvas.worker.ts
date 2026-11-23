/**
 * Canvas Worker 入口：布局 / 校验 / 路由。
 *
 * 只做消息搬运与错误包装；真正的算法在 `../layout`、`../lint`、`../render/routing`，
 * 主线程通过 `client.ts` 的 TaskRunner 调用。Worker 不可用时主线程自动回退到同一套纯函数。
 */
import { dispatchTask } from "./protocol";
import type { TaskRequest } from "./protocol";

interface WorkerScope {
  postMessage(message: unknown): void;
  addEventListener(type: "message", listener: (event: { data: unknown }) => void): void;
}

const scope = self as unknown as WorkerScope;

scope.addEventListener("message", (event) => {
  const request = event.data as TaskRequest | null;
  if (request === null || typeof request !== "object" || typeof request.id !== "number") {
    return;
  }
  scope.postMessage(dispatchTask(request));
});
