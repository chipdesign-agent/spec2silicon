# shiftreg 设计入口（cocotb + Verilator）
#
#   make -C examples/shiftreg                  # 可见测试
#   make -C examples/shiftreg verify           # 仿真 + results.xml 计数校验
#   make -C examples/shiftreg TEST_MODULE=shiftreg_hidden_test \
#        VERIF_DIR=$(pwd)/examples/shiftreg/verification_hidden
#
# 共享逻辑见 examples/common.mk；本文件不产出任何结论。

SIM ?= verilator
TOPLEVEL_LANG ?= verilog

ROOT := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
COCOTB_TOPLEVEL := shiftreg
DEFAULT_TEST_MODULE := shiftreg_test
TEST_MODULE ?= shiftreg_test
RTL ?= $(ROOT)/rtl/shiftreg.sv
VERIF_DIR ?= $(ROOT)/verification
EXPECTED_TESTS ?= 6

include $(ROOT)/../common.mk
