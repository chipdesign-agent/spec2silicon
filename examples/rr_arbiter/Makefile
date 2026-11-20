# rr_arbiter 设计入口（cocotb + Verilator）
#
#   make -C examples/rr_arbiter                  # 可见测试
#   make -C examples/rr_arbiter verify           # 仿真 + results.xml 计数校验
#   make -C examples/rr_arbiter TEST_MODULE=rr_arbiter_hidden_test \
#        VERIF_DIR=$(pwd)/examples/rr_arbiter/verification_hidden
#
# 共享逻辑见 examples/common.mk；本文件不产出任何结论。

SIM ?= verilator
TOPLEVEL_LANG ?= verilog

ROOT := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
COCOTB_TOPLEVEL := rr_arbiter
DEFAULT_TEST_MODULE := rr_arbiter_test
TEST_MODULE ?= rr_arbiter_test
RTL ?= $(ROOT)/rtl/rr_arbiter.sv
VERIF_DIR ?= $(ROOT)/verification
EXPECTED_TESTS ?= 7

include $(ROOT)/../common.mk
