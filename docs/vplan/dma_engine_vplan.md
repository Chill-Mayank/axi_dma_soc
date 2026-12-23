# DMA engine: verification plan

| | |
|---|---|
| Block | `dma_engine` (Step 4) |
| Version | 0.1, 23 Dec 2026 |
| Status | **Draft, waiting for review together with the [spec](../spec/dma_engine_uarch.md)** |

This plan says what must be proven, and how, before any RTL exists.
R1 to R16 are the requirements in section 2 of the spec.

## 1. Test setup

```
             start, src, dst, len              AXI                64 KB test memory
 testbench  ----------------------> dma_engine =====================> axi_sub_model
     ^        busy, done, err_*         |        |                        |
     |                            dma_engine_sva  axi_port_sva            |
     +------------------ scoreboard compares all 64 KB <------------------+
```

| Part | What it does |
|---|---|
| `axi_sub_model` (new) | 64 KB test memory. Random waits on every channel, extra delay before read data and B answers, several open bursts, SLVERR or DECERR at a chosen address. Can also act like two "difficult but legal" memories: one takes AW only when WVALID is high, one takes W data before AW |
| Scoreboard (new) | Knows what all 64 KB should hold after the copy. It compares everything, so a write outside the destination is seen too |
| Burst list check (new) | Works out the expected bursts from the formula in the spec and compares every AR and AW with it |
| `axi_port_sva` (new) | AXI rules for a port with several open bursts (rules A1 to A7) |
| `dma_engine_sva` (new) | Rules inside the engine (A8 to A18) |
| `axi_mem` + `axi_mem_sva` (Step 3) | The real memory with its own checker: a small copy with data check, and the speed run |

`axi_mem` cannot be the main test memory: it has 256 bytes and repeats, so a
copy of more than 128 bytes would write over its own source.

## 2. Tests

| ID | Test | Must happen |
|---|---|---|
| T1 | Copy 4 bytes | 1 read beat, 1 write beat, data right |
| T2 | Copy 64 bytes, both addresses lined up to 64 bytes | One 16-beat burst on each side |
| T3 | Copy 256 bytes | Reads and writes overlap |
| T4 | Source crosses a 4KB line | Read burst is split there |
| T5 | Destination crosses a 4KB line | Write burst is split there |
| T6 | All 256 start pairs, 0 to 15 beats before a 4KB line (source x destination), 64 beats each | No hang, data right. **This is the test that fails with a 16-deep FIFO** |
| T7 | Lengths that are not whole bursts (17, 31, 33 beats) | Short last burst, WLAST in the right place |
| T8 | `len_bytes` = 0 | `done`, no error, no bus traffic |
| T9 | Source, destination and length not a multiple of 4 (one at a time) | `err_cfg`, `done`, no bus traffic |
| T10 | `start` again, with other addresses, while busy | Ignored; the first copy ends correctly |
| T11 | Slow memory: long read delay, slow W, slow B | Data right; the limit of 4 waiting writes is reached |
| T12 | Memory that takes AW only when WVALID is high | No hang |
| T13 | Memory that takes W data before AW | Data right |
| T14 | SLVERR on the first, a middle and the last read beat | `err_rd`, clean stop, bad data never written |
| T15 | DECERR on a read | `err_rd`, clean stop |
| T16 | SLVERR on the first and on the last write burst | `err_wr`, clean stop |
| T17 | A read error and a write error in the same copy | Clean stop, at least one error bit |
| T18 | A good copy right after each kind of error | Works; error bits are cleared |
| T19 | Reset in the middle of a copy, then a new copy | VALIDs go to 0; the new copy works |
| T20 | On `axi_mem`: 128 bytes with data check, then 4,096 bytes for speed only | Data right; at most 1,200 clocks |
| T21 | Random: 3,000 copies with random addresses, lengths, delays, errors and bad commands | Data right, no hang |
| T22 | AXI inputs change in the middle of the clock | No AXI output moves before the next clock edge |

## 3. Coverage

A bin that is never hit is a HOLE, and the run fails.

| ID | Bin |
|---|---|
| C1 | Read bursts of 1 beat, 2 to 15 beats, 16 beats |
| C2 | Write bursts of 1 beat, 2 to 15 beats, 16 beats |
| C3 | A read burst that ends exactly on a 4KB line, with more to come |
| C4 | A write burst that ends exactly on a 4KB line, with more to come |
| C5 | All 256 start pairs of T6 |
| C6 | A read burst had to wait for room in the FIFO |
| C7 | A write burst had to wait for data |
| C8 | Two or more read bursts open at once |
| C9 | Four writes waiting for B (the limit) |
| C10 | AR, AW and W each had to wait for READY |
| C11 | All W data of a burst taken before its AW |
| C12 | R and W beats in the same clock |
| C13 | Read error on the first, a middle and the last beat; SLVERR and DECERR |
| C14 | Write error while other writes are still open |
| C15 | An error while ARVALID or AWVALID is waiting |
| C16 | An error while read beats are still on their way |
| C17 | Lengths: 0, 4 bytes, up to 64, up to 256, more |
| C18 | Bad command: source, destination, length |
| C19 | `start` while busy |
| C20 | Reset in the middle of a copy |

## 4. Assertions

Every assertion counts how often it was really tested, as in Step 3. One that
was never tested proves nothing, so it fails the run.

**On the AXI port (`axi_port_sva`):**

