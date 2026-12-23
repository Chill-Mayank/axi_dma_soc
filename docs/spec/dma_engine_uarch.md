# DMA engine: micro-architecture spec

| | |
|---|---|
| Block | `dma_engine` (Step 4) |
| Version | 0.1, 23 Dec 2026 |
| Status | **Draft, waiting for design review.** No RTL before this page is approved |
| Goes with | [Verification plan](../vplan/dma_engine_vplan.md) |
| Rulebook | ARM IHI 0022 Issue L (AMBA AXI) |

## 1. What this block does

The DMA engine copies a block of data from one address to another over AXI.
It gets three numbers (from where, to where, how many bytes) and one `start`.
Then it works alone and says `done`. A CPU does not have to move every word.

**Where it is used:** in most chips that move a lot of data, for example
network, storage, camera and AI chips. AMD has the same kind of block for
FPGAs (AXI CDMA). We will compare our speed with it on the PYNQ-Z2 board.

| In version 1 | Not in version 1 |
|---|---|
| Memory to memory, one copy at a time | A list of copies (scatter-gather) |
| Addresses and length are multiples of 4 bytes | Any byte address (needs a data shifter) |
| Reads and writes at the same time, several bursts open | Several AXI IDs, answers out of order |
| Stops cleanly at the first error | Trying again after an error |

## 2. Requirements

Every requirement has a number. The verification plan proves each one.

| ID | The engine must... |
|---|---|
| R1 | Copy `len_bytes` bytes from `src_addr` to `dst_addr`, in order, with no byte changed. Nothing outside the destination range is written |
| R2 | Refuse a command if `src_addr`, `dst_addr` or `len_bytes` is not a multiple of 4: no bus traffic, `err_cfg` = 1, `done` |
| R3 | Treat `len_bytes` = 0 as an empty copy: no bus traffic, no error, `done` |
| R4 | Ignore `start` while `busy` = 1 |
| R5 | Use only INCR bursts of 1 to 16 beats, 4 bytes per beat, that never cross a 4KB line. Each burst is as long as these rules allow |
| R6 | Ask for a read burst only when the FIFO has room for all of it, counting beats that are still on their way. So RREADY is never low when a beat arrives |
| R7 | Start a write burst only when all its data is in the FIFO. So WVALID never drops in the middle of a burst |
| R8 | Never make WVALID wait for AWREADY |
| R9 | Have at most 4 write bursts waiting for their B answer |
| R10 | Say `done` only after the last B answer |
| R11 | Stop at the first R or B answer that is not OKAY: no new bursts, bursts already on the bus finish, data from a bad read beat is never written, `err_rd` or `err_wr` = 1, `done` |
| R12 | Never hang, for any legal address, length and memory speed (as long as the memory answers) |
| R13 | Be ready for the next `start` after `done`, with or without an error |
| R14 | Keep ARVALID, AWVALID and WVALID at 0 in reset, and work normally after a reset in the middle of a copy (DMA and memory are reset together) |
| R15 | Drive AXI outputs only from flip-flops, or from logic fed only by flip-flops. Never from an AXI input through plain logic |
| R16 | Copy 4,096 bytes on `axi_mem` in at most 1,200 clocks |

## 3. Block diagram

![Block diagram](../images/step4_dma_block.svg)

| Block | Status | Job |
|---|---|---|
| Control FSM (in `dma_engine.sv`) | new | Checks the command, starts both sides, handles errors, says `done` |
| `burst_planner.sv`, used twice | new | Cuts a copy into legal bursts: one planner for the source, one for the destination |
| `dma_rd.sv` | new | Sends read requests (AR), takes read data (R), puts it into the FIFO |
| `dma_fifo.sv` | done in Step 2 | Holds data between the two sides. Only its depth changes: 16 → 32 |
| `dma_wr.sv` | new | Sends addresses and data from the FIFO (AW, W), takes the answers (B) |

**Wires between the blocks:**

