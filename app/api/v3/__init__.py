"""企业 v3 API（A 批）。

模块边界：

* ``config``  — 环境变量到运行配置
* ``schemas`` — 请求/响应模型（``extra="forbid"``）
* ``deps``    — 认证、CSRF 与应用上下文
* ``app``     — 路由与错误映射（薄控制器）
"""

from app.api.v3.app import API_V3_VERSION, create_v3_app
from app.api.v3.config import EnterpriseSettings

__all__ = ["API_V3_VERSION", "EnterpriseSettings", "create_v3_app"]
