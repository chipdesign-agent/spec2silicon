# FIFO 确定性仿真入口（cocotb + Verilator）
#
# 用法（WSL 内）：
#   make -C examples/fifo              # 默认跑 rtl/fifo.sv
#   make -C examples/fifo RTL=bugs/bug_fwft_dout.sv   # 跑反向用例
#   make -C examples/fifo FIFO_SEED=1234              # 换随机种子
#   make -C examples/fifo WAVES=1                     # 额外生成 dump.vcd 波形
#   make -C examples/fifo trace                       # 生成 out/trace/<tag>/dump.fst
#   make -C examples/fifo verify                      # 仿真 + 解析 results.xml 给结论
#
# 规则：本 Makefile 不产出任何"PASS"结论；verify 只是把计数解析委托给
#       app/tools/eda/results_xml.py，结论仍由 results.xml 计数判定（红线 1）。

SIM ?= verilator
TOPLEVEL_LANG ?= verilog

ROOT := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
RTL ?= $(ROOT)/rtl/fifo.sv

# 相对路径按 examples/fifo 解析，便于 RTL=bugs/xxx.sv
ifeq ($(filter /%,$(RTL)),)
RTL := $(ROOT)/$(RTL)
endif

COCOTB_TOPLEVEL := fifo

# 测试模块与测试目录可被命令行覆盖（Phase 5.5：隐藏测试集 / 负例自带的错误测试台）：
#   make -C examples/fifo RTL=bugs/x.sv TEST_MODULE=fifo_hidden_test \
#        VERIF_DIR=$(pwd)/verification_hidden
# 默认仍是可见测试集；`verify` 目标不受影响。
TEST_MODULE ?= fifo_test
VERIF_DIR ?= $(ROOT)/verification
export COCOTB_TEST_MODULES := $(TEST_MODULE)
VERILOG_SOURCES := $(RTL)

# Verilator 需要 --timing 才能跑 cocotb 的时序触发
EXTRA_ARGS += --timing

# 波形：cocotb 下的 Verilator 用 VERILATOR_TRACE=1 打开 --trace，
# 波形文件是 Verilator 默认的 dump.vcd（落在 make 的工作目录，即本目录）。
WAVES ?= 0
ifneq ($(filter 1 yes YES true TRUE,$(WAVES)),)
VERILATOR_TRACE := 1
endif

TAG := $(basename $(notdir $(RTL)))
# 换测试模块（隐藏测试集 / 负例自带测试台）时，产物目录必须分开，
# 否则 results.xml 会互相覆盖、sim_build 会残留上一套测试的编译产物。
RESULTS_TAG := $(TAG)$(if $(filter-out fifo_test,$(TEST_MODULE)),__$(TEST_MODULE),)
# Phase 11 §11.2-1：FST 波形开关。正式运行器配方 app/tools/eda/simulation.mk 里
# 已有同样的 TRACE_FORMAT 分支，这里给样例 Makefile 补上独立入口，便于直接
# `make trace` 采集；与 WAVES=1 的 VCD 互不覆盖，产物落在 out/trace/<tag>/。
TRACE_FORMAT ?= none
TRACE_DIR := $(ROOT)/out/trace/$(RESULTS_TAG)
ifeq ($(TRACE_FORMAT),fst)
COMPILE_ARGS += --trace-fst --trace-structs
SIM_ARGS += --trace --trace-file=$(TRACE_DIR)/dump.fst
endif
# 编译缓存按实际执行环境分开，避免混用宿主/容器的 cocotb RPATH 和 EDA 前缀。
# Runner 显式传入有效模式；直接 make（包括 B.0）按 Docker 的运行时标记选择。
# EDA_ISOLATION 只是请求，不用于判断此 make 进程实际运行在哪一侧。
CDA_BUILD_ISOLATION ?= $(if $(wildcard /.dockerenv),docker,none)
ifeq ($(filter $(CDA_BUILD_ISOLATION),none docker),)
$(error CDA_BUILD_ISOLATION must be none or docker)
endif
SIM_BUILD ?= $(ROOT)/sim_build/$(CDA_BUILD_ISOLATION)/$(RESULTS_TAG)
COCOTB_RESULTS_FILE ?= $(ROOT)/out/$(RESULTS_TAG)/results.xml

# EDA 环境（verilator / cocotb / make）放在用户目录，避免依赖系统包
EDA_ENV ?= $(HOME)/.local/eda
export PATH := $(EDA_ENV)/bin:$(PATH)

# conda 环境里的 g++ 带 triplet 前缀；verilator 生成的 makefile 默认找 g++
ifneq ($(wildcard $(EDA_ENV)/bin/x86_64-conda-linux-gnu-g++),)
export CXX ?= $(EDA_ENV)/bin/x86_64-conda-linux-gnu-g++
endif

export PYTHONPATH := $(VERIF_DIR):$(abspath $(ROOT)/../..):$(PYTHONPATH)
export FIFO_SEED ?= 20261112
export FIFO_TRACE_FILE ?= $(SIM_BUILD)/op_trace.log

.PHONY: clean-results verify
clean-results:
	rm -rf "$(SIM_BUILD)" "$(dir $(COCOTB_RESULTS_FILE))" "$(ROOT)/dump.vcd"

