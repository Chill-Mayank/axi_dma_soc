# Step 3 — AXI memory subordinate + protocol checker

## 1. Goal

Build the memory that the DMA will read from and write to: a small AXI4
subordinate with both channels, all three burst types, byte strobes and
error answers. Then attach a protocol checker (SVA) that watches every AXI
rule on every clock, so later blocks are checked automatically.

The work was done in parts, one commit each:

| Part | What | Commit |
|---|---|---|
| 3A | 32-bit AXI address; the project's own `cds.lib` | bfb5910, 50d7d28 |
| 3B | Study only: VALID/READY handshake rules (no code) | - |
| 3C1 | Write side (AW, W, B) + self-checking testbench | f045a77, 6549cc9 |
| 3C2 | Read side (AR, R); reads and writes at the same time | b900a1b, d88b512, a1b5df5 |
| 3D1 | Error answers (SLVERR) | 6345b39 |
| 3D2 | Protocol checker in SVA, attached with `bind` | d8e32e6 |
| 3D3 | Bug-injection script + these notes | cf3a9b8 |
| 3E | FPGA cost: our memory and AMD's AXI Protocol Checker | 318ea87 |
| 3F | The same 39 bugs with the checker off, and on Verilator | c853540 |

## 2. What I built

| File | What it does |
|---|---|
| `ip/common/rtl/soc_pkg.sv` | `ADDR_W` 8 → 32 (like real chips), new `MEM_ADDR_W = 8`: the memory uses only the low 8 address bits |
| `ip/common/tb/pkg_smoke_tb.sv` | Two new checks: the memory fits in the address space, and the address space is bigger than 4KB (so the 4KB rule can be tested) |
| `ip/mem/rtl/axi_mem.sv` | 256-byte AXI4 memory. Write side: 3-state FSM (IDLE, DATA, RESP). Read side: 2-state FSM (IDLE, DATA). INCR, FIXED, WRAP; narrow beats; WSTRB; IDs; SLVERR answers |
| `ip/mem/tb/axi_mem_tb.sv` | Self-checking testbench: its own memory model, 25 directed tests, 1 random test (600 bursts), 17 coverage bins |
| `ip/mem/sva/axi_mem_sva.sv` | Protocol checker: 7 X checks + 17 concurrent assertions, attached to the memory with `bind`, reports how often each rule was tested |
| `ip/mem/mem.f` | File list for the memory block |
| `sim/Makefile` | New `mem` test, `PLUSARGS=` for run options, clear error for an unknown `TEST` |
| `sim/cds.lib`, `sim/hdl.var` | The project's own library files (keeps xrun away from the shared `~/cds.lib`) |
| `sim/bug_inject.py` | Plants 39 bugs one at a time in copies of the files and checks that every one makes the test FAIL. Options: `--no-sva` (checker off), `--sim verilator`, `--jobs n` |
| `fpga/synth/fpga_numbers.tcl` | Vivado script: builds the memory and AMD's checker on two FPGA chips and reports LUT, FF and timing (no board needed) |

## 3. Key ideas I learned

**The handshake.** On every AXI channel, data moves only on a rising clock
edge where VALID and READY are both 1. The sender raises VALID and must keep
VALID and the data steady until READY comes. It may never wait for READY
before raising VALID, or two blocks could wait for each other forever.

**Five channels, two independent sides.** Writes use AW (address), W (data
beats) and B (one answer per burst). Reads use AR (address) and R (data
beats, each with its own answer, RLAST on the last). My memory runs the two
sides as separate FSMs, so a write burst and a read burst can move in the
same clock (Test 18).

**Burst address math, with only shifts and masks:**

| Burst | Next address | Example (4-byte beats) |
|---|---|---|
| INCR (01) | start rounded down to the beat size + beat size | 0x10, 0x14, 0x18, 0x1C |
| FIXED (00) | same address every beat (a FIFO-like register) | 0x30, 0x30, 0x30, 0x30 |
| WRAP (10) | goes up, but stays inside a window of (beats × size) bytes | 0x48, 0x4C, 0x40, 0x44 |

