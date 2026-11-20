# cirfix_first_counter_overflow_buggy_overflow 入口（CirFix 适配，Phase E1）
#
# 由 bench/cirfix/adapt.py 生成，请勿手改；改上游清单请改 manifest.py 后重跑。
#   make -C examples/cirfix_first_counter_overflow_buggy_overflow                 # 可见测试（缺陷版）
#   make -C examples/cirfix_first_counter_overflow_buggy_overflow verify          # 仿真 + results.xml 计数校验
#   make -C examples/cirfix_first_counter_overflow_buggy_overflow RTL=golden/first_counter_golden.v verify
#   make -C examples/cirfix_first_counter_overflow_buggy_overflow TEST_MODULE=cirfix_first_counter_overflow_buggy_overflow_hidden_test \
#        VERIF_DIR=$(pwd)/examples/cirfix_first_counter_overflow_buggy_overflow/verification_hidden RTL=golden/first_counter_golden.v

SIM ?= verilator
TOPLEVEL_LANG ?= verilog

ROOT := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
COCOTB_TOPLEVEL := first_counter
DEFAULT_TEST_MODULE := cirfix_first_counter_overflow_buggy_overflow_test
TEST_MODULE ?= cirfix_first_counter_overflow_buggy_overflow_test
RTL ?= $(ROOT)/rtl/first_counter_buggy.v
VERIF_DIR ?= $(ROOT)/verification
EXPECTED_TESTS ?= 5

include $(ROOT)/../common.mk
