/** 幂等键：同一份请求签名在重试期间复用同一个 key，成功后必须清空。 */
import { useRef } from "react";

export function useOperationKey() {
  const pending = useRef<{ signature: string; key: string } | null>(null);
  return {
    get(signature: string) {
      if (pending.current?.signature !== signature) pending.current = { signature, key: crypto.randomUUID() };
      return pending.current.key;
    },
    clear() { pending.current = null; },
  };
}
