"""Cocotb 场景事件采集器；只记实际采样，不依据 XML PASS 生成命中。"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import uuid
from typing import Any

from app.verification.packages.scenes import SceneManifest, load_scene_manifest


class FunctionalCollector:
    def __init__(self, *, manifest: SceneManifest, manifest_checksum: str,
                 configuration: dict[str, Any], output: Path) -> None:
        if configuration.get("schema_version") != 1 or configuration.get("design") != manifest.design:
            raise ValueError("collector 执行配置与登记设计不一致")
        if configuration.get("verification_package") != manifest.verification_package:
            raise ValueError("collector 验证包身份不一致")
        if configuration.get("suite") != manifest.suite or configuration.get("visibility") != "visible":
            raise ValueError("公开 functional 报告只允许登记公开 suite 生成")
        parameters = configuration.get("parameters")
        if not isinstance(parameters, dict):
            raise ValueError("collector 缺少参数身份")
        manifest.check_parameters(parameters)
        if type(configuration.get("seed")) is not int or configuration["seed"] < 0:
            raise ValueError("collector 缺少确定种子")
        for value in (configuration.get("bundle_digest"), configuration.get("verification_digest"), manifest_checksum):
            if (not isinstance(value, str) or not value.startswith("sha256:") or len(value) != 71
                    or any(c not in "0123456789abcdef" for c in value[7:])):
                raise ValueError("collector 不能使用缺失、别名或不规范的证据身份")
        self.manifest = manifest
        self.output = output
        self._identity = {key: configuration[key] for key in (
            "design", "verification_package", "parameters", "suite", "seed",
            "bundle_digest", "verification_digest",
        )}
        self._checksum = manifest_checksum
        self._bins = dict.fromkeys(manifest.mandatory_bins, 0)
        self._cases: dict[str, dict[str, Any]] = {}
        self._events: list[dict[str, Any]] = []
        self._active: str | None = None

    @classmethod
    def from_environment(cls, design: str) -> FunctionalCollector:
        raw = os.environ.get("CDA_RUN_CONFIG")
        if not raw:
            raise ValueError("enhanced suite 缺少实际运行配置")
        config_path = Path(raw)
        if config_path.is_symlink() or config_path.stat().st_size > 256 * 1024:
            raise ValueError("collector 执行配置不可信")
        configuration = json.loads(config_path.read_bytes())
        root = Path(__file__).resolve().parents[3]
        if design not in ("fifo", "async_fifo", "apb", "axi_lite", "uart", "spi"):
            raise ValueError("collector 设计未登记")
        path = root / "examples" / design / "verification_packages/enhanced_v1/scenes.json"
        manifest = load_scene_manifest(path)
        return cls(manifest=manifest, manifest_checksum="sha256:" + hashlib.sha256(path.read_bytes()).hexdigest(),
                   configuration=configuration, output=config_path.parent / "functional_coverage.json")

    def begin(self, scene_id: str) -> None:
        scene = self.manifest.scene(scene_id)
        if scene_id in self._cases:
            raise ValueError("场景重复，不能覆盖先前失败或完成记录")
        if self._active is not None:
            self._cases[self._active]["completed"] = False
        self._active = scene_id
        self._cases[scene_id] = {"test": scene.test, "completed": False, "events": 0}
        self.flush()

    def observe(self, *, axes: dict[str, str], cycle: int, observed: dict[str, int]) -> None:
        if self._active is None or type(cycle) is not int or cycle < 0:
            raise ValueError("事件必须属于活动场景且含实际周期")
        if not observed or any(type(value) is not int for value in observed.values()):
            raise ValueError("事件必须含实际数字采样")
        if len(self._events) >= 65536:
            raise ValueError("collector 事件超过固定预算，不能截断并宣称完整")
        identifier = self.manifest.scene(self._active).bin_id(axes)
        self._bins[identifier] += 1
        self._cases[self._active]["events"] += 1
        self._events.append({"scene": self._active, "bin": identifier, "cycle": cycle,
                             "observed": dict(observed)})
        self.flush()

    def end(self) -> None:
        if self._active is None:
            raise ValueError("没有活动场景")
        self._cases[self._active]["completed"] = True
        self._active = None
        self.flush()

    def flush(self) -> None:
        complete = len(self._cases) == len(self.manifest.scenes) and all(
            case["completed"] and case["events"] > 0 for case in self._cases.values())
        payload = {"schema_version": 1, "specification_version": self.manifest.specification_version,
                   **self._identity, "scene_manifest_checksum": self._checksum,
                   "complete": complete, "bins": self._bins, "cases": self._cases,
                   "events": self._events}
        if self.output.is_symlink() or self.output.parent.is_symlink():
            raise ValueError("collector 输出不可为符号链接")
        temporary = self.output.with_name(f"functional_{uuid.uuid4().hex}.json")
        with temporary.open("x", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False, sort_keys=True)
        os.replace(temporary, self.output)


_collectors: dict[str, FunctionalCollector] = {}


def collector_for(design: str) -> FunctionalCollector:
    if design not in _collectors:
        _collectors[design] = FunctionalCollector.from_environment(design)
    return _collectors[design]
