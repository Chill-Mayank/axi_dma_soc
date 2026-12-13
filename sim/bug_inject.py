#!/usr/bin/env python
# ============================================================
# File : sim/bug_inject.py
# What : Bug injection (mutation testing) for the AXI memory.
#        Plants one bug at a time in a COPY of axi_mem.sv or
#        axi_mem_tb.sv, runs the full test, and checks that the
#        test FAILS. A bug that still gives PASS is a hole in
#        the tests. The real files are never changed.
# Use  : cd sim
#        python3 bug_inject.py              (Xcelium, all bugs, checker on)
#        python3 bug_inject.py W1 E8        (only these bugs)
#        python3 bug_inject.py --no-sva     (checker off: testbench only)
#        python3 bug_inject.py --sim verilator --jobs 2
#        python3 bug_inject.py --sim xsim   (Vivado simulator; source
#                 Vivado's settings64.sh first)
#        (--jobs runs bugs in parallel; keep 1 on the Cadence server)
# Out  : sim/out/bugs/<sim>_<sva|tbonly>/<id>/  (one run folder per bug)
#        .../summary.txt (the table printed at the end)
#        .../summary.csv (the same results, for plots)
# Columns: tb_ns / sva_ns = simulation time (ns) of the first
#        testbench / checker error. "end" = found by the end-of-test
#        coverage check ([HOLE]); "timeout" = the testbench watchdog.
#        sec = wall-clock seconds for that run.
# Works with Python 2.7 and Python 3.
# ============================================================
from __future__ import print_function
import os, re, sys, time, subprocess
from multiprocessing.pool import ThreadPool

SIM_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT    = os.path.dirname(SIM_DIR)
PKG     = os.path.join(ROOT, "ip/common/rtl/soc_pkg.sv")
RTL     = os.path.join(ROOT, "ip/mem/rtl/axi_mem.sv")
SVA     = os.path.join(ROOT, "ip/mem/sva/axi_mem_sva.sv")
TB      = os.path.join(ROOT, "ip/mem/tb/axi_mem_tb.sv")
OUT     = os.path.join(SIM_DIR, "out", "bugs")
SEED    = "1"

