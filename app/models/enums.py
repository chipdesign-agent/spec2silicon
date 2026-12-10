"""状态枚举集中定义，避免模型之间循环引用。"""

from __future__ import annotations

from enum import Enum, IntEnum


class Phase(IntEnum):
    """与 AGENTS.md 的分阶段执行约定一一对应。"""

    PHASE_0 = 0
    PHASE_1 = 1
    PHASE_2 = 2
    PHASE_3 = 3
    PHASE_4 = 4
    PHASE_5 = 5
    PHASE_6 = 6
    PHASE_7 = 7
    PHASE_8 = 8
    PHASE_9 = 9
    PHASE_10 = 10
    PHASE_11 = 11
    PHASE_12 = 12


class ToolStatus(str, Enum):
    """工具可用性。红线 2：只允许以下明确取值，不允许"大概可用"。"""

    OK = "OK"
    NOT_INSTALLED = "NOT_INSTALLED"
    LICENSE_UNAVAILABLE = "LICENSE_UNAVAILABLE"
    UNSUPPORTED = "UNSUPPORTED"
    ERROR = "ERROR"

    @property
    def is_usable(self) -> bool:
        return self is ToolStatus.OK


class RunStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    PASSED = "PASSED"
    FAILED = "FAILED"
    BLOCKED = "BLOCKED"
    NOT_INSTALLED = "NOT_INSTALLED"


class Verdict(str, Enum):
    """单一检查项的三态结论。"""

    PASS = "PASS"
    FAIL = "FAIL"
    UNKNOWN = "UNKNOWN"


class FailureKind(str, Enum):
    """失败分类，供 Debug 子图路由。Phase 11 会把 SVA 失败也映射到同一枚举。"""

    COMPILE_ERROR = "COMPILE_ERROR"
    SIMULATION_MISMATCH = "SIMULATION_MISMATCH"
    ASSERTION = "ASSERTION"
    TIMEOUT = "TIMEOUT"
    COVERAGE_GAP = "COVERAGE_GAP"
    TOOL_ERROR = "TOOL_ERROR"
    SPEC_ERROR = "SPEC_ERROR"


class ArtifactKind(str, Enum):
    SPEC = "SPEC"
    RTL = "RTL"
    ARCHIVE = "ARCHIVE"
    GENERATION_MAP = "GENERATION_MAP"
    TESTBENCH = "TESTBENCH"
    REFERENCE_MODEL = "REFERENCE_MODEL"
    RESULTS_XML = "RESULTS_XML"
    LOG = "LOG"
    WAVEFORM = "WAVEFORM"
    COVERAGE = "COVERAGE"
    FORMAL = "FORMAL"
    BACKEND = "BACKEND"
    MUTATION = "MUTATION"
    REPORT = "REPORT"
    ENVIRONMENT = "ENVIRONMENT"
    # Phase G: Implementation Flow 产物
    NETLIST = "NETLIST"
    TIMING = "TIMING"
    PLACEMENT = "PLACEMENT"
    ROUTING = "ROUTING"
    BITSTREAM = "BITSTREAM"
    GDS = "GDS"
    DEF = "DEF"
    SPEF = "SPEF"
    DRC = "DRC"
    LVS = "LVS"
    PPA = "PPA"


class LLMMode(str, Enum):
    LIVE = "live"
    RECORD = "record"
    REPLAY = "replay"


class LLMConfigStatus(str, Enum):
    """LLM 配置探测结论。缺配置只能是 NOT_CONFIGURED，不允许"降级后照常跑"。"""

    OK = "OK"
    NOT_CONFIGURED = "NOT_CONFIGURED"


class IsolationMode(str, Enum):
    DOCKER = "docker"
    NONE = "none"
