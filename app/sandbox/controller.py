"""Host Sandbox Controller（C 批）：唯一接触 Docker 的组件。

硬边界：

* 只通过白名单命令（``docker.*``）与 ``shell=False`` 的参数数组调用 Docker；
* 不接受调用方追加任意选项，``--network=none``、``--read-only``、``--cap-drop=ALL``、
  ``no-new-privileges``、tmpfs 与 pids 上限全部由本模块固定；
* **不使用** ``--rm``：先取日志/inspect/OOM 证据，再显式 ``docker rm``；
* 只有确认容器已退出才允许删除；停止先 TERM（``docker stop --time=10``），
  仍在运行才 KILL，并再次 inspect 确认；
* 恢复只处理带受管标签的容器；不执行全局 prune，不删除未知容器；
* 镜像按 digest 复现；拉取只有网络型故障允许一次有界重试。
"""

from __future__ import annotations

import json
import os
import re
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
from app.observability.logging import get_logger
from app.runtime.isolation import IMAGE_PATTERN
from app.runtime.process import ProcessExecutor, StreamResult
from app.sandbox.models import (
    DEFAULT_LOG_BUDGET_BYTES,
    LABEL_ATTEMPT,
    LABEL_FENCING,
    LABEL_JOB,
    LABEL_MANAGED,
    ContainerInspection,
    ContainerRef,
    ContainerSpec,
    ContainerState,
    LogChunk,
    ObservedResources,
    ResourceSample,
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


class HostSandboxController:
    def __init__(
        self,
        executor: ProcessExecutor,
        *,
        required_digest: str | None = None,
        log_budget_bytes: int = DEFAULT_LOG_BUDGET_BYTES,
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
        if self._required_digest is not None:
            if self._required_digest != image_id and not any(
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

    def inspect(self, ref: ContainerRef | str) -> ContainerInspection:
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
        if not isinstance(payload, list) or not payload:
            raise IsolationUnavailableError("docker inspect 未返回容器", container=target)
        return _parse_inspection(payload[0], target)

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
            except ChipDesignError:
                continue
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
            "docker.rm", positionals=(ref.container_id,), timeout_s=60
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
    )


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
    "ResolvedImage",
    "STOP_GRACE_S",
    "ensure_docker_available",
]
