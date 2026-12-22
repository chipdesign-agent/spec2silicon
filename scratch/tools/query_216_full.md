# [216] 全文（4735 字符）——后半段

断过滤。
失败现场 failure_window 的 schema 尚未收敛：CycleBench.check 产出旧结构而 FailureRecorder 产出 FailureWindow 契约结构，双方都标称 schema_version: 1，导致增强验证套件的失败现场被归档但无法解析（见 PROGRESS.md）。
二、前端设计存在的问题

新旧两套工作区与路由外壳并存（UX 与状态语义割裂）

WorkspaceFlow.tsx 中，DesignCanvasEntry 每次进入画布都要先请求一次 IDE 契约的 ide.design(id) 判断 draft_authority：
assets 走新的 DesignCanvasPage.tsx（套用 DesignShell.tsx，服务端版本化双草稿 rtl-structure@1）；
非 assets 回落到旧的 DraftEditor（位于 WorkspaceFlow.tsx，不套用 DesignShell，仍保留本地 IndexedDB 导入、4 页签结构和旧 /restore-commit 链）。
结果是同一 /designs/:designId/canvas URL 在不同设计上呈现出不同的导航外壳、面包屑与持久化语义，且每次进画布都多一轮串行请求。

路由架构限制导致未保存守卫依赖 DOM Hack

App.tsx 使用声明式 <BrowserRouter> + 嵌套 <Routes>，无法使用 react-router-dom@7.18.6 的 useBlocker。
useUnsavedGuard.ts 只好在 document 捕获阶段全局拦截 <a> 标签点击事件并配合 beforeunload。该方案无法拦截浏览器的前进/后退（POP）操作，也无法拦截直接调用 navigate(...) 的非锚点跳转。

缺少共享服务端状态缓存，跨页重复请求与客户端过滤严重

前端没有统一的查询缓存层（如 React Query / SWR），页面普遍依赖局部的 useAbortableLoad.ts 在组件挂载时发起独立请求。
在 DesignShell 对应的 8 个设计子页面间切换时，设计详情、草稿或版本列表在切页时反复重新请求；DesignRunsPage.tsx 则因后端缺少 design_id 查询参数，每次同时请求 design + runs（最多 100 条）+ designs（Reports 页还加请求 overview），再在浏览器端 .filter() 裁剪，导致超过 100 条窗口的历史 Run 不可见。

代码分割失效与首屏资源过重

App.tsx 和 WorkspaceFlow.tsx 对所有路由页面全部采用同步静态 import（包含依赖 @xyflow/react、@xterm/xterm 等重型库的页面），未在路由层做 React.lazy 懒加载。
RevisionFileDiff.tsx 与 AgentRepairPanel.tsx 均直接静态导入 CodeDiff.tsx，导致其与 Monaco（monaco-editor 核心包）打进同一加载路径，构建持续触发大 chunk 警告。

超大单体文件与大量遗留孤儿组件堆积

样式单体膨胀：web/src/styles.css 高达 5,287 行，所有业务模块、画布、编辑器、登录页共用一个全局样式表，缺乏模块化隔离。
巨型组件与客户端：enterprise.ts（1,705 行）、DesignCanvasPage.tsx（803 行）、WorkspaceFlow.tsx（773 行）、DesignWorkflowPage.tsx（679 行）高度集中了路由分发、状态机、API 编排与 UI 渲染。
死代码/空目录残留：web/src/components/blockdiagram/ 下的 ProjectExplorer.tsx（501 行）、CanvasToolbar.tsx（401 行）、WorkspaceDock.tsx（354 行）、RightRail.tsx、WorkspaceTopBar.tsx 在当前源码中零引用（仅自身定义），且存在 web/src/components/rtl-canvas/、web/src/components/rtl-designer/ 两个空目录。

i18n 接入支离破碎，中英文硬编码混杂

顶栏已提供 LanguageSwitcher.tsx 和 I18nContext.tsx，但大量页面并未接入 useT()：例如 DesignFilesPage.tsx、TopBar.tsx、ErrorBoundary.tsx 硬编码英文；RemoteProvidersPage.tsx 硬编码中文；DesignOverviewPage.tsx 则同时混用 t(...) 与硬编码英文提示，语言切换实际无法覆盖全站。

既有审计文档与代码现实脱节

根目录的 FRONTEND_ARCHITECTURE_AUDIT.md 存在多处与真实代码不符的过时记录（如将 package.json 中的 react@18.3.1 写为 React 19、将 5,287 行的 styles.css 写为 ~2,000 行、将 useUnsavedGuard 误记为使用 useBlocker、声称无暗色模式与无 ErrorBoundary），容易误导后续排障与重构判断。 这是我才发现的问题，应该如何安排到现有的流程中解决
