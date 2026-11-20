# cirfix_lshift_reg_buggy_num 入口（CirFix 适配，Phase E1）
#
# 由 bench/cirfix/adapt.py 生成，请勿手改；改上游清单请改 manifest.py 后重跑。
#   make -C examples/cirfix_lshift_reg_buggy_num                 # 可见测试（缺陷版）
#   make -C examples/cirfix_lshift_reg_buggy_num verify          # 仿真 + results.xml 计数校验
#   make -C examples/cirfix_lshift_reg_buggy_num RTL=golden/lshift_reg_golden.v verify
#   make -C examples/cirfix_lshift_reg_buggy_num TEST_MODULE=cirfix_lshift_reg_buggy_num_hidden_test \
#        VERIF_DIR=$(pwd)/examples/cirfix_lshift_reg_buggy_num/verification_hidden RTL=golden/lshift_reg_golden.v

SIM ?= verilator
TOPLEVEL_LANG ?= verilog

ROOT := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
COCOTB_TOPLEVEL := lshift_reg
DEFAULT_TEST_MODULE := cirfix_lshift_reg_buggy_num_test
TEST_MODULE ?= cirfix_lshift_reg_buggy_num_test
RTL ?= $(ROOT)/rtl/lshift_reg_buggy.v
VERIF_DIR ?= $(ROOT)/verification
EXPECTED_TESTS ?= 5

include $(ROOT)/../common.mk
