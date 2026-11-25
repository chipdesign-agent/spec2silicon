/**
 * SystemVerilog 的 Monarch 语法定义 + 两套主题（跟随系统深浅色）。
 *
 * Monaco 没有内建 systemverilog，这里只做「够用的高亮」：注释、字符串、数字、
 * 关键字、类型、系统函数。不做语法分析，也不推断任何语义——它只是着色器。
 */
import type * as Monaco from "monaco-editor";

export const SV_LANGUAGE_ID = "systemverilog";
export const SV_THEME_DARK = "chipdesign-dark";
export const SV_THEME_LIGHT = "chipdesign-light";

const KEYWORDS = [
  "module", "endmodule", "input", "output", "inout", "wire", "reg", "logic", "bit",
  "integer", "genvar", "parameter", "localparam", "assign", "always", "always_ff",
  "always_comb", "always_latch", "initial", "begin", "end", "if", "else", "case",
  "casez", "casex", "endcase", "default", "for", "while", "repeat", "forever",
  "posedge", "negedge", "function", "endfunction", "task", "endtask", "return",
  "typedef", "struct", "packed", "signed", "unsigned", "generate", "endgenerate",
  "interface", "endinterface", "package", "endpackage", "import", "assert",
  "property", "endproperty", "sequence", "endsequence", "cover", "assume",
];

const TYPES = [
  "int", "longint", "shortint", "byte", "real", "time", "string", "void", "enum",
  "class", "extends", "virtual", "const", "static", "automatic",
];

const language: Monaco.languages.IMonarchLanguage = {
  defaultToken: "",
  keywords: KEYWORDS,
  types: TYPES,
  tokenizer: {
    root: [
      [/[ \t\r\n]+/, ""],
      [/\/\/.*$/, "comment"],
      [/\/\*/, "comment", "@blockComment"],
      [/"(?:\\.|[^"\\])*"/, "string"],
      [/`\w+/, "preprocessor"],
      [/\$[A-Za-z_]\w*/, "type.identifier"],
      [/\d+'(?:[sS]?[bBoOdDhH])\s*[0-9a-fA-FxXzZ_?]+/, "number"],
      [/\d[\d_]*/, "number"],
      [/[A-Za-z_]\w*/, {
        cases: {
          "@keywords": "keyword",
          "@types": "type",
          "@default": "identifier",
        },
      }],
      [/[{}()[\]]/, "@brackets"],
      [/[<>](?!@symbols)/, "@brackets"],
      [/@symbols/, "operator"],
      [/[;,.]/, "delimiter"],
    ],
    blockComment: [
      [/[^/*]+/, "comment"],
      [/\*\//, "comment", "@pop"],
      [/[/*]/, "comment"],
    ],
  },
};

const symbolsRe = /[=><!~?:&|+\-*/^%]+/;
(language as { symbols?: RegExp }).symbols = symbolsRe;

/** Monaco 接收具体色值，统一从当前 CSS 令牌读取；缺令牌时继承内建主题。 */
function color(variable: string): string | undefined {
  const value = getComputedStyle(document.documentElement).getPropertyValue(variable).trim();
  return /^#[0-9a-f]{6}$/i.test(value) ? value : undefined;
}

function rules(): Monaco.editor.ITokenThemeRule[] {
  const entries: [string, string][] = [
    ["comment", "--text-muted"], ["keyword", "--bad-fg"], ["type", "--kind-io-fg"],
    ["type.identifier", "--kind-register-fg"], ["identifier", "--text"],
    ["number", "--kind-mux-fg"], ["string", "--kind-fifo-fg"],
    ["preprocessor", "--ok-fg"], ["operator", "--bad-fg"],
  ];
  return entries.flatMap(([token, variable]) => {
    const foreground = color(variable);
    return foreground ? [{ token, foreground: foreground.slice(1), fontStyle: token === "comment" ? "italic" : "" }] : [];
  });
}

function colors(): Record<string, string> {
  const entries: [string, string][] = [
    ["editor.background", "--surface"], ["editor.foreground", "--text"],
    ["editorLineNumber.foreground", "--text-muted"], ["editorLineNumber.activeForeground", "--text"],
    ["editor.selectionBackground", "--info-bg"], ["editor.lineHighlightBackground", "--surface-alt"],
  ];
  return Object.fromEntries(entries.flatMap(([name, variable]) => {
    const value = color(variable);
    return value ? [[name, value]] : [];
  }));
}

/** 幂等注册：语言与主题各注册一次，重复调用直接返回。 */
export function registerSystemVerilog(monaco: typeof Monaco): void {
  const known = monaco.languages.getLanguages().some((item) => item.id === SV_LANGUAGE_ID);
  if (!known) {
    monaco.languages.register({ id: SV_LANGUAGE_ID, extensions: [".sv", ".svh", ".v"] });
    monaco.languages.setMonarchTokensProvider(SV_LANGUAGE_ID, language);

    monaco.languages.setLanguageConfiguration(SV_LANGUAGE_ID, {
      comments: { lineComment: "//", blockComment: ["/*", "*/"] },
      brackets: [
        ["{", "}"],
        ["[", "]"],
        ["(", ")"],
      ],
      autoClosingPairs: [
        { open: "{", close: "}" },
        { open: "[", close: "]" },
        { open: "(", close: ")" },
        { open: '"', close: '"' },
      ],
    });
  }

  monaco.editor.defineTheme(SV_THEME_DARK, {
    base: "vs-dark",
    inherit: true,
    rules: rules(),
    colors: colors(),
  });

  monaco.editor.defineTheme(SV_THEME_LIGHT, {
    base: "vs",
    inherit: true,
    rules: rules(),
    colors: colors(),
  });
}
