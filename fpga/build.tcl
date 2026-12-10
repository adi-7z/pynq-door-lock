set src [file dirname [file normalize [info script]]]
set out [file join $src build]
create_project -force door_lock $out -part xc7z020clg400-1
add_files [list [file join $src pin_lock.v] [file join $src pynq_z2_top.v]]
add_files -fileset constrs_1 [file join $src pynq_z2.xdc]
add_files -fileset sim_1 [file join $src tb_pin_lock.v]
set_property top pynq_z2_top [get_filesets sources_1]
set_property top tb_pin_lock [get_filesets sim_1]
create_ip -name vio -vendor xilinx.com -library ip -module_name vio_lock
set_property -dict {
    CONFIG.C_NUM_PROBE_IN 4
    CONFIG.C_NUM_PROBE_OUT 5
    CONFIG.C_PROBE_IN0_WIDTH 1
    CONFIG.C_PROBE_IN1_WIDTH 1
    CONFIG.C_PROBE_IN2_WIDTH 1
    CONFIG.C_PROBE_IN3_WIDTH 4
    CONFIG.C_PROBE_OUT0_WIDTH 2
    CONFIG.C_PROBE_OUT1_WIDTH 1
    CONFIG.C_PROBE_OUT2_WIDTH 1
    CONFIG.C_PROBE_OUT3_WIDTH 1
    CONFIG.C_PROBE_OUT4_WIDTH 1
} [get_ips vio_lock]
generate_target all [get_ips vio_lock]
launch_runs synth_1 -jobs 2
wait_on_run synth_1
if {[get_property PROGRESS [get_runs synth_1]] ne "100%"} {
    error "Synthesis failed. Inspect the Vivado run log."
}
launch_runs impl_1 -to_step write_bitstream -jobs 2
wait_on_run impl_1
set bit [file join $out door_lock.runs impl_1 pynq_z2_top.bit]
if {[get_property PROGRESS [get_runs impl_1]] ne "100%" || ![file exists $bit]} {
    error "Bitstream build failed. Inspect the Vivado run log."
}
open_run impl_1
write_debug_probes -force [file join [file dirname $bit] debug_nets.ltx]
puts "Bitstream: $bit"