# ------------------------------------------------------------
# The bugs. Each one: (id, file, what it breaks, [(old, new), ...])
# "old" must appear exactly once in the file, or the script stops.
# Groups: W = write side (3C1), R = read side (3C2),
#         E = error answers (3D1), S = protocol rules the
#         checker must see (3D2), T = testbench mistakes (3D2).
# ------------------------------------------------------------
BUGS = [
 # ---- 3C1: write side ----
 ("W1", "rtl", "WSTRB ignored: every byte is written",
  [("if (wstrb[i]) mem[w_word]", "if (1'b1) mem[w_word]")]),
 ("W2", "rtl", "WRAP burst address goes up like INCR",
  [("BURST_WRAP:  return (addr & ~(total - 1'b1))               // start of the wrap window\n"
    "                        | ((aligned + bytes) & (total - 1'b1));  // + next offset, wrapped",
    "BURST_WRAP:  return aligned + bytes;")]),
 ("W3", "rtl", "FIXED burst address goes up like INCR",
  [("BURST_FIXED: return addr;", "BURST_FIXED: return aligned + bytes;")]),
 ("W4", "rtl", "narrow beats: address always goes up by 4",
  [("default:     return aligned + bytes;", "default:     return aligned + 4;")]),
 ("W5", "rtl", "BID not saved (always 0)",
  [("bid        <= awid;", "bid        <= '0;")]),
 ("W6", "rtl", "B answer one beat early",
  [("if (w_is_last) begin", "if (w_is_last || (w_beat + 8'd1 == w_len)) begin")]),
 # ---- 3C2: read side ----
 ("R1", "rtl", "first read beat taken from the old address",
  [("assign r_word = (rstate == R_IDLE) ? araddr[MEM_ADDR_W-1:LANE_W]", "assign r_word = (rstate == R_IDLE) ? r_next[MEM_ADDR_W-1:LANE_W]")]),
 ("R2", "rtl", "read burst ignores ARBURST (always INCR)",
  [("assign r_next = next_addr(r_addr, r_size, r_len, r_burst);", "assign r_next = next_addr(r_addr, r_size, r_len, BURST_INCR);")]),
 ("R3", "rtl", "RID not saved (always 0)",
  [("rid     <= arid;", "rid     <= '0;")]),
 ("R4", "rtl", "RLAST never set after the first beat",
  [("rlast  <= (r_beat + 1'b1 == r_len);", "rlast  <= 1'b0;")]),
 ("R5", "rtl", "RDATA changes while RREADY is low",
  [("R_DATA: if (r_hs) begin", "R_DATA: if (!r_hs) rdata <= mem[r_word]; else begin")]),
 ("R6", "rtl", "read waits for the write side (no overlap)",
  [("assign arready = (rstate == R_IDLE);", "assign arready = (rstate == R_IDLE) && (wstate == W_IDLE);")]),
 # ---- 3D1: error answers ----
 ("E1", "rtl", "BRESP always OKAY",
  [("bresp  <= (w_bad || w_last_err || wlast_wrong) ? RESP_SLVERR : RESP_OKAY;", "bresp  <= RESP_OKAY;")]),
 ("E2", "rtl", "bad write still stored",
  [("if (w_hs && !w_bad)", "if (w_hs)")]),
 ("E3", "rtl", "reserved burst type accepted",
  [("default:     return 1'b1;                          // 2'b11: reserved", "default:     return 1'b0;")]),
 ("E4", "rtl", "WRAP length not checked",
  [("return !(len == 8'd1 || len == 8'd3 || len == 8'd7 || len == 8'd15)\n                          || ", "return ")]),
 ("E5", "rtl", "WRAP start alignment not checked",
  [("\n                          || ((addr & (bytes - 1'b1)) != '0);   // start not lined up", ";")]),
 ("E6", "rtl", "FIXED length not checked",
  [("return (len > 8'd15);", "return 1'b0;")]),
 ("E7", "rtl", "beat size not checked",
  [("if (size > SIZE_FULL) return 1'b1;", "")]),
 ("E8", "rtl", "wrong WLAST on the last beat ignored",
  [("(w_bad || w_last_err || wlast_wrong)", "(w_bad || w_last_err)")]),
 ("E9", "rtl", "WLAST error not remembered",
  [("if (wlast_wrong) w_last_err <= 1'b1;", "")]),
 ("E10", "rtl", "bad read leaks the first beat",
  [("rdata   <= ar_bad ? '0 : mem[r_word];", "rdata   <= mem[r_word];")]),
 ("E11", "rtl", "bad read leaks later beats",
  [("rdata  <= r_bad ? '0 : mem[r_word];", "rdata  <= mem[r_word];")]),
 ("E12", "rtl", "bad read cut short (1 beat)",
  [("rlast   <= (arlen == 8'd0);", "rlast   <= (arlen == 8'd0) || ar_bad;")]),
 ("E13", "rtl", "write error flag never cleared",
  [("w_bad      <= bad_request(awaddr, awlen, awsize, awburst);", "w_bad      <= w_bad | bad_request(awaddr, awlen, awsize, awburst);")]),
 ("E14", "rtl", "WLAST error flag never cleared",
  [("w_last_err <= 1'b0;                // a new burst starts clean", "")]),
 ("E15", "rtl", "read error never cleared",
  [("rresp   <= ar_bad ? RESP_SLVERR : RESP_OKAY;", "rresp   <= (ar_bad || rresp == RESP_SLVERR) ? RESP_SLVERR : RESP_OKAY;")]),
 ("E16", "rtl", "WLAST mistake blocks storing",
  [("if (w_hs && !w_bad)", "if (w_hs && !w_bad && !w_last_err && !wlast_wrong)")]),
 ("E17", "rtl", "SLVERR only on the first read beat",
  [("rdata  <= r_bad ? '0 : mem[r_word];", "rdata  <= r_bad ? '0 : mem[r_word];\n            rresp  <= RESP_OKAY;")]),
 # ---- 3D2: protocol rules (the checker must name them) ----
 ("S1", "rtl", "BID changes while B waits",
  [("W_RESP: if (b_hs) wstate <= W_IDLE;", "W_RESP: begin bid <= awid; if (b_hs) wstate <= W_IDLE; end")]),
 ("S2", "rtl", "RLAST one beat early",
  [("rlast  <= (r_beat + 1'b1 == r_len);", "rlast  <= (r_beat + 8'd2 >= r_len);")]),
 ("S3", "rtl", "RID changes during a burst",
  [("            r_beat <= r_beat + 1'b1;", "            r_beat <= r_beat + 1'b1;\n            rid    <= arid;")]),
 ("S4", "rtl", "BVALID high in reset",
  [("      wstate     <= W_IDLE;\n      w_addr     <= '0;", "      wstate     <= W_RESP;\n      w_addr     <= '0;")]),
 ("S5", "rtl", "EXOKAY instead of SLVERR",
  [("? RESP_SLVERR : RESP_OKAY;\n            wstate <= W_RESP;", "? RESP_EXOKAY : RESP_OKAY;\n            wstate <= W_RESP;")]),
 ("S6", "rtl", "W beats taken before the address",
  [("assign wready  = (wstate == W_DATA);", "assign wready  = (wstate == W_DATA) || (wstate == W_IDLE);")]),
 # ---- 3D2: testbench (master side) mistakes ----
 ("T1", "tb", "TB changes WDATA while waiting for WREADY",
  [("@(posedge clk); while (!wready) @(posedge clk);  // handshake on this edge",
    "@(posedge clk); while (!wready) begin #1 wdata = ~wdata; @(posedge clk); end")]),
 ("T2", "tb", "TB sends an INCR burst across 4KB",
  [("    $display(\"Test 2: INCR burst, 4 beats from 0x10\");",
    "    for (int n = 0; n < 4; n++) begin beat_data.push_back(n); beat_strb.push_back('1); end\n"
    "    write_burst(1, 'hFF8, 3, SIZE_FULL, BURST_INCR);\n"
    "    $display(\"Test 2: INCR burst, 4 beats from 0x10\");")]),
 ("T3", "tb", "TB ARVALID high in reset",
  [("    arvalid = 0;  rready = 0;\n", "    arvalid = 1;  rready = 0;\n")]),
 ("T4", "tb", "TB never sets ARVALID before the first read (X)",
  [("    arvalid = 0;  rready = 0;\n", "    rready = 0;\n")]),
]

