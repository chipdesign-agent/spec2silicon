"""Host Sandbox Controller（C 批）：唯一接触 Docker 的组件。

硬边界：

* 只通过白名单命令（``docker.*``）与 ``shell=False`` 的参数数组调用 Docker；
* 不接受调用方追加任意选项，``--network=none``、``--read-only``、``--cap-drop=ALL``、
  ``no-new-privileges``、tmpfs 与 pids 上限全部由本模块固定；
* **不使用** ``--rm``：先取日志/inspect/OOM 证据，再显式 ``docker rm``；
* 只有确认容器已退出才允许删除；停止先 TERM（``docker stop --time=10``），
  仍在运行才 KILL，并再次 inspect 确认；
* 恢复只处理带受管标签的容器；不执行全局 prune，不删除未知容器；
* **创建前强制配额**：默认最多同时存在 3 个受管容器（``CDA_SANDBOX_MAX_CONTAINERS``）；
  先回收静置超过宽限期的已退出容器，仍达上限就拒绝创建，杜绝无限堆积；
* 镜像按 digest 复现；拉取只有网络型故障允许一次有界重试。
"""

from __future__ import annotations

import json
import os
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from app.errors import (
    ChipDesignError,
    ConfigurationError,
    ConflictError,
    IsolationUnavailableError,
    ToolNotInstalledError,
)
from app.models.rtl_bundle import text_bundle_digest
from app.observability.logging import get_logger
from app.runtime.isolation import IMAGE_PATTERN
from app.runtime.process import ProcessExecutor, StreamResult
from app.sandbox.limits import (
    HARD_MAX_CONTAINERS,
    HARD_REAP_GRACE_S,
    keep_containers,
    resolve_max_containers,
    resolve_reap_grace_s,
)
from app.sandbox.models import (
    DEFAULT_LOG_BUDGET_BYTES,
    LABEL_MANAGED,
    ContainerInspection,
    ContainerRef,
    ContainerSpec,
    ContainerState,
    LogChunk,
    MountSpec,
    ObservedResources,
    ResourceSample,
    RuntimeObservation,
    StopReport,
    observed_from_inspection,
)

logger = get_logger("sandbox.controller")

DIGEST_PATTERN = re.compile(r"^sha256:[0-9a-f]{64}$")
PULL_TIMEOUT_S = 120.0
STOP_GRACE_S = 10
DEFAULT_PREVIEW_BYTES = 256 * 1024
_NETWORK_HINTS = (
    "i/o timeout",
    "connection refused",
    "connection reset",
    "no such host",
    "tls handshake timeout",
    "network is unreachable",
    "temporary failure",
    "context deadline exceeded",
)


@dataclass(frozen=True)
class ResolvedImage:
    """镜像解析结果；``reference`` 已绑定 digest。"""

    reference: str
    image_id: str
    digests: tuple[str, ...]

    def describe(self) -> dict[str, object]:
        return {
            "reference": self.reference,
            "image_id": self.image_id,
            "digests": list(self.digests),
        }


@dataclass(frozen=True)
class ReclaimReport:
    """一次回收的真实结果；名字与失败原因都来自 inspect/rm，不做推测。"""

    limit: int
    removed: tuple[str, ...]
    failed: tuple[tuple[str, str], ...]
    running: tuple[str, ...]
    retained: tuple[str, ...]

    def describe(self) -> dict[str, object]:
        return {
            "limit": self.limit,
            "removed": list(self.removed),
            "failed": [list(item) for item in self.failed],
            "running": list(self.running),
            "retained": list(self.retained),
        }


class SandboxCapacityError(ConflictError):
    """Capacity was exhausted before any container create request was sent."""