**Outputs only from flip-flops.** READY, VALID and all answer signals come
from registers or from the FSM state, never from an input through plain
logic. AXI does not allow a combinational path from an input to an output on
the same interface.

**A bad request still gets every beat.** AXI never cuts a burst short. If the
memory cannot do a request (beat wider than the bus, reserved burst type
2'b11, WRAP with a length other than 2/4/8/16 or a start not lined up with
the beat size, FIXED longer than 16 beats), it still takes or sends all
AxLEN+1 beats, but stores nothing / sends zeros and answers SLVERR. A WLAST in
the wrong place also gives SLVERR (the data is still stored).

**The 4KB rule belongs to the master.** An INCR burst must not cross a 4KB
address boundary. The memory does not check it; the checker does, because the
DMA (the master in Step 4) must obey it.

**The checker is a separate file.** `bind axi_mem axi_mem_sva u_sva (.*);`
attaches it to the memory without touching `axi_mem.sv`. The same file will
check the DMA's AXI port in Step 4 and go into formal proof in Step 9.

**An assertion that never triggers proves nothing (vacuous pass).** The
checker counts how often each rule's trigger happened and prints it. Two rules
(AW/AR held while READY is low) are "not reached yet": this testbench never
sends a new address while the memory is busy. The DMA will.

**X checks.** A VALID or READY that is X is an error, not a silent 0. This
would have caught my stale-file problem (see section 8) at the first clock.

**SystemVerilog I used for the first time:**

