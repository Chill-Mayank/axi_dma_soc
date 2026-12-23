# AXI DMA Subsystem - Design, Verification and RTL-to-GDS

I am building, from scratch in SystemVerilog, a small chip subsystem in which a DMA copies data between memory locations over the AMBA AXI bus. Every file is verified before it is committed to GitHub, with the simulation logs and waveform screenshots as proof.

I will then take the design through synthesis and place-and-route to a GDS layout in 45 nm technology.

This project builds on my previous one, where I built only the AXI protocol and verified it with a UVM testbench.

The main goal is to learn digital design and verification the way it is done in industry.

## What this chip will do

A testbench writes source address, destination address, and length into DMA's Registers. The DMA then copies data on its own, in bursts, using the AXI read and write channels at the same time, and raises interrupt when it is done.

A round-robin arbiter lets two masters share one AXI memory.

**RULEBOOK:** I am using AMBA AXI Protocol specification, ARM IHI 0022 Issue L (2025).

The design uses the core AXI feature set with optional AXI5 extensions switched off.

## BLOCKS

| Block | Job | Status |
|---|---|---|
| `soc_pkg` | All sizes and AXI code numbers in one place | ✅ done |
| FIFO | Buffer between the read and write sides | ✅ done |
| AXI memory | 256-byte AXI4 subordinate (the "warehouse"): INCR/FIXED/WRAP bursts, byte strobes, SLVERR answers | ✅ done |
| AXI protocol checker | 24 SVA rules attached to the memory with `bind` | ✅ done |
| DMA read channel | Issues AR requests, collects R data | planned |
| DMA write channel | Issues AW/W, checks B responses | planned |
| DMA control FSM | Splits a copy into legal bursts | planned |
| Register file | AXI-Lite registers + interrupt | planned |
| Arbiter | Round-robin sharing of the memory | planned |
| SoC top | Connects all blocks | planned |
| Async FIFO | Moves data between two clocks (CDC) | planned |
| UVM environment | Agents, scoreboard, coverage | planned |


## ROADMAP

| Step | What | Status |
|---|---|---|
| 1 | Project setup, settings package, run flow | ✅ done ([notes](docs/step1.md)) |
| 2 | FIFO + unit test | ✅ done ([notes](docs/step2.md)) |
| 3 | AXI memory subordinate + protocol checker (SVA) + bug injection | ✅ done ([notes](docs/step3.md)) |
| 4 | DMA read and write engines, control FSM, 4KB burst split | 🚧 in progress (spec and verification plan first) |
| 5 | AXI-Lite registers + interrupt | planned |
| 6 | Two clocks + async FIFO (CDC) | planned |
| 7 | Round-robin arbiter + SoC top + smoke test | planned |
| 8 | UVM environment + coverage + regression | planned |
| 9 | Formal proof of the AXI rules (Jasper) | planned |
| 10 | Synthesis (Genus) + timing (STA) + equivalence check (Conformal) | planned |
| 11 | Clock gating + power report | planned |
| 12 | Scan insertion (DFT) | planned |
| 13 | Place and route (Innovus), sign-off, GDS | planned |
| 14 | Final polish | planned |

## TOOLS USED/ Plan to use

- **Simulation:** Cadence Xcelium 20.09, SimVision (waveforms); Icarus Verilog on my laptop; Verilator 5.020 as a second check
- **FPGA numbers:** AMD Vivado 2025.2 (PYNQ-Z2 and ZCU104 chips)
- **Synthesis / layout (later):** Cadence Genus, Conformal, Innovus, gpdk045
- **Editor and version control:** VS Code, Git, GitHub Desktop
- **SSH Connection from my mac:** Tabby

## How to run

On the lab server:

```
cd sim
csh
source setup.csh                # loads Cadence tools, sets PROJ_ROOT
make xrun TEST=pkg_smoke        # run, text output (tests: pkg_smoke, fifo, mem)
make gui  TEST=mem              # run in SimVision
make xrun TEST=mem SEED=7       # another random seed
python3 bug_inject.py           # plant 39 bugs, one at a time; each must FAIL
python3 bug_inject.py --no-sva  # same bugs with the checker off: 2 are missed
make clean                      # delete simulation outputs
```

## Folder map

```
ip/common/rtl/   shared settings package (soc_pkg.sv)
ip/common/tb/    tests for the common block
ip/common/       common.f file list
ip/dma/rtl/      DMA blocks (dma_fifo.sv so far)
ip/dma/tb/       tests for the DMA blocks
ip/mem/rtl/      AXI memory (axi_mem.sv)
ip/mem/tb/       its self-checking testbench
ip/mem/sva/      AXI protocol checker (axi_mem_sva.sv)
sim/             Makefile, setup.csh, run_icarus.sh, bug_inject.py, outputs (sim/out, not committed)
fpga/synth/      Vivado script for the FPGA cost numbers (no board needed)
docs/            notes for each step, screenshots (images/), logs (results/)
```

## Results so far

| Test | Simulator | Result |
|---|---|---|
| `pkg_smoke` | Xcelium 20.09 | PASS (7/7 checks) |
| `pkg_smoke` with injected bug (FIFO_DEPTH = 8) | Xcelium 20.09 | FAIL caught as expected |
| `fifo`: 7 tests, 5 coverage bins | Xcelium 20.09 | PASS |
| `mem`: 26 tests, 17 coverage bins, 24 SVA rules | Xcelium 20.09 | PASS, no rule broken |
| `mem` with a planted 4KB mistake (`+BREAK_4K`) | Xcelium 20.09 | FAIL caught by the checker |
| `mem` bug injection: 39 planted bugs, one at a time | Xcelium 20.09 | 39 of 39 caught |
| The same 39 bugs with the protocol checker switched off | Xcelium 20.09 | 37 of 39 caught (missed: a burst across 4KB, an X on ARVALID) |
| The same 39 bugs, checker on | Verilator 5.020 | 38 of 39 caught (missed: the X, because Verilator has no X values) |

**What the checker costs in hardware** (Vivado 2025.2, placed and routed at 100 MHz, timing met; not run on a board yet):

| Design | PYNQ-Z2 (xc7z020), LUT / FF | ZCU104 (xczu7ev), LUT / FF |
|---|---|---|
| `axi_mem` (our 256-byte AXI memory) | 211 / 107 | 233 / 107 |
| AMD AXI Protocol Checker, all checks | 1273 / 1430 | 1224 / 1430 |
| AMD AXI Protocol Checker, light mode | 1025 / 664 | 993 / 664 |

So the full hardware checker needs about 6 times the LUTs of the small memory it watches (PYNQ-Z2). Our own checker is for simulation only and costs no hardware.

All logs are in [docs/results](docs/results).

## About

Built by Mayank Ratnakar (M.Tech, Microelectronics and VLSI, IIT BHILAI) while learning SystemVerilog and verification from scratch, with an AI assistant (Claude) as a guide. Every result in this repository comes from a real run.
