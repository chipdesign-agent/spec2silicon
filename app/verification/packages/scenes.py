"""登记场景矩阵与固定 functional bins；登记关系不代表执行、覆盖或证明。"""
from __future__ import annotations

from itertools import product
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from app.verification.packages.catalog import PRIVATE_SCENES, PUBLIC_SCENES, select_parameters


class MatrixModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Scene(MatrixModel):
    id: str = Field(pattern=r"^(data|boundary|timing|backpressure|configuration|reset)$")
    title: str = Field(min_length=1, max_length=160)
    requirements: tuple[str, ...] = Field(min_length=1)
    test: str = Field(pattern=r"^test_[a-z_]+$")
    bin_axes: dict[str, tuple[str, ...]] = Field(min_length=1, max_length=5)
    formal_properties: tuple[str, ...] = ()

    @model_validator(mode="after")
    def coherent(self) -> Self:
        import re

        if self.test != f"test_{self.id}":
            raise ValueError("场景与实际测试标识不一致")
        if len(set(self.requirements)) != len(self.requirements):
            raise ValueError("需求映射重复")
        if any(not re.fullmatch(r"(?:FR|CC)-[0-9]{3}", value) for value in self.requirements):
            raise ValueError("需求映射不是登记标识")
        for name, values in self.bin_axes.items():
            if not re.fullmatch(r"[a-z][a-z0-9_]*", name) or not values or len(values) != len(set(values)):
                raise ValueError("bin 维度为空、重复或不规范")
            if any(not re.fullmatch(r"[a-z0-9_]+", value) for value in values):
                raise ValueError("bin 值必须是不含分隔符的静态标识")
        if len(self.bin_ids) > 4096:
            raise ValueError("单场景 bins 超过固定预算")
        return self

    @property
    def bin_ids(self) -> tuple[str, ...]:
        names = tuple(sorted(self.bin_axes))
        return tuple(self.id + "/" + "/".join(f"{name}={value}" for name, value in zip(names, values, strict=False))
                     for values in product(*(self.bin_axes[name] for name in names)))

    def bin_id(self, values: dict[str, str]) -> str:
        if set(values) != set(self.bin_axes) or any(value not in self.bin_axes[key] for key, value in values.items()):
            raise ValueError("事件维度不属于固定 bins，不能缩小或扩张分母")
        return self.id + "/" + "/".join(f"{key}={values[key]}" for key in sorted(values))


class SceneManifest(MatrixModel):
    schema_version: Literal[1] = 1
    verification_package: Literal["enhanced-v1"] = "enhanced-v1"
    specification_version: Literal[2] = 2
    design: str
    parameter_values: dict[str, tuple[StrictInt, ...]]
    suite: str
    scenes: tuple[Scene, ...] = Field(min_length=6, max_length=6)
    private_ids: tuple[str, ...] = Field(min_length=3, max_length=3)

    @model_validator(mode="after")
    def coherent(self) -> Self:
        from app.verification.packages.catalog import PARAMETER_VALUES

        if self.design not in PARAMETER_VALUES or self.parameter_values != PARAMETER_VALUES[self.design]:
            raise ValueError("矩阵参数适用范围与登记不一致")
        if self.suite != f"{self.design}_enhanced_test":
            raise ValueError("场景矩阵必须绑定实际公开 suite")
        if tuple(scene.id for scene in self.scenes) != PUBLIC_SCENES or self.private_ids != PRIVATE_SCENES:
            raise ValueError("六组公开与三组不透明隐藏标识必须全部保留")
        return self

    @property
    def mandatory_bins(self) -> tuple[str, ...]:
        return tuple(value for scene in self.scenes for value in scene.bin_ids)

    def check_parameters(self, parameters: dict[str, int]) -> None:
        select_parameters(self.design, self.verification_package, parameters)

    def scene(self, scene_id: str) -> Scene:
        for scene in self.scenes:
            if scene.id == scene_id:
                return scene
        raise ValueError("未登记公开场景")


def load_scene_manifest(path: Path) -> SceneManifest:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 256 * 1024:
        raise ValueError("场景登记文件不存在、越限或为符号链接")
    return SceneManifest.model_validate_json(path.read_bytes())
