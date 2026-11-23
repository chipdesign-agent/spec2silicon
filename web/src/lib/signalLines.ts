/**
 * 波形信号名 → RTL 源码位置：**纯文本匹配**，不是 elaboration 结果。
 *
 * 服务端没有提供「VCD scope/identifier ↔ RTL 源码位置」的映射，所以这里只做
 * 确定性搜索。两个入口的区别只在范围：
 *
 * * `findSignalLines` 找声明候选行（最多 5 条），给联动条上的 chip 用；
 * * `findSignalOccurrences` 找标识符在代码里的每一处出现（注释与字符串除外），
 *   给编辑器做整词高亮用。
 *
 * 两者都是文本匹配：不证明连通性，也不指向失败位置。UI 必须如实标注。
 */
export interface SignalLineMatch {
  /** 1-based 文件行号。 */
  line: number;
  text: string;
  /** 命中的声明关键字，例如 `logic` / `input`。 */
  keyword: string;
}

/**
 * 波形 ↔ RTL 的联动句柄：状态由页面持有（写进 URL），波形只负责回调。
 *
 * 抽成类型而不是让波形组件自己存 state，是为了让"选中的信号"可分享、
 * 可后退，也避免两个页签各自维护一份互相不知道的选择。
 */
export interface SignalLinking {
  /** 当前选中的完整层次名；null 表示未选中。 */
  selected: string | null;
  /** 选中或清除（传 null）。 */
  onSelect: (name: string | null) => void;
  /** 跳到 RTL 页签并按名字做文本匹配；不传则不提供该动作。 */
  onFindInRtl?: (name: string) => void;
}

/** VCD 名字形如 `fifo.mem[3]`：取最后一段并去掉位选，得到 `mem`。 */
export function signalLeaf(name: string): string {
  const dot = name.lastIndexOf(".");
  const tail = dot === -1 ? name : name.slice(dot + 1);
  return tail.replace(/\[[^\]]*\]$/, "");
}

/** `fifo.mem[3]` → `fifo`；顶层信号返回 null。 */
export function signalScope(name: string): string | null {
  const dot = name.lastIndexOf(".");
  return dot === -1 ? null : name.slice(0, dot);
}

/** 声明关键字：只有出现在标识符之前才算"声明"，避免把 `assign` 与端口连接算进来。 */
const KEYWORD_RE = /\b(input|output|inout|logic|reg|wire|bit|integer|genvar)\b/g;

/** 单次搜索最多返回的候选行数；只用于展示，不保证是唯一正解。 */
export const MAX_SIGNAL_LINES = 5;

const IDENT_RE = /^[A-Za-z_][A-Za-z0-9_$]*$/;

function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/**
 * 在源码行里找声明该信号的行。
 *
 * 命中条件（全部满足）：
 * 1. 行不是 `//` 注释；
 * 2. 行里出现声明关键字，且关键字位置在标识符之前；
 * 3. 标识符整词匹配，且前面不是 `.`（排除 `.din(din)` 这类端口连接）；
 * 4. 标识符后面紧跟 `,` `;` `=` `[` `)` 之一（排除 `din_extra` 之类的近似名）。
 */
export function findSignalLines(
  lines: readonly string[],
  signal: string,
  limit: number = MAX_SIGNAL_LINES,
): SignalLineMatch[] {
  const leaf = signalLeaf(signal);
  if (!IDENT_RE.test(leaf)) {
    return [];
  }
  const identRe = new RegExp(`\\b${escapeRegExp(leaf)}\\b`, "g");
  const matches: SignalLineMatch[] = [];

  for (let index = 0; index < lines.length; index += 1) {
    if (matches.length >= limit) {
      break;
    }
    const text = lines[index] ?? "";
    if (text.trimStart().startsWith("//")) {
      continue;
    }

    KEYWORD_RE.lastIndex = 0;
    const keyword = KEYWORD_RE.exec(text);
    if (keyword === null) {
      continue;
    }
    const keywordIndex = keyword.index;

    identRe.lastIndex = 0;
    let hit: RegExpExecArray | null = identRe.exec(text);
    let accepted: string | null = null;
    while (hit !== null) {
      const start = hit.index;
      const before = start === 0 ? "" : (text[start - 1] ?? "");
      const after = text.slice(start + hit[0].length).trimStart()[0] ?? "";
      if (start > keywordIndex && before !== "." && ",;=[)".includes(after)) {
        accepted = keyword[1] ?? "";
        break;
      }
      hit = identRe.exec(text);
    }

    if (accepted !== null) {
      matches.push({ line: index + 1, text, keyword: accepted });
    }
  }

  return matches;
}

/** 一处标识符出现：行列都是 1-based，`end` 不含在内（可直接喂给 Monaco Range）。 */
export interface SignalOccurrence {
  line: number;
  start: number;
  end: number;
  /** 该行是否命中声明判据（与 `findSignalLines` 同一套规则）。 */
  declaration: boolean;
}

