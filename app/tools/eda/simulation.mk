# 正式运行器的固定配方：只能在独立工作区中使用，不读取样例的清理目标。
.DEFAULT_GOAL := sim
.NOTPARALLEL:
SIM := verilator
TOPLEVEL_LANG := verilog
VERILOG_SOURCES := $(RTL) $(ASSERTIONS)
export COCOTB_TEST_MODULES := $(TEST_MODULE)
export PYTHONPATH := $(VERIF_DIR):$(REPO_ROOT):$(PYTHONPATH)
export PYTHONDONTWRITEBYTECODE := 1
FIFO_SEED ?= 20261112
export FIFO_SEED
export CDA_SEED := $(FIFO_SEED)
export FIFO_TRACE_FILE := $(SIM_BUILD)/op_trace.log
export CDA_FAILURE_CONTEXT := $(CURDIR)/failure_context.json
export CDA_TEST_VISIBILITY
COCOTB_RESULTS_FILE := $(CURDIR)/results.xml
EXTRA_ARGS += --timing
ifneq ($(strip $(ASSERTIONS)),)
COMPILE_ARGS += --assert
endif
ifeq ($(TRACE_FORMAT),vcd)
VERILATOR_TRACE := 1
SIM_ARGS += --trace-file=$(CURDIR)/dump.vcd
endif
ifeq ($(TRACE_FORMAT),fst)
COMPILE_ARGS += --trace-fst --trace-structs
SIM_ARGS += --trace --trace-file=$(CURDIR)/dump.fst
endif
ifeq ($(CDA_COVERAGE),1)
COMPILE_ARGS += --coverage-line --coverage-toggle
SIM_ARGS += +verilator+coverage+file+$(CURDIR)/coverage.dat
endif
include $(shell cocotb-config --makefiles)/Makefile.sim