def sim_cmd(sim, sva, rtl, tb, run_dir):
    """Command that compiles (and for Xcelium also runs) the test.
    sva=False leaves the checker file and the SVA_ON define out."""
    if sim == "xrun":
        checker = ["+define+SVA_ON", SVA] if sva else []
        return ["xrun", "-sv", "-timescale", "1ns/1ps", "-licqueue",
                "-nowarn", "DLCVAR", "-nowarn", "DLCPTH", "-svseed", SEED,
                "-cdslib", os.path.join(SIM_DIR, "cds.lib"),
                "-hdlvar", os.path.join(SIM_DIR, "hdl.var"),
                PKG, rtl] + checker + [tb,
                "-top", "axi_mem_tb", "-l", "xrun.log"]
    # verilator: build here, the run is done by run_one()
    checker = ["-DSVA_ON", SVA] if sva else []
    return ["verilator", "--binary", "--timing", "--assert", "--timescale", "1ns/1ps",
            "-Wno-fatal", "-Wno-WIDTH", "-Wno-UNUSED",
            "--top-module", "axi_mem_tb", "-Mdir", os.path.join(run_dir, "obj"),
            "-o", "simv", PKG, rtl] + checker + [tb]

def xsim_cmds(sva, rtl, tb):
    """Vivado simulator: compile (xvlog), elaborate (xelab), run (xsim)."""
    checker = ["-d", "SVA_ON", SVA] if sva else []
    return [["xvlog", "--sv", PKG, rtl] + checker + [tb],
            ["xelab", "axi_mem_tb", "-s", "bugsim", "--timescale", "1ns/1ps"],
            ["xsim", "bugsim", "-R", "-sv_seed", SEED]]