class HostSandboxController:
    def __init__(
        self,
        executor: ProcessExecutor,
        *,
        required_digest: str | None = None,
        log_budget_bytes: int = DEFAULT_LOG_BUDGET_BYTES,
        max_containers: int | None = None,
        reap_grace_s: float | None = None,
    ) -> None:
        if os.name == "nt":
            raise ConfigurationError(
                "受管容器依赖 Linux/WSL 的 docker socket；Windows 原生进程不提供静默降级"
            )
        if required_digest is not None and not DIGEST_PATTERN.match(required_digest):
            raise ConfigurationError("required_digest 必须是 sha256:<64 hex>", value=required_digest)
        if log_budget_bytes < 1024:
            raise ConfigurationError("日志预算过小", log_budget_bytes=log_budget_bytes)
        self._executor = executor
        self._required_digest = required_digest
        self._log_budget = log_budget_bytes
        # 默认 3 个；显式参数优先于环境变量。非法配置在启动期就失败，不留到运行中。
        self._max_containers = (
            resolve_max_containers() if max_containers is None else max_containers
        )
        if not 1 <= self._max_containers <= HARD_MAX_CONTAINERS:
            raise ConfigurationError(
                f"max_containers 超出允许范围 1..{HARD_MAX_CONTAINERS}", value=max_containers
            )
        self._reap_grace_s = (
            resolve_reap_grace_s() if reap_grace_s is None else reap_grace_s
        )
        if not 0.0 <= self._reap_grace_s <= HARD_REAP_GRACE_S:
            raise ConfigurationError(
                f"reap_grace_s 超出允许范围 0..{HARD_REAP_GRACE_S}", value=reap_grace_s
            )
        self._capacity_lock = threading.Lock()
        self.reap_guard: Callable[[ContainerRef], bool] | None = None

    # ------------------------------------------------------------------ 镜像

    def resolve_image(self, image: str, *, pull: bool = True) -> ResolvedImage:
        if not IMAGE_PATTERN.match(image):
            raise ConfigurationError("镜像引用非法", image=image)
        first = self._image_inspect(image)
        if first is None:
            if not pull:
                raise IsolationUnavailableError("镜像不存在且未开启拉取", image=image)
            self._pull(image)
            first = self._image_inspect(image)
        if first is None:
            raise IsolationUnavailableError("镜像不可用（inspect 失败）", image=image)
        image_id = str(first.get("Id", ""))
        digests = tuple(str(item) for item in first.get("RepoDigests") or ())
        if not DIGEST_PATTERN.match(image_id):
            raise IsolationUnavailableError("镜像 Id 不是 digest 形式", image=image, value=image_id)
        if self._required_digest is not None and self._required_digest != image_id and not any(
            d.endswith("@" + self._required_digest) for d in digests
        ):
            raise IsolationUnavailableError(
                "镜像 digest 与批准值不一致（拒绝使用未固定 digest 的镜像）",
                image=image,
                expected=self._required_digest,
                actual=image_id,
            )
        reference = self._digest_reference(image, image_id, digests)
        return ResolvedImage(reference=reference, image_id=image_id, digests=digests)

    def _image_inspect(self, image: str) -> dict[str, object] | None:
        result = self._executor.run("docker.image_inspect", positionals=(image,), timeout_s=60)
        if result.exit_code != 0:
            return None
        try:
            payload = json.loads(result.stdout or "[]")
        except json.JSONDecodeError as exc:
            raise IsolationUnavailableError("镜像 inspect 输出不是 JSON", image=image) from exc
        if not isinstance(payload, list) or not payload:
            return None
        item = payload[0]
        return item if isinstance(item, dict) else None

    def _pull(self, image: str) -> None:
        attempts = 0
        while attempts < 2:
            attempts += 1
            result = self._executor.run("docker.pull", positionals=(image,), timeout_s=PULL_TIMEOUT_S)
            if result.exit_code == 0:
                return
            text = (result.stdout + result.stderr).lower()
            retryable = any(hint in text for hint in _NETWORK_HINTS)
            if not retryable or attempts >= 2:
                raise IsolationUnavailableError(
                    "镜像拉取失败（仅网络型故障允许一次有界重试）",
                    image=image,
                    attempts=attempts,
                    exit_code=result.exit_code,
                )
            logger.warning("image pull retry", extra={"image": image, "attempt": attempts})

    @staticmethod
    def _digest_reference(image: str, image_id: str, digests: tuple[str, ...]) -> str:
        for digest in digests:
            if "@" in digest:
                return digest
        # 本地镜像的 Id 不是 registry manifest digest，直接用 Id，不能拼伪 RepoDigest。
        return image_id

    # ------------------------------------------------------------------ 创建/启动

    def create(self, spec: ContainerSpec, *, image: ResolvedImage) -> ContainerRef:
        # 同一进程内串行执行"计数 → 回收 → 创建"；跨进程靠受管标签计数兜底。
        with self._capacity_lock:
            self._ensure_capacity()
            return self._create_locked(spec, image=image)

    def _create_locked(self, spec: ContainerSpec, *, image: ResolvedImage) -> ContainerRef:
        flags = [f"--name={spec.container_name()}"]
        for key, value in spec.labels().items():
            flags.append(f"--label={key}={_label_value(value)}")
        for mount in spec.mounts:
            flags.append(_mount_flag(mount))
        flags.extend(
            [
                f"--cpus={spec.cpus}",
                f"--memory={spec.memory_mib}m",
                f"--pids-limit={spec.pids_limit}",
            ]
        )
        # 安全加固：memory-swap 默认等于 memory（禁止 swap 绕过内存限制）
        swap = spec.memory_swap_mib if spec.memory_swap_mib is not None else spec.memory_mib
        flags.append(f"--memory-swap={swap}m")
        # seccomp profile
        if spec.seccomp_profile:
            flags.append(f"--security-opt=seccomp={spec.seccomp_profile}")
        if spec.user:
            flags.append(f"--user={spec.user}")
        if spec.workdir and spec.workdir != "/":
            flags.append(f"--workdir={spec.workdir}")
        positionals = (image.reference, *spec.argv)
        result = self._executor.run(
            "docker.create", flags=tuple(flags), positionals=positionals, timeout_s=120
        )
        if result.exit_code != 0:
            raise IsolationUnavailableError(
                "创建受管容器失败",
                job=spec.job_id,
                exit_code=result.exit_code,
                detail=(result.stderr or result.stdout)[:400],
            )
        container_id = (result.stdout or "").strip().splitlines()[-1].strip()
        if not re.match(r"^[0-9a-f]{12,64}$", container_id):
            raise IsolationUnavailableError("docker create 未返回容器 ID", value=container_id[:80])
        return ContainerRef(
            container_id=container_id,
            name=spec.container_name(),
            image=image.reference,
            labels=spec.labels(),
        )

    def start(self, ref: ContainerRef, *, timeout_s: float = 120.0) -> None:
        result = self._executor.run(
            "docker.start", positionals=(ref.container_id,), timeout_s=timeout_s
        )
        if result.exit_code != 0:
            raise IsolationUnavailableError(
                "启动受管容器失败",
                container=ref.container_id,
                detail=(result.stderr or result.stdout)[:400],
            )

    def verify_observed(self, ref: ContainerRef, spec: ContainerSpec) -> ObservedResources:
        """启动后核对实际资源；不匹配立即停止并拒绝执行。"""

        inspection = self.inspect(ref)
        observed = observed_from_inspection(inspection)
        if not observed.matches(cpus=spec.cpus, memory_mib=spec.memory_mib):
            self.stop(ref)
            raise ConflictError(
                "容器实际资源与批准值不一致，拒绝执行",
                container=ref.container_id,
                observed=observed.model_dump(),
                approved={"cpus": spec.cpus, "memory_mib": spec.memory_mib},
            )
        return observed

    # ------------------------------------------------------------------ 观测

    def inspect(
        self, ref: ContainerRef | str, *, expected_mounts: tuple[MountSpec, ...] | None = None,
    ) -> ContainerInspection:
        target = ref.container_id if isinstance(ref, ContainerRef) else ref
        result = self._executor.run("docker.inspect", positionals=(target,), timeout_s=30)
        if result.exit_code != 0:
            raise IsolationUnavailableError(
                "docker inspect 失败",
                container=target,
                detail=(result.stderr or result.stdout)[:400],
            )
        try:
            payload = json.loads(result.stdout or "[]")
        except json.JSONDecodeError as exc:
            raise IsolationUnavailableError("docker inspect 输出不是 JSON", container=target) from exc
        if not isinstance(payload, list) or len(payload) != 1 or not isinstance(payload[0], dict):
            raise IsolationUnavailableError("docker inspect 未返回唯一容器", container=target)
        item = payload[0]
        inspection = _parse_inspection(item, target)
        if expected_mounts is not None and not _matches_bind_sources(item.get("Mounts"), expected_mounts):
            return inspection.model_copy(update={"runtime_observation": None})
        return inspection

    def sample(self, ref: ContainerRef) -> ResourceSample | None:
        result = self._executor.run(
            "docker.stats", positionals=(ref.container_id,), timeout_s=30
        )
        if result.exit_code != 0:
            return None
        for line in (result.stdout or "").splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError:
                continue
            return _parse_stats(payload, ref.container_id)
        return None

    def capture_logs(
        self,
        ref: ContainerRef,
        *,
        sink: Path | str,
        budget_bytes: int | None = None,
    ) -> StreamResult:
        return self._executor.run_stream(
            "docker.logs",
            positionals=(ref.container_id,),
            sink=sink,
            max_bytes=budget_bytes or self._log_budget,
            timeout_s=60,
        )

    def preview_logs(self, path: Path | str, *, limit: int = DEFAULT_PREVIEW_BYTES) -> LogChunk:
        """读取落盘日志的尾部片段（有界），完整文件由 Artifact 层负责。"""

        target = Path(path)
        if not target.is_file():
            return LogChunk(text="", captured_bytes=0, source="docker_logs", truncated=True)
        size = target.stat().st_size
        keep = min(size, limit)
        with target.open("rb") as handle:
            handle.seek(size - keep)
            data = handle.read(keep)
        return LogChunk(
            text=data.decode("utf-8", errors="replace"),
            captured_bytes=size,
            truncated=size > keep,
            dropped_bytes=max(0, size - keep),
            source="docker_logs",
        )

    def list_managed(self) -> tuple[ContainerRef, ...]:
        result = self._executor.run("docker.ps_managed", timeout_s=30)
        if result.exit_code != 0:
            raise IsolationUnavailableError("列出受管容器失败", exit_code=result.exit_code)
        ids = [line.strip() for line in (result.stdout or "").splitlines() if line.strip()]
        refs: list[ContainerRef] = []
        for container_id in ids[:200]:
            try:
                inspection = self.inspect(container_id)
            except ChipDesignError as exc:
                raise IsolationUnavailableError("受管清单不完整，无法确认容量") from exc
            if inspection.labels.get(LABEL_MANAGED) != "1":
                continue
            refs.append(
                ContainerRef(
                    container_id=inspection.container_id,
                    name=inspection.name,
                    image=inspection.image_id,
                    labels=inspection.labels,
                )
            )
        return tuple(refs)

    # ------------------------------------------------------------------ 配额

    @property
    def max_containers(self) -> int:
        return self._max_containers

    def _ensure_capacity(self) -> None:
        """创建前的硬门禁：先回收可回收的，再按上限拒绝。

        已退出/已死亡的受管容器静置超过 ``reap_grace_s`` 才回收，避免和日志
        采集、事后取证抢时序；仍被占用（running/created 或刚退出）的容器计入上限。
        """

        now = datetime.now(UTC)
        remaining: list[ContainerInspection] = []
        for ref in self.list_managed():
            inspection = self.inspect(ref)
            if (inspection.state in {ContainerState.EXITED, ContainerState.DEAD}
                    and self._reapable(inspection, now) and not keep_containers()
                    and not any(k.startswith("com.docker.compose.") for k in inspection.labels)
                    and (self.reap_guard(ref) if self.reap_guard else 'cda.job' not in ref.labels)):
                try:
                    self.remove(
                        ContainerRef(
                            container_id=inspection.container_id,
                            name=inspection.name,
                            image=inspection.image_id,
                            labels=inspection.labels,
                        )
                    )
                    logger.info(
                        "受管容器自动回收",
                        extra={"container": inspection.name or inspection.container_id},
                    )
                    continue
                except ChipDesignError as exc:
                    logger.warning(
                        "受管容器自动回收失败",
                        extra={
                            "container": inspection.name or inspection.container_id,
                            "code": exc.code,
                        },
                    )
            remaining.append(inspection)
        if len(remaining) >= self._max_containers:
            raise SandboxCapacityError(
                "受管容器数量已达上限，拒绝继续创建（先回收已退出容器）",
                limit=self._max_containers,
                containers=[f"{item.name or item.container_id}({item.state.value})" for item in remaining[:8]],
            )

    def _reapable(self, inspection: ContainerInspection, now: datetime) -> bool:
        if inspection.finished_at is None:
            return False
        return (now - inspection.finished_at).total_seconds() >= self._reap_grace_s

    def reclaim(
        self,
        *,
        include_running: bool = False,
        keep: int = 0,
    ) -> ReclaimReport:
        """回收受管容器：默认只删已退出的，按退出时间保留最新 ``keep`` 个。

        ``include_running=True`` 时先走 stop（TERM→KILL→确认）再删；停止未确认的一律
        记为失败，不强行删除。只处理 ``cda.managed=1`` 的容器，不碰未知容器。
        """

        if keep < 0:
            raise ConfigurationError("keep 不能为负数", value=keep)
        with self._capacity_lock:
            inspections: list[ContainerInspection] = []
            for ref in self.list_managed():
                inspection = self._safe_inspect(ref.container_id)
                if inspection is not None:
                    inspections.append(inspection)
            live = [
                item
                for item in inspections
                if item.state in {ContainerState.RUNNING, ContainerState.CREATED}
            ]
            exited = [
                item
                for item in inspections
                if item.state in {ContainerState.EXITED, ContainerState.DEAD}
            ]
            exited.sort(
                key=lambda item: item.finished_at or datetime.min.replace(tzinfo=UTC),
                reverse=True,
            )
            retained = exited[:keep]
            removable = exited[keep:] + (live if include_running else [])
            removed: list[str] = []
            failed: list[tuple[str, str]] = []
            for inspection in removable:
                label = inspection.name or inspection.container_id
                ref = ContainerRef(
                    container_id=inspection.container_id,
                    name=inspection.name,
                    image=inspection.image_id,
                    labels=inspection.labels,
                )
                try:
                    if inspection.state in {ContainerState.RUNNING, ContainerState.CREATED}:
                        self.stop(ref)
                        after = self.inspect(ref)
                        if after.state not in {ContainerState.EXITED, ContainerState.DEAD}:
                            raise IsolationUnavailableError("停止未确认，拒绝删除", container=label)
                    self.remove(ref)
                    removed.append(label)
                except ChipDesignError as exc:
                    failed.append((label, exc.code))
            return ReclaimReport(
                limit=self._max_containers,
                removed=tuple(removed),
                failed=tuple(failed),
                running=tuple(item.name or item.container_id for item in live),
                retained=tuple(item.name or item.container_id for item in retained),
            )

    # ------------------------------------------------------------------ 停止/回收

    def stop(self, ref: ContainerRef, *, now: datetime | None = None) -> StopReport:
        """TERM → 确认 → 必要时 KILL → 再确认；返回的确认来自 controller 自身。"""

        moment = now or datetime.now(UTC)
        result = self._executor.run(
            "docker.stop", positionals=(ref.container_id,), timeout_s=STOP_GRACE_S + 30
        )
        waited = (datetime.now(UTC) - moment).total_seconds()
        inspection = self._safe_inspect(ref.container_id)
        if inspection is not None and inspection.state in {ContainerState.EXITED, ContainerState.DEAD}:
            return StopReport(
                container_id=ref.container_id,
                stopped=True,
                escalated=False,
                waited_s=waited,
                detail="",
            )
        self._executor.run("docker.kill", positionals=(ref.container_id,), timeout_s=30)
        inspection = self._safe_inspect(ref.container_id)
        stopped = inspection is not None and inspection.state in {
            ContainerState.EXITED,
            ContainerState.DEAD,
        }
        return StopReport(
            container_id=ref.container_id,
            stopped=stopped,
            escalated=True,
            waited_s=(datetime.now(UTC) - moment).total_seconds(),
            detail="" if stopped else f"docker stop exit={result.exit_code} 后仍未确认退出",
        )

    def remove(self, ref: ContainerRef) -> None:
        inspection = self.inspect(ref)
        if inspection.state not in {ContainerState.EXITED, ContainerState.DEAD}:
            raise ConflictError(
                "容器仍在运行，拒绝删除（必须先确认停止）",
                container=ref.container_id,
                state=inspection.state.value,
            )
        result = self._executor.run(
            "docker.rm", flags=("-v",), positionals=(ref.container_id,), timeout_s=60
        )
        if result.exit_code != 0:
            raise IsolationUnavailableError(
                "删除受管容器失败",
                container=ref.container_id,
                detail=(result.stderr or result.stdout)[:400],
            )

    def recoverable_orphans(self, known_ids: set[str]) -> tuple[ContainerInspection, ...]:
        """返回不在 ``known_ids`` 中的受管容器；**不删除**，由调用方对账数据库后决定。"""

        orphans: list[ContainerInspection] = []
        for ref in self.list_managed():
            if ref.container_id in known_ids:
                continue
            try:
                orphans.append(self.inspect(ref))
            except ChipDesignError:
                continue
        return tuple(orphans)

    def _safe_inspect(self, container_id: str) -> ContainerInspection | None:
        try:
            return self.inspect(container_id)
        except ChipDesignError:
            return None


