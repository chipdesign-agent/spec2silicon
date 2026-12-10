"""Simulator Profile 的领域服务：批准目录解析、版本追加、启停与校验。

控制器只做鉴权与序列化；「这个 profile 到底能不能跑」的判定一律在这里落定：

* 正文永远先经 :func:`app.verification.profile_models.resolve_profile_spec` 与
  ``app/tools/eda/profiles.py`` 的批准目录对账，未登记配方抛
  :class:`~app.errors.UnsupportedToolError`，**不回落默认值**；
* ``readiness`` 由装配根注入的本机探测给出；探测失败降级为 ``unknown``，
  绝不把「缓存里曾经 healthy」当成能力存在（红线：工具缺失要如实报）；
* 校验报告区分**配置不合法**（error，挡住写入）与**环境未就绪**
  （availability，随响应返回但不改写历史版本）。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime

from app.errors import ConflictError, InvalidRequestError, ResourceNotFoundError
from app.scheduling.models import ResourceLimits
from app.security.scope import ResourceScope
from app.tools.eda.profiles import list_profiles
from app.verification.profile_models import (
    HDL_STANDARD_LANG,
    PROFILE_RESOURCE_CEILING,
    ProfileDiagnostic,
    ProfileStatus,
    ProfileVersionRecord,
    ResolvedProfile,
    SimulatorProfileRecord,
    SimulatorProfileSpec,
    VersionStatus,
    profile_findings,
    resolve_profile_spec,
)
from app.verification.profile_store import SimulatorProfileStore

#: 返回本机真实可用的仿真器名（例如 ``["verilator"]``）；抛异常 = 探测不了。
SimulatorReadiness = Callable[[], Iterable[str]]

AVAILABILITY_READY = "ready"
AVAILABILITY_NOT_READY = "not_ready"
AVAILABILITY_UNKNOWN = "unknown"


@dataclass(frozen=True)
class ProfileValidationReport:
    """一次校验的结果；``valid`` 只由配置错误决定。"""

    valid: bool
    errors: tuple[ProfileDiagnostic, ...]
    warnings: tuple[ProfileDiagnostic, ...]
    simulator: str
    local_runnable: bool
    catalogue_digest: str
    availability: str
    clamped: tuple[dict[str, object], ...]
    capabilities: dict[str, object]
    resources: dict[str, object]

    def payload(self) -> dict[str, object]:
        return {
            "valid": self.valid,
            "errors": [item.payload() for item in self.errors],
            "warnings": [item.payload() for item in self.warnings],
            "simulator": self.simulator,
            "local_runnable": self.local_runnable,
            "catalogue_digest": self.catalogue_digest,
            "availability": self.availability,
            "clamped": list(self.clamped),
            "capabilities": self.capabilities,
            "resources": self.resources,
        }


class SimulatorProfileService:
    def __init__(
        self,
        store: SimulatorProfileStore,
        *,
        readiness: SimulatorReadiness | None = None,
        limits: ResourceLimits = PROFILE_RESOURCE_CEILING,
    ) -> None:
        self._store = store
        self._readiness = readiness
        self._limits = limits

    # ---------------------------------------------------------------- 读取

    def get(
        self, *, scope: ResourceScope, profile_id: str
    ) -> SimulatorProfileRecord | None:
        return self._store.get(scope=scope, profile_id=profile_id)

    def require(
        self, *, scope: ResourceScope, profile_id: str
    ) -> SimulatorProfileRecord:
        return self._store.require(scope=scope, profile_id=profile_id)

    def search(
        self,
        *,
        scope: ResourceScope,
        status: ProfileStatus | None = None,
        limit: int = 50,
        before_updated_at: datetime | None = None,
        before_profile_id: str | None = None,
    ) -> tuple[SimulatorProfileRecord, ...]:
        return self._store.list(
            scope=scope, status=status, limit=limit,
            before_updated_at=before_updated_at, before_profile_id=before_profile_id,
        )

    def versions(
        self,
        *,
        scope: ResourceScope,
        profile_id: str,
        limit: int = 50,
        before_version: int | None = None,
    ) -> tuple[ProfileVersionRecord, ...]:
        self._store.require(scope=scope, profile_id=profile_id)
        return self._store.list_versions(
            scope=scope, profile_id=profile_id, limit=limit, before_version=before_version,
        )

    def get_version(
        self,
        *,
        scope: ResourceScope,
        profile_id: str,
        version: int | None = None,
        profile_version_id: str | None = None,
    ) -> ProfileVersionRecord:
        record = self._store.get_version(
            scope=scope, profile_id=profile_id,
            profile_version_id=profile_version_id, version=version,
        )
        if record is None:
            raise InvalidRequestError("Simulator Profile 版本不存在")
        return record

    def default_version(
        self, *, scope: ResourceScope, profile_id: str
    ) -> ProfileVersionRecord | None:
        """取默认版本；``default_version = 0`` 表示用户还没选过默认。"""

        head = self._store.require(scope=scope, profile_id=profile_id)
        if not head.has_default:
            return None
        record = self._store.get_version(scope=scope, profile_id=profile_id,
                                         version=head.default_version)
        if record is None:
            raise ConflictError("默认版本指针指向不存在的版本", profile_id=profile_id)
        return record

    def bindable_version(
        self, *, scope: ResourceScope, profile_id: str, version: int | None = None
    ) -> ProfileVersionRecord:
        """给 Verify 预检/Plan 用：profile 或版本被禁用时直接拒绝绑定。"""

        head = self._store.require(scope=scope, profile_id=profile_id)
        if head.status is not ProfileStatus.ACTIVE:
            raise ConflictError(
                "Simulator Profile 已停用，不能用于新的执行",
                profile_id=profile_id, status=str(head.status),
            )
        target = version if version is not None else head.default_version
        if target <= 0:
            raise ConflictError("Simulator Profile 尚未指定默认版本", profile_id=profile_id)
        record = self.get_version(scope=scope, profile_id=profile_id, version=target)
        if record.status is not VersionStatus.ACTIVE:
            raise ConflictError(
                "Simulator Profile 版本已退役，不能用于新的执行", version=target
            )
        return record

    def resolve_bound(
        self, *, scope: ResourceScope, profile_version_id: str
    ) -> tuple[SimulatorProfileRecord, ProfileVersionRecord, ProfileValidationReport]:
        """给 Verify 预检用：Plan 只存了版本 ID，这里反查并复核可绑定性。

        返回当下的 catalogue/可用性判定，而不是写入时缓存的那一份：
        “注册成功、缓存 healthy、许可可用、仿真 PASS”是四个不同事实（方案 §5.4）。
        """

        version = self._store.find_version(scope=scope, profile_version_id=profile_version_id)
        if version is None:
            raise ResourceNotFoundError(
                "Simulator Profile 版本不存在", profile_version_id=profile_version_id
            )
        head = self._store.require(scope=scope, profile_id=version.profile_id)
        if head.status is not ProfileStatus.ACTIVE:
            raise ConflictError(
                "Simulator Profile 已停用，不能用于新的执行",
                profile_id=head.profile_id, status=str(head.status),
            )
        if version.status is not VersionStatus.ACTIVE:
            raise ConflictError(
                "Simulator Profile 版本已退役，不能用于新的执行",
                profile_version_id=profile_version_id,
            )
        return head, version, self._report(
            version.spec, resolve_profile_spec(version.spec, limits=self._limits)
        )

    # ---------------------------------------------------------------- 写入

    def create(
        self,
        *,
        scope: ResourceScope,
        name: str,
        display_name: str,
        description: str,
        spec: SimulatorProfileSpec,
        actor: str,
        now: datetime,
        message: str = "",
    ) -> tuple[SimulatorProfileRecord, ProfileVersionRecord, ProfileValidationReport]:
        resolved = resolve_profile_spec(spec, limits=self._limits)
        report = self._report(spec, resolved)
        if not report.valid:
            raise InvalidRequestError(
                "Simulator Profile 配置不合法",
                codes=[item.code for item in report.errors],
            )
        record, version = self._store.create(
            scope=scope, name=name, display_name=display_name, description=description,
            spec=spec, simulator=resolved.simulator, capabilities=resolved.capabilities(),
            resources=resolved.resources_payload(), actor=actor, now=now, message=message,
        )
        return record, version, report

    def add_version(
        self,
        *,
        scope: ResourceScope,
        profile_id: str,
        spec: SimulatorProfileSpec,
        expected_version: int,
        actor: str,
        now: datetime,
        message: str = "",
        set_default: bool = True,
    ) -> tuple[ProfileVersionRecord, bool, ProfileValidationReport]:
        resolved = resolve_profile_spec(spec, limits=self._limits)
        report = self._report(spec, resolved)
        if not report.valid:
            raise InvalidRequestError(
                "Simulator Profile 配置不合法",
                codes=[item.code for item in report.errors],
            )
        version, created = self._store.add_version(
            scope=scope, profile_id=profile_id, spec=spec, simulator=resolved.simulator,
            capabilities=resolved.capabilities(), resources=resolved.resources_payload(),
            expected_version=expected_version, actor=actor, now=now, message=message,
            set_default=set_default,
        )
        return version, created, report

    def update_meta(
        self,
        *,
        scope: ResourceScope,
        profile_id: str,
        expected_version: int,
        actor: str,
        now: datetime,
        display_name: str | None = None,
        description: str | None = None,
        status: ProfileStatus | None = None,
        default_version: int | None = None,
    ) -> SimulatorProfileRecord:
        if default_version is not None:
            # 设默认之前先按 catalogue 复核目标版本，避免把指针指向跑不起来的东西。
            existing = self._store.get_version(
                scope=scope, profile_id=profile_id, version=default_version
            )
            if existing is None:
                raise InvalidRequestError("默认版本指针指向不存在的版本")
            self._report(existing.spec, resolve_profile_spec(existing.spec, limits=self._limits))
        return self._store.patch(
            scope=scope, profile_id=profile_id, expected_version=expected_version,
            actor=actor, now=now, display_name=display_name, description=description,
            status=status, default_version=default_version,
        )

    def set_enabled(
        self,
        *,
        scope: ResourceScope,
        profile_id: str,
        enabled: bool,
        expected_version: int,
        actor: str,
        now: datetime,
    ) -> SimulatorProfileRecord:
        head = self._store.require(scope=scope, profile_id=profile_id)
        if head.status is ProfileStatus.ARCHIVED:
            raise ConflictError("已归档的 Simulator Profile 不能重新启用")
        return self.update_meta(
            scope=scope, profile_id=profile_id, expected_version=expected_version,
            actor=actor, now=now,
            status=ProfileStatus.ACTIVE if enabled else ProfileStatus.DISABLED,
        )

    def archive(
        self,
        *,
        scope: ResourceScope,
        profile_id: str,
        expected_version: int,
        actor: str,
        now: datetime,
    ) -> SimulatorProfileRecord:
        """归档而不是删除：历史 Run 仍要能解析出当时的配方。"""

        return self.update_meta(
            scope=scope, profile_id=profile_id, expected_version=expected_version,
            actor=actor, now=now, status=ProfileStatus.ARCHIVED,
        )

    def set_version_status(
        self,
        *,
        scope: ResourceScope,
        profile_id: str,
        version: int,
        status: VersionStatus,
        expected_version: int,
        actor: str,
        now: datetime,
    ) -> ProfileVersionRecord:
        return self._store.set_version_status(
            scope=scope, profile_id=profile_id, version=version, status=status,
            expected_version=expected_version, actor=actor, now=now,
        )

    # ------------------------------------------------------------ 校验/目录

    def validate(
        self, *, scope: ResourceScope, profile_id: str, version: int | None = None
    ) -> ProfileValidationReport:
        """对**已存**的版本重跑校验（含当前 catalogue 与本机探测）。"""

        head = self._store.require(scope=scope, profile_id=profile_id)
        target = version if version is not None else head.default_version
        record = self.get_version(scope=scope, profile_id=profile_id, version=target)
        return self._report(record.spec, resolve_profile_spec(record.spec, limits=self._limits))

    def preview(
        self, *, spec: SimulatorProfileSpec
    ) -> ProfileValidationReport:
        """不落库的校验：新建向导与 Inspector 实时提示都用它。"""

        return self._report(spec, resolve_profile_spec(spec, limits=self._limits))

    def catalogue(self, *, include_experimental: bool = True) -> tuple[dict[str, object], ...]:
        """批准目录视图：前端只能从这里选，不能自由填仿真器名。"""

        available = self._available_simulators()
        entries: list[dict[str, object]] = []
        for profile in list_profiles(include_experimental=include_experimental):
            if available is None or not profile.local_runnable:
                # 本机探测不覆盖商业仿真器：它们的可用性取决于 Provider，
                # 本轮只能诚实地说「未知」，不能说「没装」也不能说「就绪」。
                availability = AVAILABILITY_UNKNOWN
            else:
                availability = (AVAILABILITY_READY if profile.simulator in available
                                else AVAILABILITY_NOT_READY)
            entries.append({
                "catalogue_profile_id": profile.profile_id,
                "display_name": profile.display_name,
                "simulator": profile.simulator,
                "experimental": profile.experimental,
                "local_runnable": profile.local_runnable,
                "trace_formats": list(profile.trace_formats),
                "coverage": profile.coverage,
                "top_level_lang": profile.top_level_lang,
                "hdl_standards": hdl_standards_for(profile.top_level_lang),
                "description": profile.description,
                "digest": profile.digest(),
                "availability": availability,
            })
        return tuple(entries)

    # ---------------------------------------------------------------- 内部

    def _available_simulators(self) -> frozenset[str] | None:
        if self._readiness is None:
            return None
        try:
            return frozenset(str(value) for value in self._readiness())
        except Exception:  # noqa: BLE001 - 探测失败只能报未知，不能声称可用
            return None

    def _availability(self, resolved: ResolvedProfile) -> str:
        available = self._available_simulators()
        if available is None:
            return AVAILABILITY_UNKNOWN
        if resolved.simulator in available and resolved.local_runnable:
            return AVAILABILITY_READY
        if not resolved.local_runnable:
            # 商业配方不在本机探测范围内：能不能用取决于 Provider，本轮只能说未知。
            return AVAILABILITY_UNKNOWN
        return AVAILABILITY_NOT_READY

    def _report(
        self, spec: SimulatorProfileSpec, resolved: ResolvedProfile
    ) -> ProfileValidationReport:
        findings = profile_findings(spec, resolved)
        availability = self._availability(resolved)
        if availability == AVAILABILITY_NOT_READY and resolved.local_runnable:
            findings = findings + (ProfileDiagnostic(
                "simulator_not_installed", "warning",
                f"本机未探测到 {resolved.simulator}，提交执行会返回 NOT_INSTALLED",
                field="catalogue_profile_id",
            ),)
        errors = tuple(item for item in findings if item.level == "error")
        warnings = tuple(item for item in findings if item.level == "warning")
        return ProfileValidationReport(
            valid=not errors, errors=errors, warnings=warnings,
            simulator=resolved.simulator, local_runnable=resolved.local_runnable,
            catalogue_digest=resolved.catalogue_digest, availability=availability,
            clamped=resolved.clamped, capabilities=resolved.capabilities(),
            resources=resolved.resources_payload(),
        )


def hdl_standards_for(top_level_lang: str) -> tuple[str, ...]:
    """某种语言族下允许的 HDL 标准；前端 Inspector 的候选项来自这里。"""

    return tuple(sorted(key for key, lang in HDL_STANDARD_LANG.items() if lang == top_level_lang))


__all__ = [
    "AVAILABILITY_NOT_READY",
    "AVAILABILITY_READY",
    "AVAILABILITY_UNKNOWN",
    "SimulatorProfileService",
    "ProfileValidationReport",
    "hdl_standards_for",
]
