import { useEffect, useRef, useState } from "react";

export function useAction() {
  const locked = useRef(false);
  const mounted = useRef(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  async function perform<T>(work: () => Promise<T>, apply?: (value: T) => void, reject?: (cause: unknown) => void) {
    if (locked.current) return;
    locked.current = true;
    setBusy(true);
    setError(null);
    try {
      const result = await work();
      if (mounted.current) apply?.(result);
    } catch (cause) {
      if (mounted.current) { setError(cause); reject?.(cause); }
    } finally {
      locked.current = false;
      if (mounted.current) setBusy(false);
    }
  }
  return { busy, error, perform };
}