# --------------------------------------------------------------------------- 解析


def _label_value(value: str) -> str:
    text = value.replace(" ", "_")
    if not re.match(r"^[A-Za-z0-9._/:@+-]{0,160}$", text):
        raise ConfigurationError("容器标签值非法", value=value)
    return text


def _mount_flag(mount) -> str:  # type: ignore[no-untyped-def]
    if not mount.host_path.startswith("/") or not mount.container_path.startswith("/"):
        raise ConfigurationError(
            "受管挂载必须是绝对 Linux 路径",
            host=mount.host_path,
            container=mount.container_path,
        )
    suffix = ",readonly" if mount.read_only else ""
    return f"--mount=type=bind,src={mount.host_path},dst={mount.container_path}{suffix}"


def _parse_time(value: object) -> datetime | None:
    if not isinstance(value, str) or not value or value.startswith("0001-01-01"):
        return None
    text = value.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _parse_inspection(item: dict[str, object], fallback_id: str) -> ContainerInspection:
    state = item.get("State") if isinstance(item.get("State"), dict) else {}
    config = item.get("Config") if isinstance(item.get("Config"), dict) else {}
    host = item.get("HostConfig") if isinstance(item.get("HostConfig"), dict) else {}
    labels = config.get("Labels") if isinstance(config.get("Labels"), dict) else {}
    raw_status = str(state.get("Status", "")).strip().lower()
    try:
        status = ContainerState(raw_status)
    except ValueError:
        status = ContainerState.UNKNOWN
    exit_code = state.get("ExitCode")
    return ContainerInspection(
        container_id=str(item.get("Id") or fallback_id),
        name=str(item.get("Name", "")).lstrip("/"),
        image_id=str(item.get("Image", "")),
        state=status,
        exit_code=None if exit_code is None else int(exit_code),  # type: ignore[arg-type]
        oom_killed=None if state.get("OOMKilled") is None else bool(state.get("OOMKilled")),
        started_at=_parse_time(state.get("StartedAt")),
        finished_at=_parse_time(state.get("FinishedAt")),
        labels={str(k): str(v) for k, v in labels.items()},
        memory_limit_bytes=_int_or_none(host.get("Memory")),
        cpu_quota=(
            int(host["NanoCpus"]) // 10_000 if host.get("NanoCpus")
            else _int_or_none(host.get("CpuQuota"))
        ),
        raw_state_keys=tuple(sorted(str(key) for key in state)),
        runtime_observation=_runtime_observation(item),
    )


