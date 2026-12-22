SIM ?= verilator
TOPLEVEL_LANG := verilog
TOPLEVEL := aster_rv32im
ROOT := $(dir $(abspath $(lastword $(MAKEFILE_LIST))))
VERILOG_SOURCES := $(ROOT)/rtl/aster_rv32im.sv
COCOTB_TEST_MODULES := test_aster
export COCOTB_TEST_MODULES
export PYTHONPATH := $(ROOT)/verification:$(PYTHONPATH)
COMPILE_ARGS += --timing
include $(shell cocotb-config --makefiles)/Makefile.sim
