# ============================================================
# File : sim/Makefile
# Use  : make xrun TEST=pkg_smoke   (text result)
#        make gui  TEST=fifo        (SimVision)
#        tests: pkg_smoke, fifo, mem
#        make xrun TEST=mem SEED=7  (another random seed)
#        make xrun TEST=mem PLUSARGS=+BREAK_4K   (rule-checker demo)
#        make clean                 (delete outputs)
# ============================================================

export PROJ_ROOT ?= $(abspath ..)
TEST ?= pkg_smoke
SEED ?= 1
PLUSARGS ?=
XRUN_FLAGS := -sv -timescale 1ns/1ps -licqueue -nowarn DLCVAR -nowarn DLCPTH -svseed $(SEED) \
              -cdslib $(PROJ_ROOT)/sim/cds.lib -hdlvar $(PROJ_ROOT)/sim/hdl.var

# ---- Test table: files and top module of each test ----
pkg_smoke_FILES := -f $(PROJ_ROOT)/ip/common/common.f \
                   $(PROJ_ROOT)/ip/common/tb/pkg_smoke_tb.sv
pkg_smoke_TOP   := pkg_smoke_tb

fifo_FILES := -f $(PROJ_ROOT)/ip/dma/dma.f \
              $(PROJ_ROOT)/ip/dma/tb/dma_fifo_tb.sv
fifo_TOP   := dma_fifo_tb

# mem: the rule checker (SVA) is bound to the memory; SVA_ON tells
# the testbench to add the checker's report to its result
mem_FILES := -f $(PROJ_ROOT)/ip/common/common.f \
             -f $(PROJ_ROOT)/ip/mem/mem.f \
             +define+SVA_ON \
             $(PROJ_ROOT)/ip/mem/sva/axi_mem_sva.sv \
             $(PROJ_ROOT)/ip/mem/tb/axi_mem_tb.sv
mem_TOP   := axi_mem_tb

FILES := $($(TEST)_FILES)
TOP   := $($(TEST)_TOP)
OUT   := out/$(TEST)

# Stop early with a clear message if the test name is unknown
ifeq ($(strip $(TOP)),)
$(error Unknown TEST '$(TEST)'. Known tests: pkg_smoke fifo mem)
endif

.PHONY: xrun gui clean

xrun:
	mkdir -p $(OUT)
	cd $(OUT) && xrun $(XRUN_FLAGS) $(FILES) -top $(TOP) $(PLUSARGS) -l xrun.log

gui:
	mkdir -p $(OUT)
	cd $(OUT) && xrun $(XRUN_FLAGS) -access +rwc -gui $(FILES) -top $(TOP) $(PLUSARGS) -l xrun_gui.log

clean:
	rm -rf out
