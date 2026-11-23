/** /v2/designs：注册设计及其端口、参数、时钟与形式任务。 */
import type { ApiClient } from "../api/client";
import type { DesignList } from "../api/types";
import { useAbortableLoad, type AsyncState } from "./useAbortableLoad";

export function useDesigns(client: ApiClient): AsyncState<DesignList> {
  return useAbortableLoad((signal) => client.designs(signal), [client]);
}
