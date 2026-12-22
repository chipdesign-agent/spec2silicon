/**
 * tablist 的方向键寻址（纯逻辑，便于单测）。
 *
 * 约定：左右方向键循环切换；Home/End 跳到首尾；其余按键返回 null 交给浏览器。
 */
export type TabKey = "ArrowLeft" | "ArrowRight" | "Home" | "End";

export function tablistTarget(key: string, index: number, count: number): number | null {
  if (count <= 0) {
    return null;
  }
  if (key === "ArrowLeft") {
    return (index - 1 + count) % count;
  }
  if (key === "ArrowRight") {
    return (index + 1) % count;
  }
  if (key === "Home") {
    return 0;
  }
  if (key === "End") {
    return count - 1;
  }
  return null;
}