| From → to | Wires | Meaning |
|---|---|---|
| FSM → planners | `load` | 1 for one clock: take the new copy |
| FSM → `dma_rd`, `dma_wr` | `run` | 1 only in RUN: new bursts may start |
| FSM → `dma_wr` | `drain` | Throw away what is left in the FIFO |
| planner → its engine | `burst_valid`, `burst_addr`, `burst_beats` | The next burst |
| engine → its planner | `burst_take` | Burst used, show the next one |
| `dma_rd` → FIFO | push, data | One good beat |
| FIFO → `dma_wr` | data, `count`; `dma_wr` sends pop back | Oldest beat; how many are inside |
| `dma_wr` → `dma_rd` | pop | One FIFO place is free again |
| `dma_rd`, `dma_wr` → FSM | `quiet`, `bad` | Nothing open on AXI; an answer was not OKAY |

## 4. Ports

**Command and status** (the testbench drives them now, the registers in Step 5):

| Port | Direction | Bits | Meaning |
|---|---|---|---|
| `clk`, `rst_n` | in | 1 | Clock; reset, active low, same style as the other blocks |
| `start` | in | 1 | 1 for one clock: take the command |
| `src_addr`, `dst_addr` | in | 32 | First byte to read, first byte to write |
| `len_bytes` | in | 24 | Number of bytes, up to 16 MB minus 4 |
| `busy` | out | 1 | A copy is running |
| `done` | out | 1 | 1 for one clock at the end |
| `err_cfg`, `err_rd`, `err_wr` | out | 1 each | Bad command, read error, write error. They stay until the next accepted `start` |

**AXI manager port:**

| Channel | We drive | Always the same |
|---|---|---|
| AR | ARVALID, ARADDR, ARLEN | ARID = 0, ARSIZE = 2 (4 bytes), ARBURST = INCR |
| R | RREADY | |
| AW | AWVALID, AWADDR, AWLEN | AWID = 0, AWSIZE = 2, AWBURST = INCR |
| W | WVALID, WDATA, WLAST | WSTRB = 1111 |
| B | BREADY | |

- With one ID, answers come back in order. So the engine only counts beats and
  does not use RID, BID and RLAST. The checker still checks them.
- AxLOCK, AxCACHE, AxPROT, AxQOS and AxREGION are not ports of the engine. The
  FPGA wrapper will tie them to fixed values.

**Software rules (not checked by the hardware):** source and destination must
not overlap, and a copy must not run past the last address (0xFFFF_FFFF).

## 5. Settings in `soc_pkg`

| Setting | Value | Note |
|---|---|---|
| `MAX_BURST_BEATS` | 16 | No change. The PYNQ-Z2 memory ports (AXI3) also stop at 16 |
| `FIFO_DEPTH` | 16 → **32** | 16 can hang the engine, see section 6.4 |
| `LEN_W` | 24 | New: bits of `len_bytes` |
| `MAX_WR_PENDING` | 4 | New: write bursts that may wait for B |

## 6. How it works

### 6.1 Cutting a copy into bursts (`burst_planner`)

```
beats to the 4KB line = 1024 - ADDR[11:2]
burst beats           = the smallest of: 16, beats left, beats to the 4KB line
next address          = ADDR + 4 x burst beats
```

Example: 128 bytes (32 beats) from 0x0FF0 to 0x2000.

| Burst | Address | Beats | Why this length |
|---|---|---|---|
| Read 1 | 0x0FF0 | 4 | Only 16 bytes are left before 0x1000 |
| Read 2 | 0x1000 | 16 | The longest burst |
| Read 3 | 0x1040 | 12 | All that is left |
| Write 1 | 0x2000 | 16 | The longest burst |
| Write 2 | 0x2040 | 16 | All that is left |

The read side and the write side are cut in different places. That is why
there are two planners, and why the FIFO size matters (6.4).

Ports of `burst_planner`:

| Port | Direction | Bits | Meaning |
|---|---|---|---|
| `clk`, `rst_n` | in | 1 | Clock and reset |
| `load` | in | 1 | 1 for one clock: take a new copy |
| `start_addr` | in | 32 | First address (a multiple of 4) |
| `start_beats` | in | 22 | Beats in the whole copy |
| `burst_valid` | out | 1 | A burst is waiting. 0 when nothing is left |
| `burst_addr` | out | 32 | First address of this burst |
| `burst_beats` | out | 5 | Length of this burst, 1 to 16 |
| `burst_take` | in | 1 | The engine used this burst. The next one shows in the next clock |