# 需要一个装有项目依赖（pydantic）的 Python；优先级：
#   make verify PYTHON=/path/to/python  >  环境变量 CHIPDESIGN_PYTHON  >  python3
PYTHON ?= $(if $(CHIPDESIGN_PYTHON),$(CHIPDESIGN_PYTHON),python3)
EXPECTED_TESTS ?= 7

# 跑仿真再把 results.xml 交给项目的解析器：只在 tests 数一致且 failures=0 时退出 0。
verify: sim
	"$(PYTHON)" "$(ROOT)/../../scripts/check_results.py" \
		--results "$(COCOTB_RESULTS_FILE)" --expected-tests $(EXPECTED_TESTS)

# 覆盖率单独编译：不继承普通构建目录，也不覆盖历史报告。
ifeq ($(CDA_COVERAGE),1)
override SIM_BUILD := $(COVERAGE_RUN_DIR)/build
override COCOTB_RESULTS_FILE := $(COVERAGE_RUN_DIR)/results.xml
override FIFO_TRACE_FILE := $(COVERAGE_RUN_DIR)/op_trace.log
COMPILE_ARGS += --coverage-line --coverage-toggle
SIM_ARGS += +verilator+coverage+file+$(COVERAGE_RUN_DIR)/coverage.dat
endif

VERILATOR_COVERAGE ?= verilator_coverage
COVERAGE_RUN_DIR ?=
.PHONY: coverage coverage-verify
coverage:
	@test "$(SIM)" = verilator || { echo 'UNSUPPORTED: coverage requires verilator'; exit 2; }
	@set -eu; \
	mkdir -p "$(ROOT)/out/coverage/$(RESULTS_TAG)"; \
	run="$(COVERAGE_RUN_DIR)"; \
	if [ -z "$$run" ]; then run=$$(mktemp -d "$(ROOT)/out/coverage/$(RESULTS_TAG)/run-XXXXXX"); \
	else mkdir "$$run"; fi; \
	echo "COVERAGE_RUN_DIR=$$run"; \
	rc=0; $(MAKE) sim CDA_COVERAGE=1 COVERAGE_RUN_DIR="$$run" >"$$run/simulation.log" 2>&1 || rc=$$?; \
	cat "$$run/simulation.log"; printf '%s\n' "$$rc" >"$$run/simulation.exit"; \
	test -s "$$run/coverage.dat" || { echo 'COVERAGE_REPORT_MISSING: coverage.dat'; exit 2; }; \
	set -x; \
	verilator --version >"$$run/tool-version.txt"; \
	$(VERILATOR_COVERAGE) --annotate-min 1 --filter-type line --write-info "$$run/coverage.info" "$$run/coverage.dat"; \
	$(VERILATOR_COVERAGE) --annotate-min 1 --filter-type toggle --write-info "$$run/toggle.info" "$$run/coverage.dat"; \
	$(VERILATOR_COVERAGE) --annotate-min 1 --report summary "$$run/coverage.dat" >"$$run/summary.txt"; \
	cat "$$run/summary.txt"; \
	$(VERILATOR_COVERAGE) --filter-type line --annotate-all --annotate-points --annotate-min 1 \
		--annotate "$$run/annotated-line" "$$run/coverage.dat"; \
	$(VERILATOR_COVERAGE) --filter-type toggle --annotate-all --annotate-points --annotate-min 1 \
		--annotate "$$run/annotated-toggle" "$$run/coverage.dat"; \
	exit "$$rc"

# 覆盖率不是修复成功门槛；此目标只附加现有 results.xml 仿真计数校验。
coverage-verify:
	"$(PYTHON)" "$(ROOT)/../../scripts/run_coverage.py" --example-dir "$(ROOT)" \
		--rtl "$(RTL)" --testbench "$(VERIF_DIR)/$(TEST_MODULE).py" \
		--expected-tests "$(EXPECTED_TESTS)" --seed "$(FIFO_SEED)"

# Phase 11 §11.2-1：波形采集入口。只负责产出 dump.fst，不产出任何结论；
# 结果仍由 results.xml 判定（红线 1）。独立 SIM_BUILD/结果目录，不覆盖历史产物。
.PHONY: trace
trace:
	@set -eu; \
	mkdir -p "$(TRACE_DIR)"; \
	$(MAKE) --no-print-directory sim TRACE_FORMAT=fst \
		SIM_BUILD="$(TRACE_DIR)/build" \
		COCOTB_RESULTS_FILE="$(TRACE_DIR)/results.xml" \
		FIFO_TRACE_FILE="$(TRACE_DIR)/op_trace.log" \
		>"$(TRACE_DIR)/trace.log" 2>&1 || rc=$$?; rc=$${rc:-0}; \
	cat "$(TRACE_DIR)/trace.log"; \
	verilator --version >"$(TRACE_DIR)/tool-version.txt"; \
	printf '%s\n' "$$rc" >"$(TRACE_DIR)/trace.exit"; \
	test -s "$(TRACE_DIR)/dump.fst" || { echo 'WAVEFORM_MISSING: dump.fst'; exit 2; }; \
	ls -l "$(TRACE_DIR)/dump.fst"; \
	exit "$$rc"

# 默认目标必须是 cocotb 的 sim（否则 make 会先命中本文件里的 clean-results）
.DEFAULT_GOAL := sim

include $(shell cocotb-config --makefiles)/Makefile.sim
