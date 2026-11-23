/** 浏览器下载：产物与导出都先拿到 Blob，再触发下载，避免把 token 拼进 URL。 */

export function triggerDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.rel = "noopener";
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  // 立即 revoke 会让部分浏览器拿不到数据，放到下一轮事件循环。
  setTimeout(() => URL.revokeObjectURL(url), 0);
}