def _runtime_observation(item: dict[str, object]) -> RuntimeObservation | None:
    """只投影 Docker 已观测的隔离配置；具体来源和目标由启动门禁核对。"""
    host, config, mounts = item.get("HostConfig"), item.get("Config"), item.get("Mounts")
    if not isinstance(host, dict) or not isinstance(config, dict) or not isinstance(mounts, list):
        return None
    if (host.get("NetworkMode") != "none" or host.get("ReadonlyRootfs") is not True
            or host.get("Privileged") is not False or host.get("CapAdd") not in (None, [])
            or host.get("CapDrop") != ["ALL"]
            or host.get("SecurityOpt") not in (["no-new-privileges"], ["no-new-privileges:true"])
            or host.get("Tmpfs") != {"/tmp": "rw,noexec,nosuid,size=64m"}
            or host.get("PidMode") != "" or host.get("IpcMode") not in {"private", "none"}
            or host.get("UTSMode") != "" or host.get("Devices") not in (None, [])
            or host.get("DeviceRequests") not in (None, []) or host.get("DeviceCgroupRules") not in (None, [])
            or config.get("Entrypoint") not in (None, [])):
        return None
    env, argv = config.get("Env"), config.get("Cmd")
    if not isinstance(argv, list) or not isinstance(env, list) or not all(isinstance(entry, str) for entry in env):
        return None
    targets = []
    for mount in mounts:
        if (not isinstance(mount, dict) or mount.get("Type") != "bind" or type(mount.get("RW")) is not bool
                or not isinstance(mount.get("Destination"), str)):
            return None
        targets.append((mount["Destination"], not mount["RW"]))
    try:
        return RuntimeObservation(
            argv=tuple(argv), workdir=config.get("WorkingDir"), user=config.get("User"),
            mount_targets=tuple(sorted(targets)), env_digest=text_bundle_digest({"env": env}),
            runtime=host.get("Runtime"), nano_cpus=host.get("NanoCpus"), memory_bytes=host.get("Memory"),
            memory_swap_bytes=host.get("MemorySwap"), pids_limit=host.get("PidsLimit"),
        )
    except ValueError:
        return None


