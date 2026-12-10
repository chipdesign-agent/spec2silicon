"""v2 入口「按 revision 物化」的 L1 步骤（阶段十三 P0-C）。

严格顺序（``docs/design-to-run-workflow.md`` §4.1）：

1. ``read_revision``：带 verify-on-read 的读取，重算三哈希并逐文件校验字节；
2. 交叉校验：顶层模块 / 验证包 / 编译参数必须与所选 v2 注册契约一致
   （换包等于换验证契约，必须新建 revision；参数不得被 run 级覆盖）；
3. ``build_binding``：生成不可变绑定对象（纯内存）；
4. 物化成 ``BundleTextInput``：执行期读的是 revision 字节，不是仓库工作树，
   也不是最新草稿（不变量 2）。

调用方负责严格三步序：``create(PENDING)`` → ``INSERT binding`` → ``submit``。
本模块只做只读校验与内存构造，任何失败都不写 run 表。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from app.design.binding import RunDesignBinding, build_binding
from app.design.service import DesignService
from app.errors import InvalidRequestError
from app.models.design_snapshot import RunConfigOverrides
from app.models.rtl_bundle import BundleTextInput, SourceText
from app.security.scope import ResourceScope
from app.verification.packages.catalog import select_parameters

#: v2 是单租户部署（企业模式拒绝挂 v2），绑定行的创建人固定为该服务主体。
LEGACY_ACTOR = "service:cda-v2"

_REVISION_ID_RE = re.compile(r"^[0-9a-f]{32}$")


@dataclass(frozen=True)
class RevisionRun:
    """一次按 revision 发起运行所需的全部材料。"""

    binding: RunDesignBinding
    rtl: BundleTextInput


class RevisionRunIntake:
    """v2 的 L1：把 revision 校验并物化成绑定 + 可执行输入。"""

    def __init__(self, *, designs: DesignService, scope: ResourceScope, actor: str = LEGACY_ACTOR) -> None:
        if not scope.executable:
            raise InvalidRequestError("revision 运行只属于工作区级作用域")
        self._designs = designs
        self._scope = scope
        self._actor = actor

    @property
    def scope(self) -> ResourceScope:
        return self._scope

    def prepare(
        self,
        *,
        run_id: str,
        design: str,
        verification_package: str,
        parameters: dict[str, int] | None,
        design_revision_id: str,
        overrides: RunConfigOverrides | None,
        now: datetime,
    ) -> RevisionRun:
        if not _REVISION_ID_RE.match(design_revision_id or ""):
            raise InvalidRequestError("design_revision_id 必须是 32 位小写十六进制")
        snapshot = self._designs.read_revision(scope=self._scope, revision_id=design_revision_id)
        revision = snapshot.revision
        if revision.top_module != design:
            raise InvalidRequestError(
                "revision 的顶层模块与所选设计不一致",
                revision_top=revision.top_module,
                design=design,
            )
        if revision.verification_package != verification_package:
            raise InvalidRequestError(
                "验证包属于设计级配置：换包必须先提交新 revision",
                revision_package=revision.verification_package,
                requested_package=verification_package,
            )
        selected = select_parameters(design, verification_package, parameters)
        for key, value in snapshot.body.parameters.items():
            if selected.get(key) != value:
                raise InvalidRequestError(
                    "运行参数与 revision 记录不一致",
                    parameter=key,
                    revision_value=value,
                    requested_value=selected.get(key),
                )
        binding = build_binding(
            run_id=run_id,
            snapshot=snapshot,
            overrides=overrides,
            created_by=self._actor,
            created_at=now,
        )
        files = tuple(
            SourceText(path=item.path, role=item.role, text=snapshot.texts[item.path])
            for item in snapshot.body.files
        )
        rtl = BundleTextInput(
            top=snapshot.body.top_module,
            entry_file=snapshot.body.entry_file,
            files=files,
            include_dirs=snapshot.body.include_dirs,
            parameters=selected,
        )
        return RevisionRun(binding=binding, rtl=rtl)


__all__ = ["LEGACY_ACTOR", "RevisionRun", "RevisionRunIntake"]
