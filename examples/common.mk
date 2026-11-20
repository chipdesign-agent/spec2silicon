# 最小设计集共享构建规则（Phase 8b）。
#
# 每个 examples/<design>/Makefile 先设置下列变量，再 include 本文件：
#   ROOT                —— 设计目录的绝对路径
#   COCOTB_TOPLEVEL     —— 顶层模块名
#   DEFAULT_TEST_MODULE —— 默认（可见）测试模块名
#   RTL / TEST_MODULE / VERIF_DIR / EXPECTED_TESTS（可选覆盖）
#
# 与 examples/fifo/Makefile 保持同一套语义（那份文件已冻结，不在此改动）：
#   * 结论只来自 results.xml 计数，本文件不产出任何 "PASS" 字样（红线 1）；
#   * 产物按 CDA_BUILD_ISOLATION 分目录：sim_build/{none,docker}/<tag>；
#   * coverage 目标单独编译，写入调用方给定的 COVERAGE_RUN_DIR。
#
# 用法（WSL 内）：
#   make -C examples/counter                     # 可见测试
#   make -C examples/counter verify              # 仿真 + results.xml 计数校验
#   make -C examples/counter RTL=mutant.sv       # 跑突变体（tag 随文件名变化）
#   make -C examples/counter TEST_MODULE=counter_hidden_test \
#        VERIF_DIR=$(pwd)/examples/counter/verification_hidden

SIM ?= verilator
TOPLEVEL_LANG ?= verilog

ifeq ($(strip $(ROOT)),)
$(error 设计 Makefile 必须在本文件之前设置 ROOT)
endif
ifeq ($(strip $(COCOTB_TOPLEVEL)),)
$(error 设计 Makefile 必须设置 COCOTB_TOPLEVEL)
endif
ifeq ($(strip $(DEFAULT_TEST_MODULE)),)
$(error 设计 Makefile 必须设置 DEFAULT_TEST_MODULE)
endif

TEST_MODULE ?= $(DEFAULT_TEST_MODULE)
VERIF_DIR ?= $(ROOT)/verification
RTL ?= $(ROOT)/rtl/$(COCOTB_TOPLEVEL).sv

# 相对路径按设计目录解析，便于 RTL=bugs/xxx.sv
ifeq ($(filter /%,$(RTL)),)
RTL := $(ROOT)/$(RTL)
endif

EXPECTED_TESTS ?= 1
export COCOTB_TEST_MODULES := $(TEST_MODULE)
VERILOG_SOURCES := $(RTL)

# Verilator 需要 --timing 才能跑 cocotb 的时序触发
EXTRA_ARGS += --timing

# 波形：Verilator 默认 dump.vcd，落在 make 工作目录（即设计目录）
WAVES ?= 0
ifneq ($(filter 1 yes YES true TRUE,$(WAVES)),)
VERILATOR_TRACE := 1
endif

TAG := $(basename $(notdir $(RTL)))
# 换测试模块（隐藏测试集 / 突变体回归）时产物目录必须分开，
# 否则 results.xml 会互相覆盖、sim_build 会残留上一套测试的编译产物。
RESULTS_TAG := $(TAG)$(if $(filter-out $(DEFAULT_TEST_MODULE),$(TEST_MODULE)),__$(TEST_MODULE),)
# 编译缓存按实际执行环境分开，避免混用宿主/容器的 cocotb RPATH 和 EDA 前缀。
CDA_BUILD_ISOLATION ?= $(if $(wildcard /.dockerenv),docker,none)
ifeq ($(filter $(CDA_BUILD_ISOLATION),none docker),)
$(error CDA_BUILD_ISOLATION must be none or docker)
endif
SIM_BUILD ?= $(ROOT)/sim_build/$(CDA_BUILD_ISOLATION)/$(RESULTS_TAG)
COCOTB_RESULTS_FILE ?= $(ROOT)/out/$(RESULTS_TAG)/results.xml

# EDA 环境（verilator / cocotb / make）放在用户目录，避免依赖系统包
EDA_ENV ?= $(HOME)/.local/eda
export PATH := $(EDA_ENV)/bin:$(PATH)
ifneq ($(wildcard $(EDA_ENV)/bin/x86_64-conda-linux-gnu-g++),)
export CXX ?= $(EDA_ENV)/bin/x86_64-conda-linux-gnu-g++
endif

# 仓库根：默认按 examples/<design> 的层级推导，**可被调用方覆盖**。
# 为什么必须可覆盖：bench 的暂存工程（out/e1/staged/<design>/<sample>）与任何被搬走的
# 工作副本都不在这一层，`$(ROOT)/../..` 会静默解析成不存在的目录，PYTHONPATH 与
# verify/coverage-verify 里的脚本路径全部错位（不报错，只是找不到模块/脚本）。
# 暂存 Makefile 在 include 本文件前已经显式给出 REPO_ROOT，这里的 ?= 不会覆盖它。
REPO_ROOT ?= $(abspath $(ROOT)/../..)

export PYTHONPATH := $(VERIF_DIR):$(REPO_ROOT):$(PYTHONPATH)
export FIFO_SEED ?= 20261112
export FIFO_TRACE_FILE ?= $(SIM_BUILD)/op_trace.log

# 需要一个装有项目依赖（pydantic）的 Python；优先级：
#   make verify PYTHON=/path/to/python  >  环境变量 CHIPDESIGN_PYTHON  >  python3
PYTHON ?= $(if $(CHIPDESIGN_PYTHON),$(CHIPDESIGN_PYTHON),python3)

.PHONY: clean-results verify coverage coverage-verify
clean-results:
	rm -rf "$(SIM_BUILD)" "$(dir $(COCOTB_RESULTS_FILE))" "$(ROOT)/dump.vcd"

# 跑仿真再把 results.xml 交给项目的解析器：只在 tests 数一致且 failures=0 时退出 0。
verify: sim
	"$(PYTHON)" "$(REPO_ROOT)/scripts/check_results.py" \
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
	"$(PYTHON)" "$(REPO_ROOT)/scripts/run_coverage.py" --example-dir "$(ROOT)" \
		--rtl "$(RTL)" --testbench "$(VERIF_DIR)/$(TEST_MODULE).py" \
		--expected-tests "$(EXPECTED_TESTS)" --seed "$(FIFO_SEED)"

# 默认目标必须是 cocotb 的 sim（否则 make 会先命中本文件里的 clean-results）
.DEFAULT_GOAL := sim

include $(shell cocotb-config --makefiles)/Makefile.sim