export interface SignalOccurrenceScan {
  /** 受截断上限约束的出现列表，按文件顺序。 */
  occurrences: SignalOccurrence[];
  /** 出现过该标识符的行号，升序去重，同样受上限约束。 */
  lines: number[];
  /** 声明行号，升序去重。 */
  declarationLines: number[];
  /** 全文出现总数（不受上限影响），用于如实展示“显示前 N 处”。 */
  total: number;
  /** 出现数或行数超过上限时为 true。 */
  truncated: boolean;
}

/** 高亮的行数上限：再长的文件也不该把装饰集合撑爆。 */
export const MAX_OCCURRENCE_LINES = 200;

/** 高亮的出现次数上限（含同一行多处）。 */
export const MAX_OCCURRENCES = 400;

export const EMPTY_OCCURRENCE_SCAN: SignalOccurrenceScan = {
  occurrences: [],
  lines: [],
  declarationLines: [],
  total: 0,
  truncated: false,
};

/**
 * 把注释与字符串替换成空格，长度保持不变，这样正则下标能直接映射回原行。
 * Verilog 的块注释可以跨行，字符串按不跨行处理（与工具链行为一致）。
 */
function maskNonCode(lines: readonly string[]): string[] {
  let inBlockComment = false;
  return lines.map((text) => {
    const chars = text.split("");
    let index = 0;
    let inString = false;
    while (index < text.length) {
      const char = text[index] ?? "";
      const next = text[index + 1] ?? "";
      if (inBlockComment) {
        chars[index] = " ";
        if (char === "*" && next === "/") {
          if (index + 1 < text.length) {
            chars[index + 1] = " ";
          }
          inBlockComment = false;
          index += 2;
          continue;
        }
        index += 1;
        continue;
      }
      if (inString) {
        chars[index] = " ";
        if (char === "\\") {
          if (index + 1 < text.length) {
            chars[index + 1] = " ";
          }
          index += 2;
          continue;
        }
        if (char === '"') {
          inString = false;
        }
        index += 1;
        continue;
      }
      if (char === "/" && next === "/") {
        for (let tail = index; tail < text.length; tail += 1) {
          chars[tail] = " ";
        }
        break;
      }
      if (char === "/" && next === "*") {
        chars[index] = " ";
        if (index + 1 < text.length) {
          chars[index + 1] = " ";
        }
        inBlockComment = true;
        index += 2;
        continue;
      }
      if (char === '"') {
        chars[index] = " ";
        inString = true;
        index += 1;
        continue;
      }
      index += 1;
    }
    return chars.join("");
  });
}

/**
 * 找出标识符在代码里的全部出现处（整词、跳过注释与字符串）。
 *
 * 与 `findSignalLines` 共用 `signalLeaf`：VCD 的 `fifo.wr_en[0]` 只按 `wr_en` 搜索，
 * 因为 RTL 源码里写的是叶子名。注释里的提到不算出现，否则计数会把“注释掉的旧代码”
 * 也算进去。
 */
export function findSignalOccurrences(
  lines: readonly string[],
  signal: string,
  options: { maxLines?: number; maxOccurrences?: number } = {},
): SignalOccurrenceScan {
  const leaf = signalLeaf(signal);
  if (!IDENT_RE.test(leaf)) {
    return EMPTY_OCCURRENCE_SCAN;
  }
  const maxLines = options.maxLines ?? MAX_OCCURRENCE_LINES;
  const maxOccurrences = options.maxOccurrences ?? MAX_OCCURRENCES;
  const declarations = new Set(
    findSignalLines(lines, signal, lines.length).map((match) => match.line),
  );
  const masked = maskNonCode(lines);
  const identRe = new RegExp(`\\b${escapeRegExp(leaf)}\\b`, "g");
  const occurrences: SignalOccurrence[] = [];
  const lineSet = new Set<number>();
  let total = 0;
  let truncated = false;

  for (let index = 0; index < masked.length; index += 1) {
    const code = masked[index] ?? "";
    if (code === "") {
      continue;
    }
    identRe.lastIndex = 0;
    let hit: RegExpExecArray | null = identRe.exec(code);
    while (hit !== null) {
      total += 1;
      const line = index + 1;
      const isNewLine = !lineSet.has(line);
      if (occurrences.length < maxOccurrences && (!isNewLine || lineSet.size < maxLines)) {
        occurrences.push({
          line,
          start: hit.index + 1,
          end: hit.index + 1 + leaf.length,
          declaration: declarations.has(line),
        });
        lineSet.add(line);
      } else {
        truncated = true;
      }
      hit = identRe.exec(code);
    }
  }

  return {
    occurrences,
    lines: [...lineSet].sort((a, b) => a - b),
    declarationLines: [...declarations].sort((a, b) => a - b),
    total,
    truncated,
  };
}