| ID | Rule |
|---|---|
| A1 | AR, AW, W: VALID stays up and the payload stays the same until READY |
| A2 | ARVALID, AWVALID and WVALID are 0 in reset |
| A3 | No burst crosses a 4KB line |
| A4 | INCR, 4 bytes per beat, 1 to 16 beats, address a multiple of 4 |
| A5 | WLAST on the last beat and only there; AWLEN + 1 beats in every burst |
| A6 | No X or Z on VALID, READY, or on what a VALID carries |
| A7 | Memory side: R only for an open read, RLAST on the last beat, B only after AW and the last W |

**Inside the engine (`dma_engine_sva`):**

| ID | Rule |
|---|---|
| A8 | No push when the FIFO is full, no pop when it is empty |
| A9 | In RUN: room + beats on their way + beats in the FIFO = `FIFO_DEPTH` |
| A10 | When RVALID is 1, RREADY is already 1 |
| A11 | WVALID rises together with a new AWVALID and stays up until WLAST is taken |
| A12 | After an error, ARVALID and AWVALID do not rise again before `done` |
| A13 | At most 4 writes wait for B |
| A14 | At `done`: nothing open on AXI, FIFO empty |
| A15 | `busy` is 1 from the accepted `start` to `done`; `done` lasts one clock |
| A16 | After a bad command or length 0: no VALID before `done` |
| A17 | `done` comes within a time limit (watchdog) |
| A18 | AXI outputs change only right after a clock edge |

## 5. Which proof covers which requirement

| Requirement | Tests | Coverage | Assertions |
|---|---|---|---|
| R1 copy is exact | T1, T2, T3, T7, T20, T21 | C12, C17 | scoreboard |
| R2 bad command | T9 | C18 | A16 |
| R3 length 0 | T8 | C17 | A16 |
| R4 start while busy | T10 | C19 | A15 |
| R5 legal, longest bursts | T4, T5, T6, T7, T21 | C1, C2, C3, C4 | A3, A4, burst list check |
| R6 room before a read | T11, T21 | C6, C8 | A8, A9, A10 |
| R7 data before a write | T11, T21 | C7 | A5, A8, A11 |
| R8 WVALID never waits for AWREADY | T12, T13 | C10, C11 | A1, A11 |
| R9 at most 4 waiting writes | T11 | C9 | A13 |
| R10 done after the last B | T11, T21 | C9 | A7, A14 |
| R11 stop at an error | T14, T15, T16, T17 | C13, C14, C15, C16 | A12, A14 |
| R12 no hang | T6, T11, T12, T21 | C5 | A17 |
| R13 ready again | T18 | C13, C14 | A14, A15 |
| R14 reset | T19 | C20 | A2, A6 |
| R15 no path from input to output | T22 | - | A18 |
| R16 speed | T20 | - | clocks counted by the testbench |

## 6. Bugs to plant

Same method as Step 3: one bug at a time in a copy of the file, and every run
must FAIL. First list (more will come with the RTL):

| ID | Planted bug |
|---|---|
| BP1 | Planner ignores the 4KB line |
| BP2 | Planner is one beat too long at the 4KB line |
| BP3 | Planner is one beat too short at the 4KB line (legal, but not the longest) |
| BP4 | Next address goes up by the wrong amount |
| BP5 | Last short burst has the wrong length |
| BR1 | Read side forgets the beats that are still on their way |
| BR2 | Room is not given back when a beat leaves the FIFO |
| BR3 | RREADY goes low for one clock in a burst |
| BR4 | Read errors are ignored |
| BR5 | Only SLVERR is seen, DECERR is ignored |
| BR6 | Double bug: a bad beat is stored **and** the stop comes one clock late |
| BW1 | WVALID waits for AWREADY |
| BW2 | Write starts before the whole burst is in the FIFO |
| BW3 | WLAST one beat early |
| BW4 | Fifth write starts while 4 wait for B |
| BW5 | Write errors are ignored |
| BW6 | A new AW replaces one that is still waiting |
| BC1 | `done` before the last B answer |
| BC2 | `done` while read beats are still on their way |
| BC3 | FIFO not emptied after an error |
| BC4 | Error bits not cleared at the next `start` |
| BC5 | `start` accepted while busy |
| BC6 | A length that is not a multiple of 4 is accepted |
| BC7 | Length 0 never says `done` |
| BC8 | New bursts still start after an error |

**Why BR6 is a double bug.** The spec has two locks against bad read data. In
the prototype, storing the bad beat alone changed nothing, because the engine
stops on the same clock edge. Only with both locks broken did bad data reach
the memory, and the test caught it.

## 7. How a run is judged

A run is PASS only if **all** of these are true:

1. The scoreboard and the burst list check found no difference.
2. No assertion failed. The testbench must count assertion failures itself: in
   the prototype one assertion failed and the run still printed PASS.
3. No coverage bin and no assertion was left untested.
4. The watchdog did not fire.

Simulators: Xcelium 20.09 is the main one. Verilator is the second opinion
(it has no X, so A6 needs Xcelium).

## 8. Sign-off list

- [ ] Spec approved
- [ ] Every requirement has passing tests (table in section 5)
- [ ] All tests pass on Xcelium with seeds 1 to 20
- [ ] The same tests pass on Verilator
- [ ] No coverage holes, no untested assertions
- [ ] All planted bugs caught, or explained if a bug has no effect
- [ ] Lint clean (Verilator `-Wall`); every exception is written down
- [ ] Speed: at most 1,200 clocks on `axi_mem` (R16)
- [ ] Logs in `docs/results/`, notes in `docs/step4.md`
- [ ] Tag `v0.4`
