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

function rules(isDark: boolean): Monaco.editor.ITokenThemeRule[] {
  return [
    { token: "comment", foreground: isDark ? "8b949e" : "6e7781", fontStyle: "italic" },
    { token: "keyword", foreground: isDark ? "ff7b72" : "cf222e" },
    { token: "type", foreground: isDark ? "79c0ff" : "0550ae" },
    { token: "type.identifier", foreground: isDark ? "d2a8ff" : "8250df" },
    { token: "identifier", foreground: isDark ? "e6e9ee" : "1c2128" },
    { token: "number", foreground: isDark ? "ffa657" : "953800" },
    { token: "string", foreground: isDark ? "a5d6ff" : "0a3069" },
    { token: "preprocessor", foreground: isDark ? "7ee787" : "116329" },
    { token: "operator", foreground: isDark ? "ff7b72" : "cf222e" },
  ];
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
    rules: rules(true),
    colors: {
      "editor.background": "#171c22",
      "editor.foreground": "#e6e9ee",
      "editorLineNumber.foreground": "#5b6673",
      "editorLineNumber.activeForeground": "#c9d1d9",
      "editor.selectionBackground": "#264f78",
      "editor.lineHighlightBackground": "#1e242c",
    },
  });

  monaco.editor.defineTheme(SV_THEME_LIGHT, {
    base: "vs",
    inherit: true,
    rules: rules(false),
    colors: {
      "editor.background": "#ffffff",
      "editor.foreground": "#1c2128",
      "editorLineNumber.foreground": "#9aa4b1",
      "editorLineNumber.activeForeground": "#1c2128",
      "editor.selectionBackground": "#cfe2ff",
      "editor.lineHighlightBackground": "#f0f2f5",
    },
  });
}
