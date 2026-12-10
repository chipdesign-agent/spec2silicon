/**
 * 本地未保存改动的丢弃确认。
 *
 * 为什么不用 `useBlocker`：实测 react-router-dom 7.18.6 里它直接抛
 * `useBlocker must be used within a data router.`（见 `useUnsavedGuard.test.tsx` 的
 * `refuses to run without a data router` 用例），而本应用是声明式 `<BrowserRouter>` +
 * 嵌套 `<Routes>`。换成 `createBrowserRouter` 会让所有自带 `<MemoryRouter>` 的页面测试
 * 失去上下文，属另一个量级的改造。这里改为在**锚点点击的捕获阶段**拦下来：
 * 应用内的出口链接都是真实 `<a href>`（`DesignShell`、面包屑、侧栏），拦截一处即覆盖，
 * 用户确认后再用 `useNavigate` 走真正的路由跳转。
 *
 * 覆盖不到的：浏览器前进/后退（POP）无法被声明式路由阻止，只能靠 `beforeunload`
 * 覆盖关页与刷新。这条限制必须留在 PROGRESS.md 的边界里，不能当作已解决。
 *
 * 只拦 pathname 变化：`?revision_id=`、`?task=`、`?plan=` 是同一页面内的上下文切换，
 * 拦它们会让用户在同一页面上反复看到同一个弹窗。页面内会抹掉本地编辑的动作（换文件、
 * 切 Revision）走 `request()`，与导航共用一套确认，避免两套状态互相盖住。
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";

export interface PendingDiscard {
  message: string;
  run: () => void;
}

export interface UnsavedGuard {
  /** 需要用户确认才能继续的丢弃动作；为空表示当前无挂起。 */
  pending: PendingDiscard | null;
  /** dirty 时挂起并弹确认，干净时直接执行。 */
  request: (message: string, run: () => void) => void;
  confirm: () => void;
  cancel: () => void;
}

/** 只拦「会让浏览器自己跳转或换页」的普通左键点链接，其余一律放行。 */
function isPlainLeftClick(event: MouseEvent): boolean {
  return !event.defaultPrevented && event.button === 0
    && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey;
}

function isBlockedAnchor(anchor: HTMLAnchorElement): boolean {
  return anchor.target !== "" && anchor.target !== "_self"
    || anchor.hasAttribute("download") || anchor.dataset.guardBypass === "true";
}

export function useUnsavedGuard(dirty: boolean, leaveMessage: (target: string) => string): UnsavedGuard {
  const navigate = useNavigate();
  const location = useLocation();
  const [manual, setManual] = useState<PendingDiscard | null>(null);
  // 文案函数存 ref：调用方传内联箭头时不该让监听器每渲染一次就重挂一遍。
  const messageRef = useRef(leaveMessage);
  messageRef.current = leaveMessage;

  useEffect(() => {
    if (!dirty) return;
    const onClick = (event: MouseEvent) => {
      if (!isPlainLeftClick(event)) return;
      const anchor = (event.target instanceof Element ? event.target : null)?.closest("a");
      if (!(anchor instanceof HTMLAnchorElement) || isBlockedAnchor(anchor)) return;
      const href = anchor.getAttribute("href");
      if (!href) return;
      let target: URL;
      try {
        target = new URL(href, window.location.origin);
      } catch {
        return;
      }
      // 跨源链接不归路由管；同页只改 query / hash 也不该弹确认。
      if (target.origin !== window.location.origin) return;
      if (target.pathname === location.pathname) return;
      // 捕获阶段先于 React 在根容器上的监听；preventDefault 也会让 Link 自己退出。
      event.preventDefault();
      event.stopPropagation();
      const to = `${target.pathname}${target.search}${target.hash}`;
      setManual({ message: messageRef.current(`${target.pathname}${target.search}`), run: () => navigate(to) });
    };
    document.addEventListener("click", onClick, true);
    return () => document.removeEventListener("click", onClick, true);
  }, [dirty, location.pathname, navigate]);

  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => {
      // 只有 preventDefault 才会触发浏览器确认；returnValue 是给旧浏览器的兼容写法。
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  function confirm() {
    const action = manual?.run;
    setManual(null);
    action?.();
  }

  function cancel() {
    setManual(null);
  }

  return {
    pending: manual,
    request: useCallback((message: string, run: () => void) => {
      if (!dirty) {
        run();
        return;
      }
      setManual({ message, run });
    }, [dirty]),
    confirm,
    cancel,
  };
}
