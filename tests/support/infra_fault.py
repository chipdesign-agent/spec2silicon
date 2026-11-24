"""基础设施故障（INFRA_FAULT）与普通断言失败的区分。

红线：Docker、MySQL、MinIO 等基础设施不可用**不是**"用例失败"，更不能 skip
成通过——必须显式报 ``INFRA_FAULT``，并用专用退出码离开，让 CI 能区分"代码坏了"
和"机器坏了"。
"""

from __future__ import annotations

#: 专用退出码（``EX_UNAVAILABLE``）：与 pytest 的 0/1/2/3/4/5 都不同
INFRA_FAULT_EXIT_CODE = 69

#: 供终端 banner 与 scripts/verify.py 识别的固定前缀
INFRA_FAULT_PREFIX = "INFRA_FAULT: infrastructure unavailable"


class InfrastructureFault(RuntimeError):
    """Docker / MySQL / MinIO 等基础设施不可用（不是被测代码/断言的问题）。"""
