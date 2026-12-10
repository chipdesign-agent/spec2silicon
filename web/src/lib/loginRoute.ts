const DEFAULT_RETURN_TO = "/projects";
const MAX_RETURN_TO_LENGTH = 512;
const UNSAFE_PATH = /[\u0000-\u001f\u007f\\]/;

/** 登录回跳只接受站内路径；外部 URL、协议相对路径和登录页自身都回落到工作区。 */
export function safeReturnTo(value: string | null | undefined): string {
  if (typeof value !== "string") {
    return DEFAULT_RETURN_TO;
  }
  const candidate = value.trim();
  if (
    !candidate
    || candidate.length > MAX_RETURN_TO_LENGTH
    || !candidate.startsWith("/")
    || candidate.startsWith("//")
    || UNSAFE_PATH.test(candidate)
  ) {
    return DEFAULT_RETURN_TO;
  }
  try {
    const parsed = new URL(candidate, "http://chipdesign.local");
    if (parsed.origin !== "http://chipdesign.local" || parsed.pathname === "/login") {
      return DEFAULT_RETURN_TO;
    }
    return `${parsed.pathname}${parsed.search}${parsed.hash}`.slice(0, MAX_RETURN_TO_LENGTH);
  } catch {
    return DEFAULT_RETURN_TO;
  }
}

/** 所有登录入口共用同一格式，避免调用方自行拼接出开放重定向。 */
export function loginPageHref(returnTo?: string): string {
  return `/login?return_to=${encodeURIComponent(safeReturnTo(returnTo))}`;
}
