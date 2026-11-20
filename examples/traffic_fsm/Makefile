# traffic_fsm 设计入口（cocotb + Verilator）
#
#   make -C examples/traffic_fsm                  # 可见测试
#   make -C examples/traffic_fsm verify           # 仿真 + results.xml 计数校验
#   make -C examples/traffic_fsm TEST_MODULE=traffic_fsm_hidden_test \
#        VERIF_DIR=$(pwd)/examples/traffic_fsm/verification_hidden
#
# 共享逻辑见 examples/common.mk；本文件不产出任何结论。

SIM ?= verilator
TOPLEVEL_LANG ?= verilog

ROOT := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
COCOTB_TOPLEVEL := traffic_fsm
DEFAULT_TEST_MODULE := traffic_fsm_test
TEST_MODULE ?= traffic_fsm_test
RTL ?= $(ROOT)/rtl/traffic_fsm.sv
VERIF_DIR ?= $(ROOT)/verification
EXPECTED_TESTS ?= 7

include $(ROOT)/../common.mk
