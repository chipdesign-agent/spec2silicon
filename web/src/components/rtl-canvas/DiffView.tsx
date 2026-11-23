/** 统一 Diff 逐行着色；内容原样来自服务端提案，不做重写。 */
import { diffLines } from "../../lib/canvas";

export function DiffView({ diff }: { diff: string }) {
  return (
    <pre className="canvas-diff">
      {diffLines(diff).map((line, index) => (
        <span key={index} className={`canvas-diff-line diff-${line.kind}`}>
          {line.text || " "}
          {"\n"}
        </span>
      ))}
    </pre>
  );
}
