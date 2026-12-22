/**
 * DEF 正文解码。浏览器把历史上的 `latin1` / `ISO-8859-1` 标签一律按 windows-1252 实现，
 * 这里显式写 windows-1252：DEF 正文按规范是 ASCII，差异只落在注释里的非 ASCII 字节，
 * 不承载几何；用 utf-8 反而会让一个坏字节变成 U+FFFD 混进层名。
 */
export function decodeDefText(bytes: Uint8Array): string {
  try {
    return new TextDecoder("windows-1252").decode(bytes);
  } catch {
    return new TextDecoder().decode(bytes);
  }
}