| Feature | What it does |
|---|---|
| `typedef enum logic [1:0] {W_IDLE, W_DATA, W_RESP}` | Named FSM states; SimVision shows the names |
| `function automatic ... next_addr(...)` | A function that is pure logic (no clock), used by both sides |
| `assert property (@(posedge clk) disable iff (!rst_n) a \|=> b)` | Concurrent assertion: if `a` this clock, then `b` next clock |
| `\|->` vs `\|=>` | Check in the same clock vs in the next clock |
| `$stable(x)`, `$isunknown(x)` | x did not change since last clock / x has an X or Z bit |
| `bind module checker inst (.*);` | Attach a checker to every instance of a module from outside |
| `` `ifdef SVA_ON `` + `+define+SVA_ON` | Compile some lines only when the checker is present |
| `$test$plusargs("BREAK_4K")` | Run option from the command line (`PLUSARGS=+BREAK_4K`) |

## 4. Tests

| Test | What it does | Must happen |
|---|---|---|
| 1 | One 64-beat INCR write fills all 256 bytes | Every byte holds the fill pattern |
| 2 | INCR write, 4 beats from 0x10 | Beats land at 0x10, 0x14, 0x18, 0x1C |
| 3 | Write with strobes for bytes 0 and 2 only | Only those 2 bytes change |
| 4 | FIXED write, 4 beats to 0x30 | All beats hit 0x30; the last one stays |
| 5 | WRAP write, 4 beats from 0x48 | 0x48, 0x4C, then wraps to 0x40, 0x44 |
| 6 | Narrow write: 4 one-byte beats from 0x50 | Bytes land at 0x50..0x53 |
| 7 | Write to 0x0000_1060 | Lands at 0x60 (memory repeats every 256 bytes) |
| 8 | W data before the address | Data waits for the address, then lands |
| 9 | Slow BREADY | BVALID and BID/BRESP held for 4 clocks |
| 10 | Longest write, 256 beats | The last 64 beats are what remains |
| 11–15 | Reads: INCR, FIXED, WRAP, narrow, high address | Same addresses as the writes; RLAST on the last beat |
| 16 | Slow RREADY (3 clocks before every beat) | RVALID and RDATA held while RREADY is low |
| 17 | Longest read, 256 beats | All correct; RLAST only on the last |
| 18 | 16-beat write and 16-beat read at the same time | W and R beats move in the same clock 16 times |
| 19 | Beats wider than the bus (8 bytes on 4) | Write and read answered SLVERR; memory unchanged |
| 20 | Reserved burst type 2'b11 | SLVERR, memory unchanged |
| 21 | WRAP with 3 beats | SLVERR on all 3 beats, read data 0 |
| 22 | WRAP start 0x42 not lined up | SLVERR, memory unchanged |
| 23 | FIXED with 17 beats | SLVERR on all 17 beats |
| 24 | WLAST also high on the first beat | SLVERR; data still stored |
| 25 | WLAST missing on the last beat | SLVERR; data still stored |
| 26 | 300 random writes + 300 random reads at the same time, some wrong on purpose | Memory matches the model; 17 coverage bins, no holes |

The testbench drives on the falling edge and samples on the rising edge, and
puts junk on the bus after every handshake, so the memory cannot pass by
reading old values. The model works out every beat address from the spec
formulas, never from the memory's own signals.

## 5. How to run

```
cd ~/mayank_verification/axi_dma_soc/sim
csh
source setup.csh
make xrun TEST=mem                      # all 26 tests + checker
make xrun TEST=mem SEED=7               # another random seed
make xrun TEST=mem PLUSARGS=+BREAK_4K   # checker demo: must FAIL
make gui  TEST=mem                      # SimVision
python3 bug_inject.py                   # bug injection: 39 bugs, a few minutes
python3 bug_inject.py --no-sva          # the same bugs with the checker off
```

FPGA numbers (on the Vivado PC):

```
cd ~/axi_dma_soc/fpga/synth
vivado -mode batch -nolog -nojournal -source fpga_numbers.tcl
```

The log is written to `sim/out/mem/xrun.log`, and every run overwrites it.

## 6. Results

| Part | Run (Xcelium 20.09, seed 1) | Result | Log |
|---|---|---|---|
| 3A | Package smoke test, 7 checks | PASS | [step3_pkg_smoke_addr32.txt](results/step3_pkg_smoke_addr32.txt) |
| 3C1 | Write side: Tests 1–11, 9 coverage bins | PASS (61,920 ns) | [step3_mem_write_xcelium.txt](results/step3_mem_write_xcelium.txt) |
| 3C2 | + read side: Tests 1–19, 13 bins | PASS (74,150 ns) | [step3_mem_rw_xcelium.txt](results/step3_mem_rw_xcelium.txt) |
| 3D1 | + error answers: Tests 1–26, 16 bins | PASS (78,940 ns) | [step3_mem_errors_xcelium.txt](results/step3_mem_errors_xcelium.txt) |
| 3D2 | + checker: 24 assertions, no rule broken | PASS (78,860 ns) | [step3_mem_sva_xcelium.txt](results/step3_mem_sva_xcelium.txt) |
| 3D2 | Demo `+BREAK_4K`: INCR burst from 0xFF8 | FAIL on purpose, 1 rule break | [step3_mem_sva_demo_xcelium.txt](results/step3_mem_sva_demo_xcelium.txt) |
| 3D3 | + bin "AR taken while a write is open": 17 bins | PASS (80,130 ns); new bin hit 269 times | [step3_mem_final_xcelium.txt](results/step3_mem_final_xcelium.txt) |
| 3D3 | 39 planted bugs, one at a time | **39 of 39 caught** | [step3_mem_bugs_xcelium.txt](results/step3_mem_bugs_xcelium.txt) |
| 3F | The same bugs, checker on, with the time of the first error | 39 of 39 caught | [step3_mem_bugs_checker_on_xcelium.txt](results/step3_mem_bugs_checker_on_xcelium.txt) |
| 3F | The same bugs, checker **off** | **37 of 39 caught** | [step3_mem_bugs_checker_off_xcelium.txt](results/step3_mem_bugs_checker_off_xcelium.txt) |
| 3F | The same bugs, checker on, on Verilator 5.020 | 38 of 39 caught | [step3_mem_bugs_checker_on_verilator.txt](results/step3_mem_bugs_checker_on_verilator.txt) |
| 3E | FPGA cost, Vivado 2025.2, two chips, 100 MHz | all designs meet timing | [step3_fpga_cost_vivado.txt](results/step3_fpga_cost_vivado.txt) |

**Final run (3D3), end of the log:**

```
Test 26: random writes and reads at the same time (300 + 300 bursts, some wrong on purpose)
  [OK]   memory matches the model after 600 random bursts
