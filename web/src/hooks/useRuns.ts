/** /v2/runs：运行列表；limit 变化就重新拉取。 */
import type { ApiClient } from "../api/client";
import type { RunList } from "../api/types";
import { useAbortableLoad, type AsyncState } from "./useAbortableLoad";

export function useRuns(client: ApiClient, limit: number): AsyncState<RunList> {
  return useAbortableLoad((signal) => client.listRuns(limit, signal), [client, limit]);
}
