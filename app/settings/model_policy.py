"""由部署方审批的模型目标与项目出站策略；不含任何凭据。"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import ssl
from collections.abc import Mapping
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit, urlunsplit

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, ValidationError, field_validator

from app.errors import AccessDeniedError, ConfigurationError, InvalidRequestError
from app.security.llm_endpoint import EndpointPolicy

ProtocolName = Literal["openai", "anthropic", "gemini"]
SafeId = r"^[a-z0-9][a-z0-9._-]{0,63}$"


def canonical_base(url: str) -> str:
    try:
        endpoint = EndpointPolicy(allow_private=True).check_url(url)
        parts = urlsplit(url)
        if not re.fullmatch(r"(?:/[A-Za-z0-9._~+\-]+)*/?", parts.path) or any(
            segment in {".", ".."} for segment in parts.path.split("/")
        ):
            raise ValueError
        host = f"[{endpoint.host}]" if ":" in endpoint.host else endpoint.host.encode("idna").decode("ascii")
        port = "" if endpoint.port == (443 if endpoint.scheme == "https" else 80) else f":{endpoint.port}"
        return urlunsplit((endpoint.scheme, host + port, parts.path.rstrip("/"), "", ""))
    except (AccessDeniedError, ValueError):
        raise InvalidRequestError("模型目标地址非法") from None
    except Exception as exc:
        from app.errors import EndpointDeniedError
        if isinstance(exc, EndpointDeniedError):
            raise InvalidRequestError("模型目标地址非法") from None
        raise


class ModelTarget(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    target_id: str = Field(pattern=SafeId)
    base_url: str = Field(max_length=2048)
    protocol: ProtocolName
    models: tuple[str, ...] = Field(default=(), max_length=100)
    model_prefixes: tuple[str, ...] = Field(default=(), max_length=20)
    private_cidrs: tuple[str, ...] = Field(default=(), max_length=16)
    ca_bundle: str | None = Field(default=None, repr=False)
    discover_models: bool = True
    _ca_digest: str | None = PrivateAttr(default=None)

    @field_validator("base_url")
    @classmethod
    def normalize_url(cls, value: str) -> str:
        return canonical_base(value)

    def require_model(self, model: str) -> None:
        # OpenAI 兼容服务可用 namespaced 模型名；只有 Gemini 名字进入 URL 路径。
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@+\-]{0,199}", model):
            raise InvalidRequestError("模型标识格式非法")
        if self.protocol == "gemini" and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._\-]{0,199}", model):
            raise InvalidRequestError("Gemini 模型标识格式非法")
        if model not in self.models and not any(model.startswith(prefix) for prefix in self.model_prefixes if prefix):
            raise AccessDeniedError("模型不在部署批准范围")

    @property
    def digest(self) -> str:
        fields = self.model_dump(mode="json", exclude={"ca_bundle"})
        fields["ca_digest"] = self._ca_digest
        return hashlib.sha256(json.dumps(fields, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    def public(self) -> dict:
        return self.model_dump(include={"target_id", "protocol", "models", "model_prefixes", "discover_models"})


class ProjectModelPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    personal_targets: frozenset[str] = frozenset()
    organization_providers: frozenset[str] = frozenset()
    service_subjects: frozenset[str] = frozenset()
    data_categories: frozenset[Literal["design", "reports"]] = frozenset()


class ModelCatalog:
    def __init__(self, targets: list[ModelTarget], projects: dict[str, ProjectModelPolicy], *, test_loopback: bool = False) -> None:
        self.targets: dict[str, ModelTarget] = {}
        self.projects = dict(projects)
        self._tls: dict[str, ssl.SSLContext] = {}
        self._networks: dict[str, tuple] = {}
        self.test_loopback = test_loopback
        for candidate in targets:
            target = candidate.model_copy()
            endpoint = EndpointPolicy(allow_private=True).check_url(target.base_url)
            try:
                loopback = ipaddress.ip_address(endpoint.host).is_loopback
            except ValueError:
                loopback = endpoint.host == "localhost" or endpoint.host.endswith(".localhost")
            if not test_loopback and (endpoint.scheme != "https" or loopback):
                raise ConfigurationError("批准的生产模型必须使用非回环 HTTPS 端点")
            if target.target_id in self.targets or not (target.models or target.model_prefixes):
                raise ConfigurationError("模型目标 ID 重复或未声明允许的模型")
            ca_data = Path(target.ca_bundle).read_bytes() if target.ca_bundle else None
            target._ca_digest = hashlib.sha256(ca_data).hexdigest() if ca_data is not None else None
            self.targets[target.target_id] = target
            self._networks[target.target_id] = tuple(ipaddress.ip_network(net) for net in target.private_cidrs)
            self._tls[target.target_id] = ssl.create_default_context(cadata=ca_data.decode("ascii") if ca_data is not None else None)
        for policy in projects.values():
            if not policy.personal_targets <= self.targets.keys():
                raise ConfigurationError("项目模型策略引用未知个人目标")

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> ModelCatalog:
        path = env.get("CDA_MODEL_POLICY_FILE", "").strip()
        if not path:
            return cls([], {})
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            if not isinstance(data, dict) or data.keys() - {"targets", "projects"}:
                raise ValueError
            targets = [ModelTarget.model_validate(row) for row in data.get("targets", [])]
            projects = {key: ProjectModelPolicy.model_validate(value) for key, value in data.get("projects", {}).items()}
            return cls(targets, projects)
        except (OSError, TypeError, AttributeError, ValueError, ValidationError, InvalidRequestError):
            raise ConfigurationError("部署模型审批文件不可读或格式非法") from None

    def get(self, target_id: str) -> ModelTarget:
        target = self.targets.get(target_id)
        if target is None:
            raise AccessDeniedError("模型目标未经部署批准")
        return target

    def match(self, base_url: str, protocol: str | None = None) -> ModelTarget:
        base = canonical_base(base_url)
        matches = [target for target in self.targets.values()
                   if target.base_url == base and (protocol is None or protocol == target.protocol)]
        if len(matches) != 1:
            raise InvalidRequestError("模型端点必须唯一匹配批准目录")
        return matches[0]

    def network(self, target: ModelTarget) -> tuple[EndpointPolicy, ssl.SSLContext, tuple]:
        return (EndpointPolicy(allow_private=bool(target.private_cidrs), allowed_hosts=(urlsplit(target.base_url).hostname or "",)),
                self._tls[target.target_id], self._networks[target.target_id])
