/** v2 Bearer token 只存 sessionStorage：不进构建产物，也不跨标签页长期驻留。 */

const TOKEN_KEY = "chipdesign.v2.token";

export function readToken(): string {
  try {
    return sessionStorage.getItem(TOKEN_KEY) ?? "";
  } catch {
    return "";
  }
}

export function writeToken(token: string): void {
  try {
    sessionStorage.setItem(TOKEN_KEY, token);
  } catch {
    // 隐私模式下 sessionStorage 可能不可用：内存态仍然生效，只是关页面就丢。
  }
}

export function clearToken(): void {
  try {
    sessionStorage.removeItem(TOKEN_KEY);
  } catch {
    // 同上，不影响本次会话。
  }
}
