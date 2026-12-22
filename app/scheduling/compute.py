"""Operator-owned compute bindings. A browser can read its own scope, never supply commands."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, TypeAdapter, ValidationError, model_validator

from app.errors import ConfigurationError
from app.sandbox.environment import ExecutionEnvironment, require_executable_environment
from app.security.scope import ResourceScope

Name = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,62}$")]
Scheduler = Literal["direct", "slurm", "lsf", "sge", "pbs"]
ComputeStage = Literal["lint", "simulation", "formal", "synthesis", "netlist"]
Portal = Literal["ETX", "NoMachine", "VNC"]


class ComputeView(BaseModel):
    environment_id: str
    name: str
    version: int
    runtime: str
    scheduler: Scheduler
    via_ssh: bool
    queue: str | None
    cpus: int
    memory_mib: int
    tools: list[str]
    license_feature: str | None
    status: str
    stages: tuple[ComputeStage, ...]
    wall_minutes: int
    desktop: Portal | None
    desktop_url: HttpUrl | None
    shared_storage: bool


class ComputeBinding(BaseModel):
    """One pre-authorized slot in the existing workspace queue, not an SSH credential."""
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)
    environment: ExecutionEnvironment
    scope: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,23}/[a-z0-9][a-z0-9_-]{0,23}/[a-z0-9][a-z0-9_-]{0,23}$")
    host_id: Name
    ssh_alias: Name | None = None
    scheduler: Scheduler = "direct"
    queue: Name | None = None
    license_feature: Name | None = None
    cpus: int = Field(ge=1, le=8)
    memory_mib: int = Field(ge=512, le=25088)
    wait_s: int = Field(default=120, ge=1, le=3600)
    wall_minutes: int = Field(default=150, ge=5, le=1440)
    stages: tuple[ComputeStage, ...] = Field(default=("lint", "simulation", "synthesis"), min_length=1, max_length=5)
    desktop: Portal | None = None
    desktop_url: HttpUrl | None = None
    mount_root: str | None = Field(default=None, pattern=r"^/[A-Za-z0-9._/-]+$", max_length=512)
    uid: int | None = Field(default=None, ge=1)
    gid: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def valid(self) -> ComputeBinding:
        if self.environment.runtime_type not in {"docker", "kubernetes"}:
            raise ValueError("Worker runtime must support managed execution")
        if (self.scheduler == "direct") != (self.queue is None):
            raise ValueError("A batch scheduler requires an explicit queue")
        if self.license_feature and self.scheduler != "slurm":
            raise ValueError("This binding only supports Slurm license reservations")
        if self.environment.runtime_type == "kubernetes" and self.scheduler != "direct":
            raise ValueError("Cannot wrap a Kubernetes allocation inside a batch allocation")
        if len(set(self.stages)) != len(self.stages):
            raise ValueError("Duplicate compute stage")
        if (self.desktop is None) != (self.desktop_url is None):
            raise ValueError("Desktop and portal must be configured together")
        url = self.desktop_url
        if url and (url.scheme != "https" or url.username or url.password or url.query or url.fragment):
            raise ValueError("Only credential-free HTTPS desktop portals are supported")
        if self.mount_root and (".." in Path(self.mount_root).parts or self.mount_root.startswith("//")):
            raise ValueError("Expected an absolute local mount point")
        return self

    def require_node(self) -> None:
        if self.uid is not None and (not hasattr(os, "geteuid") or os.geteuid() != self.uid):
            raise ConfigurationError("Worker UID mismatch")
        if self.gid is not None and (not hasattr(os, "getegid") or os.getegid() != self.gid):
            raise ConfigurationError("Worker GID mismatch")
        if self.mount_root:
            mount = Path(self.mount_root)
            if (mount.resolve() != mount or not mount.is_mount()
                    or not os.access(mount, os.R_OK | os.X_OK)):
                raise ConfigurationError("Shared storage is not mounted or accessible")

    @property
    def fingerprint(self) -> str:
        payload = self.model_dump(mode="json", exclude={"environment": {"created_at", "updated_at"}})
        return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    def require_ready(self) -> None:
        require_executable_environment(self.environment)

    def view(self) -> ComputeView:
        env = self.environment
        return ComputeView(
            environment_id=env.environment_id, name=env.name, version=env.version,
            runtime=env.runtime_type, scheduler=self.scheduler, via_ssh=self.ssh_alias is not None,
            queue=self.queue, cpus=self.cpus, memory_mib=self.memory_mib,
            tools=[f"{tool.name} {tool.version}" for tool in env.toolchain.tools],
            license_feature=self.license_feature, status="placeholder" if env.is_placeholder else env.status.value,
            stages=self.stages, wall_minutes=self.wall_minutes, desktop=self.desktop,
            desktop_url=self.desktop_url, shared_storage=self.mount_root is not None,
        )


def load_bindings(path: Path | None = None) -> tuple[ComputeBinding, ...]:
    if path is None:
        configured = os.environ.get("CDA_COMPUTE_FILE")
        if not configured:
            return ()
        path = Path(configured).expanduser()
    try:
        if not path.is_absolute() or not path.is_file() or path.stat().st_size > 1024 * 1024:
            raise ValueError("Invalid compute catalogue")
        items = TypeAdapter(list[ComputeBinding]).validate_json(path.read_bytes())
        if len(items) > 256 or len({item.environment.environment_id for item in items}) != len(items):
            raise ValueError("Too many or duplicate bindings")
        return tuple(items)
    except (OSError, ValidationError, ValueError):
        raise ConfigurationError("Invalid compute catalogue. Check CDA_COMPUTE_FILE.") from None


def compute_views(scope: ResourceScope) -> list[ComputeView]:
    return [item.view() for item in load_bindings() if item.scope == scope.scope_key]
