/**
 * 复制按钮：run_id、checksum 这类长标识需要一键复制。
 *
 * navigator.clipboard 只在安全上下文可用；不可用时只报"复制失败"，
 * 不静默假装成功，也不回退到会污染页面的隐藏 textarea。
 */
import { useCallback, useEffect, useRef, useState } from "react";

interface CopyButtonProps {
  value: string;
  label?: string;
  copiedLabel?: string;
  className?: string;
  title?: string;
}

type CopyState = "idle" | "copied" | "failed";

const RESET_MS = 1500;

export function CopyButton({
  value,
  label = "Copy",
  copiedLabel = "Copied",
  className = "link-button",
  title,
}: CopyButtonProps) {
  const [state, setState] = useState<CopyState>("idle");
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(
    () => () => {
      if (timer.current) {
        clearTimeout(timer.current);
      }
    },
    [],
  );

  const onClick = useCallback(() => {
    const clipboard = typeof navigator === "undefined" ? undefined : navigator.clipboard;
    const reset = (next: CopyState) => {
      setState(next);
      if (timer.current) {
        clearTimeout(timer.current);
      }
      timer.current = setTimeout(() => setState("idle"), RESET_MS);
    };

    if (!clipboard?.writeText) {
      reset("failed");
      return;
    }
    clipboard.writeText(value).then(
      () => reset("copied"),
      () => reset("failed"),
    );
  }, [value]);

  const text = state === "copied" ? copiedLabel : state === "failed" ? "Copy failed" : label;

  return (
    <button
      type="button"
      className={className}
      onClick={onClick}
      title={title ?? value}
      aria-live="polite"
    >
      {text}
    </button>
  );
}