Coverage of the random test:
  [COV]  write INCR bursts                    hit 98 times
  [COV]  write FIXED bursts                   hit 102 times
  [COV]  write WRAP bursts                    hit 96 times
  ...
  [COV]  W and R beats in the same clock      hit 1008 times
  [COV]  AR taken while a write is open       hit 269 times
  [COV]  bad write requests (SLVERR)          hit 21 times
  [COV]  WLAST mistakes (SLVERR)              hit 12 times
  [COV]  bad read requests (SLVERR)           hit 16 times
Rule checker (SVA):
  [SVA]  X/Z check on VALID/READY (clocks)        tested 8010 times
  [SVA]  memory: B held while BREADY low          tested 316 times
  [SVA]  memory: R held while RREADY low          tested 1189 times
  [SVA]  memory: W beats counted                  tested 2913 times
  [SVA]  memory: B answers checked                tested 318 times
  [SVA]  memory: R beats checked                  tested 3931 times
  [SVA]  master: W held while WREADY low          tested 389 times
  [SVA]  master: INCR requests checked for 4KB    tested 246 times
  [SVA]  master: AW held while AWREADY low        not reached yet (see note)
  [SVA]  master: AR held while ARREADY low        not reached yet (see note)
  [SVA]  no rule was broken
PASS
```

**Checker demo (`+BREAK_4K`).** The testbench sends one INCR burst from 0xFF8
that crosses 0x1000. The memory stores the data fine, so all 27 data checks
still print [OK]. Only the checker sees it:

```
xmsim: *E,ASRTST (.../axi_mem_sva.sv,221): (time 45 NS) Assertion axi_mem_tb.dut.u_sva.a_aw_4k has failed
[SVA] t=45000 ps: AW: INCR burst crosses a 4KB boundary
  [SVA]  1 rule break(s)
