"""波形元数据；没有真实时间范围时保持未知，不从采样周期伪造时间。"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind


class WaveformRef(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    artifact: ArtifactRef
    format: Literal["vcd", "fst"]
    top_signals: tuple[str, ...] = Field(max_length=64)
    start_time_fs: int | None = Field(default=None, ge=0)
    end_time_fs: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def evidence(self) -> WaveformRef:
        if self.artifact.kind != ArtifactKind.WAVEFORM:
            raise ValueError("波形引用必须指向 WAVEFORM Artifact")
        if (self.start_time_fs is None) != (self.end_time_fs is None):
            raise ValueError("时间范围必须同时有值或同时未知")
        if self.start_time_fs is not None and self.end_time_fs < self.start_time_fs:
            raise ValueError("波形时间范围倒置")
        return self
