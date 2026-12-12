# ============================================================
# File : fpga/synth/fpga_numbers.tcl
# What : FPGA cost numbers for the paper (no board needed).
#        For each chip it builds, alone (out of context, 100 MHz):
#          axi_mem   our AXI4 memory
#          pc_full   AMD AXI Protocol Checker (PG101), all checks
#          pc_light  the same checker, LIGHT_WEIGHT mode
#        Each design is synthesized, placed and routed.
#        Chips: PYNQ-Z2 (xc7z020) and ZCU104 (xczu7ev).
# Use  : cd fpga/synth
#        vivado -mode batch -nolog -nojournal -source fpga_numbers.tcl
# Out  : RESULT lines at the end (paste them), plus reports in
#        out/<part>/<design>/utilization.txt and timing.txt
#        A failed design prints "FAILED" and the others still run.
# ============================================================
set parts  {xc7z020clg400-1 xczu7ev-ffvc1156-2-e}
if {[info exists ::env(PARTS)]} { set parts $::env(PARTS) }   ;# e.g. PARTS=xczu7ev-ffvc1156-2-e
set here   [file normalize [file dirname [info script]]]
set root   [file normalize [file join $here .. ..]]
set period 10.000

# Read LUT / FF / BRAM / worst slack from the routed design
proc numbers {part design dir} {
    file mkdir $dir
    report_utilization    -file [file join $dir utilization.txt]
    report_timing_summary -file [file join $dir timing.txt]
    set u [report_utilization -return_string]
    set lut "?"; set ff "?"; set bram "?"
    regexp {\|\s*(?:Slice|CLB) LUTs\*?\s*\|\s*(\d+)} $u -> lut
    regexp {\|\s*(?:Slice|CLB) Registers\*?\s*\|\s*(\d+)} $u -> ff
    regexp {\|\s*Block RAM Tile\*?\s*\|\s*([\d.]+)} $u -> bram
    set wns [get_property SLACK [get_timing_paths -max_paths 1 -nworst 1 -setup]]
    return [format "RESULT %-22s %-8s LUT=%-5s FF=%-5s BRAM=%-4s WNS=%s ns" \
            $part $design $lut $ff $bram $wns]
}

# Put a 100 MHz clock on the clock port (unless the IP already has one).
# HD.CLK_SRC tells the placer the clock comes from a global clock
# buffer, as it would inside a real chip design.
proc add_clock {name period} {
    set clk [get_ports -quiet $name]
    if {[llength $clk] == 0} { set clk [lindex [get_ports -quiet -filter {NAME =~ "*clk*"}] 0] }
    if {[llength [get_clocks -quiet -of_objects $clk]] == 0} {
        create_clock -name clk -period $period $clk
    }
    # UltraScale+ (ZCU104) needs a BUFGCE site, 7-series (PYNQ-Z2) a BUFGCTRL site.
    # Site numbers do not start at 0 on every chip (ZCU104: BUFGCE_X0Y100), so take the first one Vivado lists.
    foreach pat {BUFGCE_X* BUFGCTRL_X*} {
        set site [lindex [lsort [get_sites -quiet $pat]] 0]
        if {$site eq ""} continue
        catch {set_property HD.CLK_SRC $site $clk}
        if {[get_property HD.CLK_SRC $clk] ne ""} break
    }
    puts "CLOCK [get_property NAME $clk] HD.CLK_SRC=[get_property HD.CLK_SRC $clk]"
}

proc implement {} { opt_design; place_design; route_design }

proc close_all {} {
    catch {close_design}
    for {set i 0} {$i < 3} {incr i} { if {[catch {close_project}]} break }
}

# Our memory
proc run_mem {part root here period} {
    create_project -in_memory -part $part
    read_verilog -sv [file join $root ip/common/rtl/soc_pkg.sv]
    read_verilog -sv [file join $root ip/mem/rtl/axi_mem.sv]
    synth_design -top axi_mem -part $part -mode out_of_context
    add_clock clk $period
    implement
    set r [numbers $part axi_mem [file join $here out $part axi_mem]]
    close_all
    return $r
}

# AMD AXI Protocol Checker, set up for our bus: AXI4, 32-bit address,
# 32-bit data, 4-bit ID, read + write. mode = full or light.
proc run_pc {part mode here period} {
    set name  pc_$mode
    set ipdir [file join $here out $part ip]
    file mkdir $ipdir
    file delete -force [file join $ipdir $name]
    create_project -in_memory -part $part
    create_ip -name axi_protocol_checker -vendor xilinx.com -library ip \
              -module_name $name -dir $ipdir
    set lw [expr {$mode eq "light" ? 1 : 0}]
    set_property -dict [list CONFIG.PROTOCOL {AXI4} CONFIG.READ_WRITE_MODE {READ_WRITE} \
                             CONFIG.ADDR_WIDTH {32} CONFIG.DATA_WIDTH {32} \
                             CONFIG.ID_WIDTH {4} CONFIG.LIGHT_WEIGHT $lw] [get_ips $name]
    generate_target all [get_ips $name]
    synth_ip [get_ips $name]
    close_all
    open_checkpoint [file join $ipdir $name $name.dcp]
    add_clock aclk $period
    implement
    set r [numbers $part $name [file join $here out $part $name]]
    close_all
    return $r
}

set results [list "RESULT Vivado [version -short], clock period $period ns (100 MHz)"]
foreach part $parts {
    if {[catch {run_mem $part $root $here $period} r]} { set r "RESULT $part axi_mem FAILED: $r"; close_all }
    lappend results $r
    foreach mode {full light} {
        if {[catch {run_pc $part $mode $here $period} r]} { set r "RESULT $part pc_$mode FAILED: $r"; close_all }
        lappend results $r
    }
}
puts "\n==================== FPGA numbers ===================="
foreach r $results { puts $r }
puts "======================================================="
