/** /v2/health：无需 token 即可读，用来判断是否需要输入 Bearer。 */
import { ApiError, type ApiClient } from "../api/client";
import type { CapabilitiesView, HealthView } from "../api/types";
import { useAbortableLoad, type AsyncState } from "./useAbortableLoad";

export function useHealth(client: ApiClient): AsyncState<HealthView> {
  return useAbortableLoad((signal) => client.health(signal), [client]);
}

/** 静态登记协商；不能把features解释为工具安装或运行结论。 */
export function useCapabilities(client: ApiClient): AsyncState<CapabilitiesView> {
  return useAbortableLoad((signal) => client.capabilities ? client.capabilities(signal) : Promise.reject(
    new ApiError(404, "API_UPGRADE_REQUIRED", "Capability declarations are unavailable. Upgrade the backend to use enhanced features.", null)), [client]);
}