### 6.2 Read side (`dma_rd`)

- `room` counts FIFO places that are not promised to anyone. It starts at 32.
- Asking for a burst of N beats: `room` goes down by N. A beat leaves the
  FIFO: `room` goes up by 1.
- A new read request goes out only when `room` is at least N. The place is kept
  *before* the data is asked for, so read data never has to wait on the bus.
- A second counter holds the beats still on their way. RREADY = 1 while it is
  not 0.

This is called credit-based flow control. PCI Express links use the same idea.

### 6.3 Write side (`dma_wr`)

- A write burst starts when the FIFO holds all its beats.
- AWVALID and WVALID rise in the same clock. **WVALID does not wait for
  AWREADY.** AXI lets a memory wait for WVALID before it raises AWREADY. If we
  waited for AWREADY too, both sides would wait forever.
- A counter knows how many bursts still wait for B. At 4, no new burst starts.

### 6.4 FIFO size: why 32 and not 16

The first plan used 16 places, one whole burst. **The review found that this
can hang the engine.** Take the example from 6.1 with 16 places:

1. Read 1 puts 4 beats into the FIFO.
2. Read 2 needs 16 free places. Only 12 are free, so it waits for the write side.
3. Write 1 needs 16 beats. Only 4 are there, so it waits for the read side.
4. Both wait forever.

**The rule:** at worst the FIFO holds one beat less than the write burst needs,
which is 15. A read burst of 16 must still fit. So the FIFO needs at least
15 + 16 = 31 places. `dma_fifo` needs a power of 2, so we use **32**.

![Start pairs that hang, by FIFO depth](../images/step4_fifo_depth.svg)

How this was checked:
- [`fifo_depth_model.py`](fifo_depth_model.py) tries the two rules (R6, R7) for
  every depth from 16 to 33
  ([log](../results/step4_fifo_depth_model.txt)).
- A throwaway RTL prototype on Verilator gave the same result: 240 of 256 start
  pairs hang at depth 16, 0 at depth 32.

**Easy tests would not have found this.** When both addresses are lined up to
64 bytes, 16 places are enough and every copy passes.

### 6.5 Control FSM

![Control FSM](../images/step4_dma_fsm.svg)

| State | What happens |
|---|---|
| IDLE | Waits for `start`, then checks the command |
| RUN | Both sides start bursts whenever their rule allows it |
| DRAIN | After an error: no new bursts, open bursts finish, what is left in the FIFO is thrown away |
| DONE | `done` = 1 for one clock |

### 6.6 Errors

- **AXI has no "cancel".** Once ARVALID or AWVALID is up, it must stay until it
  is accepted, and every burst needs all its beats. So the engine finishes what
  is open and only then says `done`.
- **Bad read data never reaches the memory.** Two locks make sure of this: a bad
  beat is not stored in the FIFO, and the engine goes to DRAIN on the same clock
  edge, so no write burst starts after it.
- **After an error the destination is only partly written.** Software must treat
  all of it as invalid.

AMD's AXI DMA also stops in a controlled way when a memory answers with an error.

## 7. Timing

Both diagrams come from the prototype's simulation. Hatched means "not valid,
ignore".

**A clean copy of 4 beats on `axi_mem`**

![Timing of a clean copy](../images/step4_dma_timing_ok.svg)

- Clock 3: the read request goes out and `axi_mem` takes it at once.
- Clocks 4 to 7: four read beats. RREADY is already high.
- Clock 8: the FIFO holds 4 beats, the whole write burst. Clock 9: AWVALID and
  WVALID rise together.
- Clocks 10 to 13: four write beats, WLAST on the last. Clock 14: the B answer.
- Clock 16: `done`.

**The third read beat is an error**

![Timing of a read error](../images/step4_dma_timing_error.svg)

- Clock 7: the third beat comes with SLVERR. It is not stored.
- Clock 8: `err_rd` = 1 and the state is DRAIN. The fourth beat must still be
  taken, but it is thrown away. So are the 2 good beats in the FIFO.
- Clock 11: `done`. AWVALID never rose, so nothing was written.

## 8. Speed

