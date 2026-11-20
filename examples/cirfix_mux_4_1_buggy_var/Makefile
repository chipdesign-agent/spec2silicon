# cirfix_mux_4_1_buggy_var 入口（CirFix 适配，Phase E1）
#
# 由 bench/cirfix/adapt.py 生成，请勿手改；改上游清单请改 manifest.py 后重跑。
#   make -C examples/cirfix_mux_4_1_buggy_var                 # 可见测试（缺陷版）
#   make -C examples/cirfix_mux_4_1_buggy_var verify          # 仿真 + results.xml 计数校验
#   make -C examples/cirfix_mux_4_1_buggy_var RTL=golden/mux_4to1_case_golden.v verify
#   make -C examples/cirfix_mux_4_1_buggy_var TEST_MODULE=cirfix_mux_4_1_buggy_var_hidden_test \
#        VERIF_DIR=$(pwd)/examples/cirfix_mux_4_1_buggy_var/verification_hidden RTL=golden/mux_4to1_case_golden.v

SIM ?= verilator
TOPLEVEL_LANG ?= verilog

ROOT := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
COCOTB_TOPLEVEL := mux_4to1_case
DEFAULT_TEST_MODULE := cirfix_mux_4_1_buggy_var_test
TEST_MODULE ?= cirfix_mux_4_1_buggy_var_test
RTL ?= $(ROOT)/rtl/mux_4to1_case_buggy.v
VERIF_DIR ?= $(ROOT)/verification
EXPECTED_TESTS ?= 4

include $(ROOT)/../common.mk