FAIL: 1 error(s)
```

**Waveform 1: WRAP write burst (Test 5)**

![WRAP burst](images/step3_mem_wrap_wave.png)

*WRAP burst from 0x48. The cursor at 880 ns shows beat 3 (50000002) going to
address 0x40: after 0x4C the address wrapped back inside the 16-byte window.*

**Waveform 2: a write and a read at the same time (Test 18)**

![Write and read at the same time](images/step3_mem_rw_same_time_wave.png)

*A 16-beat write to 0x00 and a 16-beat read from 0x80. The AW and AR
handshakes happen in the same clock (13,365 ns). From 13,375 to 13,525 ns a
write beat and a read beat move in every clock: `w_addr` goes 0x00 → 0x3C
while `r_addr` goes 0x80 → 0xBC. The cursor at 13,452 ns shows write data
0x18000008 going to 0x20 and read data 0xF00000E8 coming from 0xA0 in the same
clock. RLAST is high on the last read beat; BVALID rises right after the last
write beat (B handshake at 13,535 ns).*

**Waveform 3: a read the memory does not support (Test 21)**

![SLVERR read](images/step3_mem_slverr_read_wave.png)

*WRAP with 3 beats (ARBURST = 2, ARLEN = 2). On the left, the last beats of
the memory check (F00000FD..FF) come back with RRESP = 0 (OKAY). After the AR
handshake at 16,375 ns the memory still sends all 3 beats, each with
RRESP = 2 (SLVERR) and RDATA = 0. The cursor at 16,402 ns is on the third
beat, where RLAST = 1.*

## 7. Proving the tests work (bug injection)

`sim/bug_inject.py` plants one bug at a time in a copy of the design or the
testbench, runs all 26 tests with the checker, and checks the run ends in
FAIL. The real files are never changed. A bug that still gives PASS would be
a hole in my tests.

**It found one.** On the first try, bug R6 (a read must wait until the write
side is idle) still gave PASS. The memory gave the right data, only slower,
and my tests never started a read *while* a write burst was already running
(in Test 18 both addresses arrive in the same clock). For the DMA this matters:
it reads and writes at the same time. Fix: a new coverage bin, "AR taken while
a write is open". A clean run hits it 269 times; with R6 it is never hit,
so the run ends in FAIL with a HOLE.

Groups: **W** write side (3C1), **R** read side (3C2), **E** error answers
(3D1), **S** protocol rules (3D2), **T** testbench mistakes (3D2).
"Seen by" says who reported it first: the testbench's data checks, the
checker (SVA), or both.

| ID | Planted bug | Seen by | First message (Xcelium) |
|---|---|---|---|
| W1 | WSTRB ignored: every byte is written | testbench | `only bytes 0 and 2 changed: ... lane 1 = bb, expected 00` |
| W2 | WRAP burst address goes up like INCR | testbench | `beats went to 0x48, 0x4C, 0x40, 0x44: ... lane 0 = 10, expected 02` |
| W3 | FIXED burst address goes up like INCR | testbench | `all beats hit 0x30; ... lane 0 = 00, expected 03` |
| W4 | Narrow beats: address always goes up by 4 | testbench | `bytes C0..C3 landed at 0x50..0x53: ... lane 1 = 00, expected c1` |
| W5 | BID not saved (always 0) | both | `B: BID is not the AWID of the burst` |
| W6 | B answer one beat early | both | `B: the answer came before all W beats of the burst` |
| R1 | First read beat taken from the old address | testbench | `Test 11: beat 0 from 0x10, lane 0 = c0, expected c4` |
| R2 | Read burst ignores ARBURST (always INCR) | testbench | `Test 12: beat 1 from 0x30, lane 0 = cd, expected cc` |
| R3 | RID not saved (always 0) | both | `R: RID is not the ARID of the burst` |
| R4 | RLAST never set after the first beat | both | `R: RLAST is not on the last beat` |
| R5 | RDATA changes while RREADY is low | both | `R: RVALID dropped, or RDATA/RID/RRESP/RLAST changed, before RREADY` |
| R6 | Read waits for the write side (no overlap) | testbench | `[HOLE] AR taken while a write is open NEVER hit` |
| E1 | BRESP always OKAY | testbench | `BRESP = OKAY, expected SLVERR` |
| E2 | Bad write still stored | testbench | `Test 19 memory check: ... lane 2 = ad, expected 00` |
| E3 | Reserved burst type accepted | testbench | `BRESP = OKAY, expected SLVERR` |
| E4 | WRAP length not checked | testbench | `BRESP = OKAY, expected SLVERR` |
| E5 | WRAP start alignment not checked | testbench | `BRESP = OKAY, expected SLVERR` |
| E6 | FIXED length not checked | testbench | `BRESP = OKAY, expected SLVERR` |
| E7 | Beat size not checked | testbench | `BRESP = OKAY, expected SLVERR` |
| E8 | Wrong WLAST on the last beat ignored | testbench | `BRESP = OKAY, expected SLVERR` |
| E9 | WLAST error not remembered | testbench | `BRESP = OKAY, expected SLVERR` |
| E10 | Bad read leaks the first beat | testbench | `Test 19 read: beat 0 RDATA = 18000000, expected 0 (error beat)` |
| E11 | Bad read leaks later beats | testbench | `Test 19 read: beat 1 RDATA = 18000002, expected 0 (error beat)` |
| E12 | Bad read cut short (1 beat) | both | `R: RLAST is not on the last beat` |
| E13 | Write error flag never cleared | testbench | `Test 24 memory check: ... lane 0 = e4, expected 00` |
| E14 | WLAST error flag never cleared | testbench | `BRESP = SLVERR, expected OKAY` |
| E15 | Read error never cleared | testbench | `Test 20 memory check: RRESP = SLVERR on beat 0, expected OKAY` |
| E16 | WLAST mistake blocks storing | testbench | `Test 24 memory check: ... lane 0 = e4, expected 00` |
| E17 | SLVERR only on the first read beat | testbench | `Test 19 read: RRESP = OKAY on beat 1, expected SLVERR` |
| S1 | BID changes while B waits | both | `B: BVALID dropped, or BID/BRESP changed, before BREADY` |
| S2 | RLAST one beat early | both | `R: RLAST is not on the last beat` |
| S3 | RID changes during a burst | both | `R: RID is not the ARID of the burst` |
| S4 | BVALID high in reset | both | `reset: BVALID or RVALID is high during reset` |
| S5 | EXOKAY instead of SLVERR | both | `B: BRESP is not OKAY or SLVERR` |
| S6 | W beats taken before the address | both | `W: the memory took a W beat with no burst open` |
| T1 | TB changes WDATA while waiting for WREADY | both | `W: WVALID dropped, or WDATA/WSTRB/WLAST changed, before WREADY` |
| T2 | TB sends an INCR burst across 4KB | **checker only** | `AW: INCR burst crosses a 4KB boundary` |
| T3 | TB ARVALID high in reset | both | `reset: AWVALID, WVALID or ARVALID is high during reset` |
| T4 | TB never sets ARVALID (left as X) | **checker only** | `reset: AWVALID, WVALID or ARVALID is high during reset` |

**Result: caught 39 of 39** (Xcelium 20.09, seed 1;
[step3_mem_bugs_xcelium.txt](results/step3_mem_bugs_xcelium.txt)).

What the table shows:
- The testbench and the checker cover each other. Data bugs (W1–W4,
  R1–R2, most E) are seen by the data checks; timing and protocol bugs
  (S, T) are seen by the checker, usually in the first few clocks.
- T2 and T4 are seen **only** by the checker. The memory stores the right
  data in both cases, so data checks alone would say PASS.
- T4 is caught by the reset rule, not the X check: the rule asks for
  ARVALID = 0 in reset, and an X is not 0. Verilator (2-state, no X) could
  not show this bug; Xcelium (4-state) did.

### What does the checker add? (3F)

I ran the same 39 bugs again with the checker switched off, so only the
testbench was looking.

| Who sees the bug (checker on, Xcelium) | Bugs |
|---|---|
| Testbench only | 23 |
| Both | 14 |
| Checker only | 2 (T2, T4) |

- **Without the checker, 2 bugs get through** (37 of 39): T2, a burst across
  4KB, and T4, an X on ARVALID. In both the data is right and only the rule
  is broken.
- **The checker alone would catch only 16 of 39.** It knows the AXI rules, not
  what the data should be. Both are needed.
- **On rule bugs the checker is often earlier.** Of the 14 bugs that both see,
  it reports 5 earlier, 8 at the same time and 1 later (R5, by 5 ns):

| Bug | Checker reports at | Testbench reports at |
|---|---|---|
| S6: W beats taken before the address | 45 ns | never, only a timeout |
| T1: WDATA changes while waiting for WREADY | 55 ns | 715 ns |
| S4: BVALID high in reset | 5 ns | 45 ns |
| T3: ARVALID high in reset | 5 ns | 45 ns |
| S1: BID changes while B waits | 6,325 ns | 6,355 ns |

- **It also names the broken rule.** For T1 the testbench reports wrong data,
  which looks like a memory bug. The checker says that WDATA changed before
  WREADY came, which points at the real cause: the testbench.
- **Verilator misses T4**, because it has only 0 and 1 and no X.

### What does a checker cost in hardware? (3E)

Our checker is for simulation only. AMD has one that can be built into the
FPGA (AXI Protocol Checker), so I measured how big it is next to our memory.
Vivado 2025.2, each design alone, placed and routed at 100 MHz:

| Design | PYNQ-Z2 (xc7z020) LUT / FF / slack | ZCU104 (xczu7ev) LUT / FF / slack |
|---|---|---|
| `axi_mem` | 211 / 107 / 2.603 ns | 233 / 107 / 7.445 ns |
| AMD checker, all checks | 1273 / 1430 / 2.558 ns | 1224 / 1430 / 6.720 ns |
| AMD checker, light mode | 1025 / 664 / 2.872 ns | 993 / 664 / 6.896 ns |

All six meet 100 MHz (slack is positive). None uses block RAM: Vivado builds
our 256 bytes from LUTs. The full checker needs about 6 times the LUTs and
13 times the flip-flops of the memory it watches (PYNQ-Z2). These numbers come
from the tool; nothing has run on a board yet.

## 8. Problems I hit and how I fixed them

| Problem | Cause | Fix |
|---|---|---|
| Compile stopped with `*F,DLIORG` | The lab account's shared `~/cds.lib` had a broken entry from another user | The project's own `sim/cds.lib` and `sim/hdl.var`, passed with `-cdslib` / `-hdlvar`. Never edit other users' files |
| `-top requires an argument`, `mem.f could not be opened` | New files copied on the Mac never reached the server | Upload, then check with `ls` on the server |
| 322 errors `lane 0 = xx` and a coverage HOLE | Only the new testbench was uploaded; the server still had the old write-only `axi_mem.sv`. `.*` left the read ports unconnected without a word, and `while (!arready)` exits on X | Upload the RTL; read which files xrun recompiled; X checks in the checker now catch this at the first clock |
| 0-byte logs committed | The VS Code SFTP "Download" wrote empty copies; a second download wiped the restore | `scp` both ways; `wc -l docs/results/*.txt` before every commit |
| Server file cut off at 185 of 290 lines | Paste + save upload in VS Code | `scp` upload; compare `wc -l` on Mac and server before running |
| `xrun: command not found` | New login shell | `csh`, then `source setup.csh`, every time |
| Commit message promised a Makefile guard that was not in the file | Committed the older Makefile | Follow-up commit; commit messages must match the code |
| Old files copied over new ones | `cp` from Downloads picked up older versions | `git checkout -- <file>`, then check line counts before using a file |
| `cp xrun.log` said "No such file" | The Makefile runs xrun inside `sim/out/<test>/` | Copy `out/mem/xrun.log` right after each run |
| `before` would not compile | Reserved word (from `solve a before b`) | Renamed to `err_start` |
| Test number used as the AXI ID printed 3 instead of 19 | AXI IDs are 4 bits | Separate `test_no` argument |
| Random bad bursts tripped the 4KB rule | An 8-byte-beat burst could cross 4KB | Halve their length so they stay inside their 128-byte half |

## 9. Interview questions

**Why must a sender never wait for READY before raising VALID?**
If both sides wait for the other, nothing ever moves (deadlock). AXI lets
READY wait for VALID, but never the other way.

**How do you work out the next address of a WRAP burst?**
Window size = beats × bytes per beat (must be 2, 4, 8 or 16 beats). Next
address = window start + ((offset + size) mod window size). From 0x48 with 4
four-byte beats: window 0x40–0x4F, so 0x48, 0x4C, 0x40, 0x44.

**What should a subordinate do with a request it cannot serve?**
Finish the whole burst (all AxLEN+1 beats, RLAST on the last) and answer
SLVERR. Cutting a burst short would hang the master.

**Who is responsible for the 4KB rule?**
The master. The memory just serves addresses; the checker watches the master.

**Why put assertions in a separate file with `bind`?**
The RTL stays clean and synthesizable, the checker can be attached to any
instance, and the same file can be used in formal verification.

**What is the difference between `|->` and `|=>`?**
`a |-> b` checks `b` in the same clock as `a`; `a |=> b` checks it in the next clock.

**Your assertions all passed. Are they really running?**
The checker counts how often each rule was triggered, and a demo run with one
planted 4KB mistake must fail with that rule's name. Both are in the logs.

**Your testbench catches 37 of 39 bugs without the checker. Why keep the checker?**
The 2 missed bugs give the right data and still break an AXI rule, so a data
check cannot see them. On rule bugs the checker also reports earlier and names
the broken rule, which saves debug time.

**Why X checks on VALID and READY?**
An X on a handshake signal behaves like 0 or 1 depending on how the code is
written, so a broken connection can look like slow traffic instead of an error.
