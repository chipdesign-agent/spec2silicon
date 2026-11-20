"""FastAPI 接口层（Phase 6）。

分层：``schemas``（HTTP 契约）→ ``service``（任务状态机）→ ``workers``（工作流装配）
→ ``app``（路由/鉴权/错误映射）。

本包导入时不构造应用，也不导入 FastAPI 的重依赖之外的东西，
这样只用到 :class:`~app.api.service.RunManager` 的测试不必起服务器。
"""
