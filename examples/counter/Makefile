# counter 设计入口（cocotb + Verilator）
#
#   make -C examples/counter                  # 可见测试
#   make -C examples/counter verify           # 仿真 + results.xml 计数校验
#   make -C examples/counter TEST_MODULE=counter_hidden_test \
#        VERIF_DIR=$(pwd)/examples/counter/verification_hidden
#
# 共享逻辑见 examples/common.mk；本文件不产出任何结论。

SIM ?= verilator
TOPLEVEL_LANG ?= verilog

ROOT := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
COCOTB_TOPLEVEL := counter
DEFAULT_TEST_MODULE := counter_test
TEST_MODULE ?= counter_test
RTL ?= $(ROOT)/rtl/counter.sv
VERIF_DIR ?= $(ROOT)/verification
EXPECTED_TESTS ?= 7

include $(ROOT)/../common.mk
