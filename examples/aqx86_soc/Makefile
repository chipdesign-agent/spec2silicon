SIM ?= verilator
TOPLEVEL_LANG := verilog
TOPLEVEL := aqx86_soc
ROOT := $(dir $(abspath $(lastword $(MAKEFILE_LIST))))
VERILOG_SOURCES := $(ROOT)/rtl/aqx86_soc.sv
COCOTB_TEST_MODULES := test_aqx86_trace
export COCOTB_TEST_MODULES
export PYTHONPATH := $(ROOT)/verification:$(PYTHONPATH)
COMPILE_ARGS += --timing
include $(shell cocotb-config --makefiles)/Makefile.sim
