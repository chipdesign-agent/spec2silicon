/** 控制台文字令牌按 WCAG 相对亮度核对；页面实际合成色另由浏览器验收。 */
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// vitest 会把 CSS 导入替换为空字符串，所以直接读源文件（cwd 为 web/）。
const css = readFileSync("src/tokens.css", "utf8");

function luminance(color: string) {
  const rgb = [0, 2, 4].map((offset) => parseInt(color.slice(offset, offset + 2), 16) / 255)
    .map((value) => value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4);
  return rgb[0]! * 0.2126 + rgb[1]! * 0.7152 + rgb[2]! * 0.0722;
}
function contrast(a: string, b: string) {
  const values = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (values[0]! + 0.05) / (values[1]! + 0.05);
}
const pairs = [
  ...["bg", "surface", "surface-alt"].flatMap((background) =>
    ["text", "text-muted", "accent"].map((foreground) => [foreground, background])),
  ["on-accent", "accent"], ...["ok", "bad", "warn", "info", "muted"].map((name) => [`${name}-fg`, `${name}-bg`]),
];
for (const theme of ["light", "dark"]) {
  const block = css.match(new RegExp(`:root\\[data-theme="${theme}"\\]\\s*\\{([^}]+)\\}`))?.[1] ?? "";
  const colors = Object.fromEntries([...block.matchAll(/--([\w-]+):\s*#([a-fA-F0-9]{6})/g)].map((match) => [match[1], match[2]]));
  describe(`${theme} console text contrast`, () => {
    it.each(pairs)("%s on %s is at least 4.5:1", (foreground, background) => {
      expect(colors[foreground!]).toBeTruthy();
      expect(colors[background!]).toBeTruthy();
      expect(contrast(colors[foreground!]!, colors[background!]!), `${foreground} on ${background}`).toBeGreaterThanOrEqual(4.5);
    });
  });
}
