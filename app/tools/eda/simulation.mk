# 正式运行器的固定配方：只能在独立工作区中使用，不读取样例的清理目标。
.DEFAULT_GOAL := sim
.NOTPARALLEL:
SIM ?= verilator
CDA_SIMULATOR_FAMILY ?= verilator
TOPLEVEL_LANG ?= verilog
# 阶段 E：仿真器配方由服务端按 profile 生成并写入工作区，只接受固定路径注入。
ifneq ($(strip $(CDA_PROFILE_MK)),)
-include $(CDA_PROFILE_MK)
endif
CDA_FILE_INDICES := 0 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31
CDA_BUNDLE_SOURCES := $(foreach i,$(CDA_FILE_INDICES),$(CDA_SOURCE_$(i)))
CDA_BUNDLE_INCLUDES := $(foreach i,$(CDA_FILE_INDICES),$(CDA_INCLUDE_$(i)))
ifneq ($(strip $(CDA_BUNDLE_SOURCES)),)
VERILOG_SOURCES := $(CDA_BUNDLE_SOURCES) $(ASSERTIONS)
COMPILE_ARGS += --relative-includes $(foreach d,$(CDA_BUNDLE_INCLUDES),-I$(d))
COMPILE_ARGS += $(foreach p,DATA_WIDTH DEPTH BIT_CYCLES,$(if $(CDA_PARAM_$(p)),-G$(p)=$(CDA_PARAM_$(p))))
else
VERILOG_SOURCES := $(RTL) $(ASSERTIONS)
endif
export CDA_RUN_CONFIG
export COCOTB_TEST_MODULES := $(TEST_MODULE)
export PYTHONPATH := $(VERIF_DIR):$(REPO_ROOT):$(PYTHONPATH)
export PYTHONDONTWRITEBYTECODE := 1
# conda 工具链的编译器带 triplet 前缀，cda-eda 镜像内没有 g++/gcc 别名（BLOCKER-006）。
# 先取 PATH 中的通用名，找不到再回退到 triplet 名，使宿主与容器共用同一配方。
CXX_FALLBACK := $(shell command -v g++ 2>/dev/null || command -v x86_64-conda-linux-gnu-g++ 2>/dev/null)
ifneq ($(strip $(CXX_FALLBACK)),)
CXX ?= $(CXX_FALLBACK)
export CXX
endif
CC_FALLBACK := $(shell command -v gcc 2>/dev/null || command -v x86_64-conda-linux-gnu-gcc 2>/dev/null)
ifneq ($(strip $(CC_FALLBACK)),)
CC ?= $(CC_FALLBACK)
export CC
endif
FIFO_SEED ?= 20261112
export FIFO_SEED
export CDA_SEED := $(FIFO_SEED)
export FIFO_TRACE_FILE := $(SIM_BUILD)/op_trace.log
export CDA_FAILURE_CONTEXT := $(CURDIR)/failure_context.json
# CycleBench 的周期轨迹与失败现场分文件、分契约（schema 2），同一次仿真互不覆盖。
export CDA_CYCLE_TRACE := $(CURDIR)/cycle_trace.json
export CDA_TEST_VISIBILITY
COCOTB_RESULTS_FILE := $(CURDIR)/results.xml
# Verilator 专属参数只属于 verilator 配方；其它仿真器由 profile.mk 提供。
ifeq ($(CDA_SIMULATOR_FAMILY),verilator)
EXTRA_ARGS += --timing
# HX24 trace-only runs retain the UNOPTFLAT diagnostics in the compiler log,
# while allowing Verilator to emit a model so the registered smoke test can
# determine whether the observed trace is usable. Other tops keep the default
# fatal-warning behavior.
ifeq ($(COCOTB_TOPLEVEL),aqx86_soc)
COMPILE_ARGS += -Wno-fatal
endif
endif
ifneq ($(strip $(ASSERTIONS)),)
COMPILE_ARGS += --assert
endif
ifeq ($(TRACE_FORMAT),vcd)
ifeq ($(CDA_SIMULATOR_FAMILY),verilator)
VERILATOR_TRACE := 1
SIM_ARGS += --trace-file=$(CURDIR)/dump.vcd
else ifeq ($(CDA_SIMULATOR_FAMILY),icarus)
WAVES := 1
else
$(error CDA_SIMULATOR_UNSUPPORTED_TRACE: $(CDA_SIMULATOR_FAMILY) 未声明 VCD 波形能力)
endif
endif
ifeq ($(TRACE_FORMAT),fst)
ifeq ($(CDA_SIMULATOR_FAMILY),verilator)
COMPILE_ARGS += --trace-fst --trace-structs
SIM_ARGS += --trace --trace-file=$(CURDIR)/dump.fst
else
$(error CDA_SIMULATOR_UNSUPPORTED_TRACE: $(CDA_SIMULATOR_FAMILY) 未声明 FST 波形能力)
endif
endif
ifeq ($(CDA_COVERAGE),1)
ifeq ($(CDA_SIMULATOR_FAMILY),verilator)
COMPILE_ARGS += --coverage-line --coverage-toggle
SIM_ARGS += +verilator+coverage+file+$(CURDIR)/coverage.dat
else
$(error CDA_SIMULATOR_UNSUPPORTED_COVERAGE: $(CDA_SIMULATOR_FAMILY) 未声明覆盖率能力)
endif
endif
include $(shell cocotb-config --makefiles)/Makefile.sim
