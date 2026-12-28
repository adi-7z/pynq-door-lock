set src [file dirname [file normalize [info script]]]
set out [file normalize [file join $src build arm]]
if {[info exists ::env(LOCK_BUILD)]} {set out [file normalize $::env(LOCK_BUILD)]}
set bundled [file join $::env(XILINX_VIVADO) data boards]
if {[file isdirectory [file join $bundled pynq-z2]]} {
    set_param board.repoPaths [linsert [get_param board.repoPaths] 0 $bundled]
}
create_project -force door_arm $out -part xc7z020clg400-1
set board [lindex [get_board_parts -quiet *:pynq-z2:*] end]
if {$board eq ""} {error "Install the TUL PYNQ-Z2 board files before building"}
set_property board_part $board [current_project]
foreach file {buttons.v pin_lock.v arm_lock.v door_top.v} {add_files [file join $src $file]}
add_files -fileset constrs_1 [file join $src arm.xdc]
set_property top door_top [current_fileset]
create_bd_design door
create_bd_cell -type ip -vlnv xilinx.com:ip:processing_system7:* ps
apply_bd_automation -rule xilinx.com:bd_rule:processing_system7 -config {make_external "FIXED_IO, DDR" apply_board_preset "1"} [get_bd_cells ps]
set_property -dict {CONFIG.PCW_USE_M_AXI_GP0 1 CONFIG.PCW_FPGA0_PERIPHERAL_FREQMHZ 125} [get_bd_cells ps]
create_bd_cell -type ip -vlnv xilinx.com:ip:axi_gpio:* lock_gpio
set_property -dict {CONFIG.C_IS_DUAL 1 CONFIG.C_ALL_OUTPUTS 1 CONFIG.C_ALL_INPUTS_2 1 CONFIG.C_GPIO_WIDTH 32 CONFIG.C_GPIO2_WIDTH 32 CONFIG.C_DOUT_DEFAULT 0x00000000} [get_bd_cells lock_gpio]
apply_bd_automation -rule xilinx.com:bd_rule:axi4 -config {Master "/ps/M_AXI_GP0" Clk_master "/ps/FCLK_CLK0 (125 MHz)" Clk_slave "/ps/FCLK_CLK0 (125 MHz)" Clk_xbar "/ps/FCLK_CLK0 (125 MHz)"} [get_bd_intf_pins lock_gpio/S_AXI]
foreach {pin port} {ps/FCLK_CLK0 clk lock_gpio/s_axi_aresetn resetn} {
    set net [get_bd_nets -of_objects [get_bd_pins $pin]]
    connect_bd_net -net $net [create_bd_port -dir O $port]
}
connect_bd_net [get_bd_pins lock_gpio/gpio_io_o] [create_bd_port -dir O -from 31 -to 0 control]
connect_bd_net [get_bd_pins lock_gpio/gpio2_io_i] [create_bd_port -dir I -from 31 -to 0 status]
assign_bd_address
validate_bd_design
save_bd_design
set bd [get_files door.bd]
set_property synth_checkpoint_mode None $bd
generate_target all $bd
set gen [file join $out door_arm.gen sources_1 bd door]
file copy -force [file join $gen ip door_ps_0 ps7_init.tcl] $out
file copy -force [file join $gen hw_handoff door.hwh] $out
set fd [open [file join $out door.hwh] r]
set hwh [read $fd]
close $fd
if {![regexp {<MEMRANGE [^>]*BASEVALUE="0x41200000"[^>]*INSTANCE="lock_gpio"} $hwh]} {
    error "Unexpected GPIO address. Check the address map before using jtag.tcl."
}
synth_design -top door_top -part xc7z020clg400-1
write_hw_platform -fixed -force -file [file join $out door.xsa]
opt_design
place_design
route_design
report_timing_summary -file [file join $out timing.rpt]
write_checkpoint -force [file join $out routed.dcp]
foreach kind {max min} {
    set path [get_timing_paths -delay_type $kind -max_paths 1]
    if {$path eq "" || [get_property SLACK $path] < 0} {error "Check timing.rpt before programming"}
}
write_bitstream -force [file join $out door.bit]
