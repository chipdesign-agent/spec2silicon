"""内部模型 → 对外字段的独立映射层（阶段 5）。

接口层不再直接序列化内部 dataclass / 数据表字段：所有对外响应都由这里的
``public_*`` 函数产出。这样阶段 4 的「两张运行表合并」只需要改这里的映射，
不动路由、不改前端契约。

三条固定规则：

* **白名单**：只挑对外确有意义的字段，内部字段（路径、端点、库名、桶名、
  引擎版本、引用校验和）默认不出现；
* **位置类信息统一清掉**：借助 :func:`app.security.redaction.redact_locations`，
  连报告正文里的绝对路径与连接串也不回显；但 ``sha256:...`` 这类**内容摘要**保留，
  它是运行证据的身份，前端用它校验证据一致性；
* **旧记录不补值**：缺失的字段返回 ``None``/不输出，绝不拿当前全局配置冒充。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from app.security.redaction import redact_locations, redact_text
from app.verification.registry import design_display_metadata

#: 运行环境记录里允许对外的字段（写入方是服务端，读取时仍按类型白名单收敛）。
_ENVIRONMENT_TEXT_FIELDS = (
    "resource_profile",
    "location",
    "simulator",
    "simulator_version",
    "simulator_profile",
    "execution_target",
    "eda_backend",
    "image",
    "image_tag",
)
_ENVIRONMENT_NUMBER_FIELDS = (
    "cpus", "memory_mib", "pids_limit", "timeout_s", "simulator_profile_version"
)

#: 报告里属于服务器实现细节、对外一律不出现的键。
_REPORT_DROP_KEYS = frozenset({"dependency_manifest", "request", "environment", "spec_path"})

#: 形如 ArtifactRef 的字典：命中即降级成摘要（去掉 uri / checksum）。
_REF_MARKERS = ("run_id", "name", "version")


def _text(value: object, limit: int = 400) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = redact_locations(value.strip())
    if not cleaned:
        return None
    return cleaned[:limit]


def _number(value: object) -> int | float | str | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str) and value.strip():
        return redact_locations(value.strip())
    return None


def _is_artifact_ref(value: Mapping[str, Any]) -> bool:
    return (
        all(marker in value for marker in _REF_MARKERS)
        and "checksum" in value
        and isinstance(value.get("checksum"), str)
    )


def public_artifact(ref: object) -> dict[str, Any]:
    """Artifact 摘要视图：不含 ``uri`` 与 ``checksum``（契约端点另行保留）。"""

    get = ref.get if isinstance(ref, Mapping) else (lambda key, default=None: getattr(ref, key, default))
    payload: dict[str, Any] = {
        "name": str(get("name") or ""),
        "version": int(get("version") or 0),
        "filename": str(get("filename") or ""),
        "size_bytes": int(get("size_bytes") or 0),
        "media_type": str(get("media_type") or ""),
    }
    kind = get("kind")
    if kind is not None:
        payload["kind"] = getattr(kind, "value", kind)
    return payload


def public_artifacts(refs: Iterable[object]) -> list[dict[str, Any]]:
    return [public_artifact(ref) for ref in refs]


def public_isolation(payload: Mapping[str, Any] | None) -> dict[str, Any]:
    """隔离描述的安全投影：去掉挂载绝对路径与 Docker 引擎版本/明细。"""

    if not isinstance(payload, Mapping) or not payload:
        return {}
    limits = payload.get("limits") if isinstance(payload.get("limits"), Mapping) else {}
    resources = payload.get("resources") if isinstance(payload.get("resources"), Mapping) else {}
    docker = payload.get("docker") if isinstance(payload.get("docker"), Mapping) else None
    effective = payload.get("effective")
    result: dict[str, Any] = {
        "requested": payload.get("requested"),
        "effective": effective,
        "sandboxed": effective == "docker",
        "unsafe": bool(payload.get("unsafe")),
        "image": _text(payload.get("image")),
        "location": "builtin-sandbox" if effective == "docker" else "host-restricted",
        "reason": redact_text(str(payload.get("reason") or "")),
    }
    safe_limits = {
        key: _number(limits.get(key)) for key in ("cpus", "memory", "pids_limit")
    }
    if any(value is not None for value in safe_limits.values()):
        result["limits"] = safe_limits
    safe_resources = {
        key: _number(resources.get(key)) for key in ("memory_mib", "timeout_s")
    }
    profile = _text(resources.get("profile"))
    if profile:
        safe_resources["profile"] = profile
    clamped = resources.get("clamped_by")
    if isinstance(clamped, (list, tuple)) and clamped:
        safe_resources["clamped_by"] = [str(item) for item in clamped]
    if any(value is not None for value in safe_resources.values()):
        result["resources"] = safe_resources
    if docker is not None:
        # 只保留可用性结论：版本号与主机信息属于服务器指纹。
        result["docker"] = {"status": docker.get("status")}
    return result


def public_environment(payload: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """本次运行**实际生效**的执行环境；旧记录缺失时返回 ``None``（不补全局值）。"""

    if not isinstance(payload, Mapping) or not payload:
        return None
    result: dict[str, Any] = {}
    for key, allowed in (("backend_type", {"builtin", "external"}),
                         ("trust_level", {"untrusted", "registered", "trusted"})):
        value = payload.get(key)
        if isinstance(value, str) and value in allowed:
            result[key] = value
    for key in _ENVIRONMENT_TEXT_FIELDS:
        cleaned = _text(payload.get(key))
        if cleaned is not None:
            result[key] = cleaned
    for key in _ENVIRONMENT_NUMBER_FIELDS:
        value = _number(payload.get(key))
        if value is not None:
            result[key] = value
    clamped = payload.get("clamped_by")
    if isinstance(clamped, (list, tuple)) and clamped:
        result["clamped_by"] = [str(item) for item in clamped]
    return result or None


def public_errors(errors: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """错误摘要：保留 code/message 结构，抹掉 context 里的内部细节。"""

    cleaned: list[dict[str, Any]] = []
    for item in errors:
        if not isinstance(item, Mapping):
            continue
        entry: dict[str, Any] = {"code": str(item.get("code") or "UNKNOWN")}
        message = item.get("message")
        entry["message"] = redact_text(str(message)) if message else ""
        context = item.get("context")
        if isinstance(context, Mapping):
            entry["context"] = _scrub(context)
        cleaned.append(entry)
    return cleaned


def public_failure_reason(errors: Sequence[Mapping[str, Any]]) -> str | None:
    """只从记录提取一句失败摘要，隐藏验证错误只公开失败事实。"""
    valid = [item for item in errors if isinstance(item, Mapping)]
    for original, item in zip(valid, public_errors(valid), strict=True):
        context = original.get("context")
        private = isinstance(context, Mapping) and context.get("visibility") == "hidden"
        message = item.get("message")
        if not message:
            continue
        if private or any(word in str(message).lower() for word in ("hidden", "private", "隐藏")):
            return "Hidden verification failed; details are private."
        return " ".join(str(message).split())[:240]
    return None


def public_history(history: Sequence[str]) -> list[str]:
    return [redact_text(str(item)) for item in history]


def _scrub(value: Any) -> Any:
    """递归清洗：ArtifactRef → 摘要，字符串 → 去位置信息，容器保持形状。"""

    if isinstance(value, Mapping):
        if _is_artifact_ref(value):
            summary = public_artifact(value)
            return {"name": summary["name"], "version": summary["version"], "kind": summary.get("kind")}
        return {
            str(key): _scrub(item)
            for key, item in value.items()
            if str(key) not in _REPORT_DROP_KEYS
        }
    if isinstance(value, (list, tuple)):
        return [_scrub(item) for item in value]
    if isinstance(value, str):
        return redact_locations(value)
    return value


def public_report(report: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """报告正文的安全投影。

    保留内容摘要（证据身份），去掉内部引用原件与位置信息：
    ``dependency_manifest`` / ``request`` 这类纯 ArtifactRef 字段整块移除，
    其余位置上的 ArtifactRef 降级成 ``{name, version, kind}``。
    """

    if not isinstance(report, Mapping):
        return None
    projected = _scrub(report)
    identity = projected.get("verification_identity")
    if isinstance(identity, Mapping) and "source" in identity:
        projected["verification_identity"] = {
            key: item for key, item in identity.items() if key != "source"
        }
    return projected


def public_state(
    describe: Mapping[str, Any] | None,
    *,
    schema_version: int,
    cors_origins: Sequence[str] = (),
) -> dict[str, Any]:
    """``/health.state``：只回答"哪个后端、哪个 schema、跨域是否开启"。"""

    source = describe if isinstance(describe, Mapping) else {}
    state: dict[str, Any] = {
        "backend": str(source.get("backend") or "unknown"),
        "schema_version": int(schema_version),
        "cors_origins": list(cors_origins),
    }
    profile = _text(source.get("profile"))
    if profile:
        state["profile"] = profile
    return state


def public_storage_health(payload: Mapping[str, Any] | None) -> dict[str, Any]:
    """存储构成 + 探测结论：不含地址、库名、桶名与错误原文。"""

    source = payload if isinstance(payload, Mapping) else {}
    minio = source.get("minio") if isinstance(source.get("minio"), Mapping) else None
    mysql = source.get("mysql") if isinstance(source.get("mysql"), Mapping) else None
    result: dict[str, Any] = {
        "mode": "remote" if source.get("configured") else "local",
        "backend": source.get("backend") or "local",
        "byte_authority": source.get("byte_authority") or "local",
        "meta_authority": source.get("meta_authority") or "meta.json",
        "local_role": source.get("local_role") or "authority",
        "probe_ok": "probe_error" not in source,
    }
    if minio is not None:
        result["minio"] = {
            "available": bool(minio.get("available")),
            "secure": bool(minio.get("secure")),
        }
    if mysql is not None:
        result["mysql"] = {
            "available": bool(mysql.get("available")),
            "table_exists": bool(mysql.get("table_exists")),
        }
    return result


def public_design(profile: object) -> dict[str, Any]:
    """设计登记信息的安全投影：不暴露服务器侧文件路径与配置指纹。"""

    visible = getattr(profile, "visible", None)
    hidden = getattr(profile, "hidden", None)
    formal = getattr(profile, "formal_tasks", ())
    suites = getattr(profile, "additional_suites", ())
    metadata = {key: _text(value) for key, value in
                design_display_metadata(str(getattr(profile, "design", ""))).items()}
    return {
        **metadata,
        "assets": [
            {"label": label, "kind": kind}
            for label, kind, present in (
                ("Specification", "specification", getattr(profile, "spec_path", None)),
                ("Registered RTL", "rtl", getattr(profile, "golden_rtl", None)),
                ("Public verification", "testbench", visible),
                ("Assertions", "assertions", getattr(profile, "assertions", None)),
                ("Formal configuration", "formal", formal),
            ) if present
        ],
        "design": getattr(profile, "design", ""),
        "top": getattr(profile, "top", ""),
        "level": getattr(profile, "level", "L0"),
        "ports": [
            {"name": port.name, "direction": port.direction, "width": port.width}
            for port in getattr(profile, "ports", ())
        ],
        "parameters": [
            {"name": item.name, "value": item.value}
            for item in getattr(profile, "parameters", ())
        ],
        "clocks": [
            {
                "name": item.name,
                "clock": item.clock,
                "edge": item.edge,
                "reset": item.reset,
                "reset_active": item.reset_active,
                "reset_timing": item.reset_timing,
            }
            for item in getattr(profile, "clocks", ())
        ],
        "visible_tests": int(getattr(visible, "expected_tests", 0)),
        "hidden_tests": int(getattr(hidden, "expected_tests", 0)),
        "formal_tasks": [
            {"name": task.name, "mode": task.mode, "depth": task.depth} for task in formal
        ],
        "verification_package": getattr(profile, "verification_package", "legacy"),
        "visible_suites": [
            {"module": suite.module, "visibility": suite.visibility,
             "expected_tests": int(suite.expected_tests)}
            for suite in (visible, *suites)
            if suite is not None
        ],
        "hidden_suite_present": hidden is not None,
        "scene_matrix_present": getattr(profile, "scene_manifest", None) is not None,
    }


__all__ = [
    "public_artifact",
    "public_artifacts",
    "public_design",
    "public_environment",
    "public_errors",
    "public_failure_reason",
    "public_history",
    "public_isolation",
    "public_report",
    "public_state",
    "public_storage_health",
]
