// ============================================================
// File : axi_mem_sva.sv
// What : Automatic rule checker for axi_mem (Part D2).
//        It watches every AXI wire of the memory on every clock
//        and complains the moment a rule is broken.
//        - MEMORY rules: what our design must do
//        - MASTER rules: what the side that drives the memory
//          must do (today the testbench, in Step 4 the DMA)
//        It is attached with "bind" (bottom of this file), so
//        axi_mem.sv itself does not change.
//        Simulation uses it now; the formal tool (Jasper) uses
//        the same rules in Step 9.
// Spec : ARM IHI0022 Issue L - handshake rules, reset rules,
//        burst rules (4KB), read and write responses
// ============================================================
module axi_mem_sva
  import soc_pkg::*;
(
  input logic              clk,
  input logic              rst_n,
  // AW
  input logic [ID_W-1:0]   awid,
  input logic [ADDR_W-1:0] awaddr,
  input logic [7:0]        awlen,
  input logic [2:0]        awsize,
  input logic [1:0]        awburst,
  input logic              awvalid,
  input logic              awready,
  // W
  input logic [DATA_W-1:0] wdata,
  input logic [STRB_W-1:0] wstrb,
  input logic              wlast,
  input logic              wvalid,
  input logic              wready,
  // B
  input logic [ID_W-1:0]   bid,
  input logic [1:0]        bresp,
  input logic              bvalid,
  input logic              bready,
  // AR
  input logic [ID_W-1:0]   arid,
  input logic [ADDR_W-1:0] araddr,
  input logic [7:0]        arlen,
  input logic [2:0]        arsize,
  input logic [1:0]        arburst,
  input logic              arvalid,
  input logic              arready,
  // R
  input logic [ID_W-1:0]   rid,
  input logic [DATA_W-1:0] rdata,
  input logic [1:0]        rresp,
  input logic              rlast,
  input logic              rvalid,
  input logic              rready
);

  // ---------------- Reporting ----------------
  int fails = 0;                       // broken rules seen

  task automatic rule_fail(input string rule);
    fails++;
    if (fails <= 10) $error("[SVA] t=%0t ps: %s", $time, rule);
  endtask

  // ---------------- What the checker remembers ----------------
  // The memory works on one write burst and one read burst at a time,
  // so the checker only needs to remember the burst that is open now.
  logic aw_hs, w_hs, b_hs, ar_hs, r_hs;
  assign aw_hs = awvalid && awready;
  assign w_hs  = wvalid  && wready;
  assign b_hs  = bvalid  && bready;
  assign ar_hs = arvalid && arready;
  assign r_hs  = rvalid  && rready;

  logic [8:0]      w_need, w_got;      // W beats the write burst needs / has given
  logic [ID_W-1:0] w_id;               // AWID of that burst
  logic [8:0]      r_need, r_got;      // R beats the read burst needs / has given
  logic [ID_W-1:0] r_id;               // ARID of that burst

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      w_need <= '0;  w_got <= '0;  w_id <= '0;
      r_need <= '0;  r_got <= '0;  r_id <= '0;
    end else begin
      if (aw_hs) begin                 // a write burst opens
        w_need <= 9'(awlen) + 9'd1;
        w_got  <= '0;
        w_id   <= awid;
      end
      if (w_hs) w_got <= w_got + 9'd1;
      if (ar_hs) begin                 // a read burst opens
        r_need <= 9'(arlen) + 9'd1;
        r_got  <= '0;
        r_id   <= arid;
      end
      if (r_hs) r_got <= r_got + 9'd1;
    end
  end

  // Does an INCR burst cross a 4KB boundary? (one extra bit so the
  // sum cannot overflow past the top of the address space)
  localparam int A1 = ADDR_W + 1;
  function automatic logic crosses_4k(input logic [ADDR_W-1:0] addr,
                                      input logic [7:0]        len,
                                      input logic [2:0]        size);
    logic [A1-1:0] bytes, first, last;
    bytes = A1'(1) << size;                              // bytes per beat
    first = {1'b0, addr} & ~(bytes - 1'b1);              // start, lined up
    last  = first + ((A1'(len) + 1'b1) << size) - 1'b1;  // last byte of the burst
    return (first >> 12) != (last >> 12);                // different 4KB page?
  endfunction

  // ============================================================
  // X CHECK (every clock after reset): VALID and READY must be a
  // clean 0 or 1, and what a VALID carries must not be X either.
  // This is the check that would have caught the stale-file
  // problem of Part C2 at the first clock.
  // ============================================================
  always @(posedge clk) begin
    if (rst_n) begin
      a_x_mem_hs: assert (!$isunknown({awready, wready, bvalid, arready, rvalid}))
        else rule_fail("X: a VALID/READY wire of the memory is X or Z");
      a_x_mst_hs: assert (!$isunknown({awvalid, wvalid, bready, arvalid, rready}))
        else rule_fail("X: a VALID/READY wire of the master is X or Z");
      a_x_b: assert (!bvalid || !$isunknown({bid, bresp}))
        else rule_fail("X: BID or BRESP is X while BVALID is high");
      a_x_r: assert (!rvalid || !$isunknown({rid, rresp, rlast}))
        else rule_fail("X: RID, RRESP or RLAST is X while RVALID is high");
      a_x_aw: assert (!awvalid || !$isunknown({awid, awaddr, awlen, awsize, awburst}))
        else rule_fail("X: the AW request is X while AWVALID is high");
      a_x_w: assert (!wvalid || !$isunknown({wstrb, wlast}))
        else rule_fail("X: WSTRB or WLAST is X while WVALID is high");
      a_x_ar: assert (!arvalid || !$isunknown({arid, araddr, arlen, arsize, arburst}))
        else rule_fail("X: the AR request is X while ARVALID is high");
    end
  end

  // ============================================================
  // MEMORY RULES: our design must keep these
  // ============================================================

  // During reset the memory keeps its VALIDs low
  a_mem_reset: assert property (@(posedge clk)
      !rst_n |-> !bvalid && !rvalid)
    else rule_fail("reset: BVALID or RVALID is high during reset");

  // A B answer stays put until it is taken
  a_b_hold: assert property (@(posedge clk) disable iff (!rst_n)
      bvalid && !bready |=> bvalid && $stable({bid, bresp}))
    else rule_fail("B: BVALID dropped, or BID/BRESP changed, before BREADY");

  // An R beat stays put until it is taken
  a_r_hold: assert property (@(posedge clk) disable iff (!rst_n)
      rvalid && !rready |=> rvalid && $stable({rid, rdata, rresp, rlast}))
    else rule_fail("R: RVALID dropped, or RDATA/RID/RRESP/RLAST changed, before RREADY");

  // The memory takes exactly AWLEN+1 W beats per burst, never one without an address
  a_w_count: assert property (@(posedge clk) disable iff (!rst_n)
      w_hs |-> w_got < w_need)
    else rule_fail("W: the memory took a W beat with no burst open (or one beat too many)");

  // The B answer comes only after ALL W beats of the burst
  a_b_after_w: assert property (@(posedge clk) disable iff (!rst_n)
      bvalid |-> w_got == w_need)
    else rule_fail("B: the answer came before all W beats of the burst");

  // The B answer carries the tag (ID) of its burst
  a_bid: assert property (@(posedge clk) disable iff (!rst_n)
      bvalid |-> bid == w_id)
    else rule_fail("B: BID is not the AWID of the burst");

  // R beats come only for an open read, and never more than ARLEN+1
  a_r_count: assert property (@(posedge clk) disable iff (!rst_n)
      rvalid |-> r_got < r_need)
    else rule_fail("R: RVALID with no read open (or one beat too many)");

  // RLAST is 1 on the last beat, and only there
  a_rlast: assert property (@(posedge clk) disable iff (!rst_n)
      rvalid |-> rlast == (r_got == r_need - 9'd1))
    else rule_fail("R: RLAST is not on the last beat (or is on another beat)");

  // Every R beat carries the tag (ID) of its burst
  a_rid: assert property (@(posedge clk) disable iff (!rst_n)
      rvalid |-> rid == r_id)
    else rule_fail("R: RID is not the ARID of the burst");

  // This memory answers only OKAY or SLVERR (no exclusive access, and
  // DECERR belongs to the interconnect, not to a memory)
  a_bresp: assert property (@(posedge clk) disable iff (!rst_n)
      bvalid |-> (bresp == RESP_OKAY || bresp == RESP_SLVERR))
    else rule_fail("B: BRESP is not OKAY or SLVERR");

  a_rresp: assert property (@(posedge clk) disable iff (!rst_n)
      rvalid |-> (rresp == RESP_OKAY || rresp == RESP_SLVERR))
    else rule_fail("R: RRESP is not OKAY or SLVERR");

  // ============================================================
  // MASTER RULES: the side that drives the memory must keep these
  // ============================================================

  // During reset the master keeps its VALIDs low
  a_mst_reset: assert property (@(posedge clk)
      !rst_n |-> !awvalid && !wvalid && !arvalid)
    else rule_fail("reset: AWVALID, WVALID or ARVALID is high during reset");

  // A request stays put until it is taken
  a_aw_hold: assert property (@(posedge clk) disable iff (!rst_n)
      awvalid && !awready |=> awvalid && $stable({awid, awaddr, awlen, awsize, awburst}))
    else rule_fail("AW: AWVALID dropped, or the request changed, before AWREADY");

  a_w_hold: assert property (@(posedge clk) disable iff (!rst_n)
      wvalid && !wready |=> wvalid && $stable({wdata, wstrb, wlast}))
    else rule_fail("W: WVALID dropped, or WDATA/WSTRB/WLAST changed, before WREADY");

  a_ar_hold: assert property (@(posedge clk) disable iff (!rst_n)
      arvalid && !arready |=> arvalid && $stable({arid, araddr, arlen, arsize, arburst}))
    else rule_fail("AR: ARVALID dropped, or the request changed, before ARREADY");

  // An INCR burst must not cross a 4KB boundary
  // (FIXED and WRAP bursts cannot cross one by their nature)
  a_aw_4k: assert property (@(posedge clk) disable iff (!rst_n)
      awvalid && awburst == BURST_INCR |-> !crosses_4k(awaddr, awlen, awsize))
    else rule_fail("AW: INCR burst crosses a 4KB boundary");

  a_ar_4k: assert property (@(posedge clk) disable iff (!rst_n)
      arvalid && arburst == BURST_INCR |-> !crosses_4k(araddr, arlen, arsize))
    else rule_fail("AR: INCR burst crosses a 4KB boundary");

  // ============================================================
  // HOW OFTEN EACH RULE WAS REALLY TESTED
  // A rule whose trigger never happens proves nothing (like a
  // coverage HOLE), so we count the triggers.
  // ============================================================
  int n_clk = 0, n_b_wait = 0, n_r_wait = 0, n_w_wait = 0, n_aw_wait = 0, n_ar_wait = 0;
  int n_w = 0, n_b = 0, n_r = 0, n_4k = 0;

  always @(posedge clk) begin
    if (rst_n) begin
      n_clk <= n_clk + 1;
      if (bvalid  && !bready)  n_b_wait  <= n_b_wait  + 1;
      if (rvalid  && !rready)  n_r_wait  <= n_r_wait  + 1;
      if (wvalid  && !wready)  n_w_wait  <= n_w_wait  + 1;
      if (awvalid && !awready) n_aw_wait <= n_aw_wait + 1;
      if (arvalid && !arready) n_ar_wait <= n_ar_wait + 1;
      if (w_hs) n_w <= n_w + 1;
      if (b_hs) n_b <= n_b + 1;
      if (r_hs) n_r <= n_r + 1;
      if ((aw_hs && awburst == BURST_INCR) || (ar_hs && arburst == BURST_INCR)) n_4k <= n_4k + 1;
    end
  end

  // One line of the report. Returns 1 if a rule that MUST be tested never was.
  function automatic int show_rule(input string what, input int hits, input bit must);
    if (hits > 0)  $display("  [SVA]  %-40s tested %0d times", what, hits);
    else if (must) $display("  [HOLE] %-40s NEVER tested", what);
    else           $display("  [SVA]  %-40s not reached yet (see note)", what);
    return (hits == 0 && must) ? 1 : 0;
  endfunction

  // Called by the testbench at the end. Prints the report and returns
  // the number of problems: broken rules + memory rules never tested.
  function automatic int report();
    int holes;
    holes = 0;
    $display("Rule checker (SVA):");
    holes += show_rule("X/Z check on VALID/READY (clocks)",     n_clk,     1);
    holes += show_rule("memory: B held while BREADY low",       n_b_wait,  1);
    holes += show_rule("memory: R held while RREADY low",       n_r_wait,  1);
    holes += show_rule("memory: W beats counted",               n_w,       1);
    holes += show_rule("memory: B answers checked",             n_b,       1);
    holes += show_rule("memory: R beats checked",               n_r,       1);
    holes += show_rule("master: W held while WREADY low",       n_w_wait,  1);
    holes += show_rule("master: INCR requests checked for 4KB", n_4k,      1);
    holes += show_rule("master: AW held while AWREADY low",     n_aw_wait, 0);
    holes += show_rule("master: AR held while ARREADY low",     n_ar_wait, 0);
    if (n_aw_wait == 0 || n_ar_wait == 0)
      $display("         note: the testbench never sends a new address while the memory is busy, so these two wait in Step 4 (the DMA will)");
    if (fails == 0) $display("  [SVA]  no rule was broken");
    else            $display("  [SVA]  %0d rule break(s)", fails);
    return fails + holes;
  endfunction

endmodule

// Attach the checker to EVERY axi_mem. ".*" connects each checker
// input to the memory signal with the same name.
bind axi_mem axi_mem_sva u_sva (.*);
