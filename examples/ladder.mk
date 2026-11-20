# 新设计入口只委托正式运行器；不在 examples 下创建 build、结果或波形。
.DEFAULT_GOAL := help
.NOTPARALLEL:
.PHONY: help sim hidden coverage assertions formal
LADDER_ROOT := $(abspath $(dir $(lastword $(MAKEFILE_LIST)))/..)
PYTHON ?= python3
SEED ?= 20261112
REPEATS ?= 3
RTL ?= rtl/$(COCOTB_TOPLEVEL).sv
LADDER_ARGS = --design "$(COCOTB_TOPLEVEL)" --seed "$(SEED)" --repeats "$(REPEATS)" --jobs 1 --rtl "$(COCOTB_TOPLEVEL)=$(RTL)"

help:
	@$(info sim/hidden/coverage/assertions：scratch 隔离的串行回归，每 seed 至少重复三次；formal：登记的 golden BMC。)

sim:
	"$(PYTHON)" "$(LADDER_ROOT)/scripts/run_ladder.py" $(LADDER_ARGS) --test-id visible

hidden:
	"$(PYTHON)" "$(LADDER_ROOT)/scripts/run_ladder.py" $(LADDER_ARGS) --test-id hidden

coverage:
	"$(PYTHON)" "$(LADDER_ROOT)/scripts/run_ladder.py" $(LADDER_ARGS) --coverage

assertions:
	"$(PYTHON)" "$(LADDER_ROOT)/scripts/run_ladder.py" $(LADDER_ARGS) --assertions

formal:
	$(if $(filter rtl/$(COCOTB_TOPLEVEL).sv,$(RTL)),,$(error formal 不接受 RTL 覆盖，仅运行登记的 golden 任务))
	"$(PYTHON)" "$(LADDER_ROOT)/scratch/tools/formal.py" "$(COCOTB_TOPLEVEL)_bmc" --probe-first