def _matches_bind_sources(mounts: object, expected: tuple[MountSpec, ...]) -> bool:
    if not isinstance(mounts, list) or len(mounts) != len(expected):
        return False
    wanted = {spec.container_path: (spec.host_path, not spec.read_only) for spec in expected}
    for mount in mounts:
        if not isinstance(mount, dict) or mount.get("Type") != "bind" or mount.get("Propagation") != "rprivate":
            return False
        target, writable = mount.get("Destination"), mount.get("RW")
        if (not isinstance(target, str) or type(writable) is not bool
                or wanted.pop(target, None) != (mount.get("Source"), writable)):
            return False
    return not wanted


def _int_or_none(value: object) -> int | None:
    if value is None:
        return None
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


_MEMORY_UNITS = {"b": 1 / (1024 * 1024), "kib": 1 / 1024, "mib": 1, "gib": 1024}


def _parse_mib(text: str) -> int | None:
    match = re.match(r"^\s*([0-9.]+)\s*([A-Za-z]+)\s*$", text or "")
    if match is None:
        return None
    value = float(match.group(1))
    unit = match.group(2).lower()
    factor = _MEMORY_UNITS.get(unit)
    if factor is None:
        return None
    return int(round(value * factor))


def _parse_stats(payload: dict[str, object], container_id: str) -> ResourceSample:
    cpu_percent = _parse_percent(str(payload.get("CPUPerc", "")))
    usage = str(payload.get("MemUsage", ""))
    used_text, _, limit_text = usage.partition("/")
    pids = _int_or_none(str(payload.get("PIDs", "")).strip() or None)
    now = datetime.now(UTC)
    return ResourceSample(
        container_id=str(payload.get("ID") or container_id),
        sampled_at=now,
        cpu_percent=cpu_percent,
        cpus_used=None if cpu_percent is None else round(cpu_percent / 100.0, 4),
        memory_used_mib=_parse_mib(used_text),
        memory_limit_mib=_parse_mib(limit_text),
        pids=pids,
        sampled_max=False,
    )


def _parse_percent(text: str) -> float | None:
    cleaned = (text or "").strip().rstrip("%")
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def ensure_docker_available(executor: ProcessExecutor) -> None:
    """构造前显式探测；CLI 缺失抛 ``NOT_INSTALLED`` 语义的错误，不假装可用。"""

    try:
        executor.resolve_executable("docker.info")
    except ToolNotInstalledError as exc:
        raise IsolationUnavailableError("docker CLI 不在 PATH 中") from exc


__all__ = [
    "DEFAULT_PREVIEW_BYTES",
    "HostSandboxController",
    "PULL_TIMEOUT_S",
    "ReclaimReport",
    "ResolvedImage",
    "STOP_GRACE_S",
    "ensure_docker_available",
]
