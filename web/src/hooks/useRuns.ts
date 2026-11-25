/** /v2/runs：运行列表；limit 变化就重新拉取。 */
import type { ApiClient } from "../api/client";
import type { RunList, RunListQuery } from "../api/types";
import { useAbortableLoad, type AsyncState } from "./useAbortableLoad";

export function useRuns(client: ApiClient, limit: number, query?: RunListQuery): AsyncState<RunList> {
  return useAbortableLoad((signal) => client.listRuns(limit, signal, query),
    [client, limit, query?.offset, query?.q, query?.status, query?.sort]);
}