def run_one(sim, sva, rtl, tb, run_dir):
    """Run the full test once. Returns (all printed lines, wall seconds)."""
    start = time.time()
    if sim == "xsim":
        out = ""
        for cmd in xsim_cmds(sva, rtl, tb):
            p = subprocess.Popen(cmd, cwd=run_dir, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            out += p.communicate()[0].decode("utf-8", "replace")
            if p.returncode != 0 and cmd[0] != "xsim":
                break                          # compile error: no run
        with open(os.path.join(run_dir, "run.txt"), "w") as log:
            log.write(out)
        return out.splitlines(), time.time() - start
    with open(os.path.join(run_dir, "run.txt"), "w") as log:
        p = subprocess.Popen(sim_cmd(sim, sva, rtl, tb, run_dir), cwd=run_dir,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        out = p.communicate()[0].decode("utf-8", "replace")
        if sim == "verilator" and p.returncode == 0:
            p = subprocess.Popen([os.path.join(run_dir, "obj", "simv"), "+verilator+error+limit+1000"],
                                 cwd=run_dir, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            out += p.communicate()[0].decode("utf-8", "replace")
        log.write(out)
    return out.splitlines(), time.time() - start

T_PS = re.compile(r"t=(\d+) ps")

def first_time(msg):
    """Time of an error message: ns from 't=... ps', else 'end' or 'timeout'."""
    if not msg:
        return "-"
    m = T_PS.search(msg)
    if m:
        return str(int(m.group(1)) // 1000)
    return "timeout" if "timeout" in msg else "end"

def judge(lines):
    """Verdict, who saw the bug, first messages and their times."""
    verdict = "NO RESULT"                    # e.g. a compile error
    for l in reversed(lines):
        if l.startswith("PASS") or l.startswith("FAIL"):
            verdict = "PASS" if l.startswith("PASS") else "FAIL"
            break
    tb_msg  = next((l.strip() for l in lines if "[FAIL]" in l or "[HOLE]" in l or "FAIL: timeout" in l), "")
    sva_msg = next((l.strip() for l in lines if "[SVA] t=" in l), "")
    sva_msg = sva_msg[sva_msg.find("[SVA] t="):]      # Verilator adds its own prefix
    if tb_msg and sva_msg: seen = "both"
    elif sva_msg:          seen = "checker"
    elif tb_msg:           seen = "testbench"
    else:                  seen = "-"
    return {"verdict": verdict, "seen": seen, "msg": sva_msg or tb_msg,
            "tb_ns": first_time(tb_msg), "sva_ns": first_time(sva_msg)}

def plant(bug, rtl_text, tb_text, base):
    """Write one bug into a copy of its file. Returns (rtl, tb, run_dir)."""
    bid, which, what, edits = bug
    text = rtl_text if which == "rtl" else tb_text
    for old, new in edits:
        if text.count(old) != 1:
            raise SystemExit("STOP: bug %s does not match the file (found %d times): %r"
                             % (bid, text.count(old), old[:60]))
        text = text.replace(old, new)
    run_dir = os.path.join(base, bid)
    if not os.path.isdir(run_dir):
        os.makedirs(run_dir)
    fname = os.path.join(run_dir, "axi_mem.sv" if which == "rtl" else "axi_mem_tb.sv")
    with open(fname, "w") as f:
        f.write(text)
    return (fname if which == "rtl" else RTL), (fname if which == "tb" else TB), run_dir

def main():
    args = sys.argv[1:]
    sim, jobs, sva = "xrun", 1, True
    if "--sim" in args:
        i = args.index("--sim"); sim = args[i + 1]; del args[i:i + 2]
    if "--jobs" in args:
        i = args.index("--jobs"); jobs = int(args[i + 1]); del args[i:i + 2]
    if "--no-sva" in args:
        args.remove("--no-sva"); sva = False
    chosen = [b for b in BUGS if not args or b[0] in args]
    base = os.path.join(OUT, "%s_%s" % (sim, "sva" if sva else "tbonly"))
    if not os.path.isdir(base):
        os.makedirs(base)
    rtl_text = open(RTL).read()
    tb_text  = open(TB).read()

    rows = []
    csv  = ["id,group,bug,result,seen_by,tb_ns,sva_ns,sec,first_message"]
    def report(line):
        print(line); sys.stdout.flush(); rows.append(line)

    report("Bug injection for axi_mem (Step 3): simulator %s, seed %s, checker %s"
           % (sim, SEED, "ON" if sva else "OFF (testbench only)"))
    report("Each bug is planted in a copy of the file; the real files are not changed.")
    base_dir = os.path.join(base, "baseline")
    if not os.path.isdir(base_dir):
        os.makedirs(base_dir)
    lines, sec = run_one(sim, sva, RTL, TB, base_dir)
    r = judge(lines)
    report("Baseline (no bug): %s  (%.0f s)" % (r["verdict"], sec))
    if r["verdict"] != "PASS":
        report("STOP: the clean design must PASS first. See %s/run.txt" % base_dir)
        sys.exit(1)

    planted = [plant(b, rtl_text, tb_text, base) for b in chosen]   # all edits checked first
    def work(i):
        rtl, tb, run_dir = planted[i]
        lines, sec = run_one(sim, sva, rtl, tb, run_dir)
        return judge(lines), sec

    report("")
    report("%-4s %-44s %-7s %-9s %8s %8s %4s  %s" % ("id", "planted bug", "result", "seen by",
                                                    "tb_ns", "sva_ns", "sec", "first message"))
    caught = 0
    pool = ThreadPool(max(1, jobs))
    for i, (r, sec) in enumerate(pool.imap(work, range(len(chosen)))):
        bid, which, what, edits = chosen[i]
        ok = (r["verdict"] == "FAIL")
        caught += ok
        result = "CAUGHT" if ok else ("MISSED" if r["verdict"] == "PASS" else "BROKEN")
        report("%-4s %-44s %-7s %-9s %8s %8s %4.0f  %s" % (bid, what[:44], result, r["seen"],
               r["tb_ns"], r["sva_ns"], sec, r["msg"][:90]))
        csv.append(",".join([bid, bid.rstrip("0123456789"), '"%s"' % what, result, r["seen"],
                             r["tb_ns"], r["sva_ns"], "%.1f" % sec,
                             '"%s"' % r["msg"].replace('"', "'")]))
    pool.close()

    report("")
    report("Caught %d of %d planted bugs" % (caught, len(chosen)))
    with open(os.path.join(base, "summary.txt"), "w") as f:
        f.write("\n".join(rows) + "\n")
    with open(os.path.join(base, "summary.csv"), "w") as f:
        f.write("\n".join(csv) + "\n")
    sys.exit(0 if caught == len(chosen) else 1)

if __name__ == "__main__":
    main()
