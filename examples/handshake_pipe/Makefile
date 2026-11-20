# handshake_pipe 设计入口（cocotb + Verilator）
#
#   make -C examples/handshake_pipe                  # 可见测试
#   make -C examples/handshake_pipe verify           # 仿真 + results.xml 计数校验
#   make -C examples/handshake_pipe TEST_MODULE=handshake_pipe_hidden_test \
#        VERIF_DIR=$(pwd)/examples/handshake_pipe/verification_hidden
#
# 共享逻辑见 examples/common.mk；本文件不产出任何结论。

SIM ?= verilator
TOPLEVEL_LANG ?= verilog

ROOT := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
COCOTB_TOPLEVEL := handshake_pipe
DEFAULT_TEST_MODULE := handshake_pipe_test
TEST_MODULE ?= handshake_pipe_test
RTL ?= $(ROOT)/rtl/handshake_pipe.sv
VERIF_DIR ?= $(ROOT)/verification
EXPECTED_TESTS ?= 7

include $(ROOT)/../common.mk