Clocks for a 4,096-byte copy, measured on the prototype (both addresses lined
up to 64 bytes, so depth 16 does not hang here). In brackets: percent of the
best possible speed, 4 bytes in every clock.

| Memory | FIFO 16 | FIFO 32 | FIFO 64 |
|---|---|---|---|
| `axi_mem` | 2,307 (44%) | **1,173 (87%)** | 1,173 (87%) |
| Test memory that answers after 20 extra clocks | 3,543 (29%) | 1,800 (57%) | 1,149 (89%) |
| Test memory that answers after 60 extra clocks | 6,143 (17%) | 3,120 (33%) | 1,634 (63%) |

- With 16 places, reading and writing take turns. With 32 they overlap, so the
  copy is about twice as fast.
- On `axi_mem`, 87% is 349 MB/s at 100 MHz. More than 32 places does not help,
  because `axi_mem` itself needs 18 clocks for a 16-beat write.
- A slow memory needs a deeper FIFO. We will measure the real DDR delay on the
  PYNQ-Z2 board first, and then decide if 64 is worth it there.

These numbers must be measured again with the real RTL (R16).

## 9. Design review log

**Problems found in review:**

| # | Problem | What we do |
|---|---|---|
| F1 | A 16-deep FIFO can hang the engine (6.4) | `FIFO_DEPTH` = 32. The smoke test checks that it is at least 31 |
| F2 | WVALID that waits for AWREADY hangs with some legal memories (6.3) | R8, and a test with such a memory |
| F3 | `axi_mem` has only 256 bytes and repeats. A copy of more than 128 bytes writes over its own source, so its data cannot be checked | The testbench gets its own 64 KB memory. `axi_mem` stays for the speed run and a small copy |
| F4 | The Step 3 checker remembers one open burst per side; the DMA can have several | A new checker for the DMA port. The Step 3 checker stays on `axi_mem` |

**Decisions:**

| # | Decision | Why | Other option |
|---|---|---|---|
| D1 | FIFO of 32 words | No hang, twice the speed | 16 with extra rules to shorten bursts: more logic, slower |
| D2 | Two planners, one per side | Each side gets the longest legal bursts | One planner that cuts both sides in the same places: more, shorter bursts |
| D3 | Whole bursts only (R6, R7) | The bus is never blocked in the middle of a burst | Start the write earlier: shorter delay, but gaps in W |
| D4 | One AXI ID | Answers come in order, no sorting logic | Several IDs: only useful with several memories |
| D5 | Multiples of 4 bytes only | No data shifter. AMD's AXI DMA also makes the shifter an option | Any byte address: later version |
| D6 | Stop at the first error | Simple, and software can see it | Continue and report at the end: more bad data |
| D7 | `len_bytes` = 0 is not an error | Same as `memcpy` with length 0 | Report `err_cfg` |
| D8 | `dma_fifo` RTL does not change; after an error it is emptied by reading | It is already verified | A new "clear" input: faster, but the FIFO must be verified again |
| D9 | The SRAM-style storage (`mem_array`) for `axi_mem` comes after the DMA works | Step 3 results belong to today's `axi_mem` (tag `v0.3`), and the DMA gives a stronger test for the change | Change it first |

## 10. Work plan

| Part | What | Done when |
|---|---|---|
| 4A | This spec and the verification plan | Review approved |
| 4B | `burst_planner` + unit test; `FIFO_DEPTH` = 32; FIFO test at both depths | PASS on Xcelium, lint clean |
| 4C | `dma_rd` + the 64 KB test memory | Read side passes with random delays |
| 4D | `dma_wr` | Write side passes, also with a memory that waits for WVALID |
| 4E | `dma_engine` + checkers + copy tests | All tests in the plan pass, speed is measured |
| 4F | Bug injection, many seeds, coverage | Sign-off list complete, tag `v0.4` |
| 4G | `mem_array` inside `axi_mem` | Step 3 tests, its 39 bugs and the DMA tests pass again |

## 11. For the reviewer

Three choices are hard to change later. Please check these first:

1. **D1:** 32 FIFO words. In a chip that is 512 more flip-flops than 16 words.
2. **D5:** only addresses and lengths that are multiples of 4.
3. **D6:** stop at the first error.
