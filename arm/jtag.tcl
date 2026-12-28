# Run under AMD XSDB. With no arguments this only lists targets.
connect
puts [jtag targets]
puts [targets]
if {![llength $argv]} {disconnect; exit}
if {[llength $argv] != 2 || [lindex $argv 0] ni {test cpu linux}} {
    error "Usage: xsdb jtag.tcl test|cpu|linux <build-directory>"
}
set dir [file normalize [lindex $argv 1]]
set bit [file join $dir door.bit]
set init [file join $dir ps7_init.tcl]
foreach path [list $bit $init] {
    if {![file isfile $path]} {error "Missing $path"}
}
set boot [expr {[lindex $argv 0] eq "linux"}]
set cpu [expr {[lindex $argv 0] eq "cpu"}]
set elf [file join $dir axis.elf]
if {$cpu && ![file isfile $elf]} {error "Missing $elf"}
if {$boot} {
    set kernel [file join $dir zImage]
    set dtb [file join $dir door.dtb]
    foreach {path offset magic limit} [list $kernel 36 18286f01 0x06000000 $dtb 0 d00dfeed 0x200000] {
        if {![file isfile $path] || [file size $path] > $limit} {error "Missing or oversized $path"}
        set fd [open $path rb]
        seek $fd $offset
        set actual [binary encode hex [read $fd 4]]
        close $fd
        if {$actual ne $magic} {error "Invalid file header in $path"}
    }
}
if {[llength [jtag targets -target-properties -filter {name =~ "xc7z020*"}]] != 1} {
    error "Connect exactly one XC7Z020 board"
}
targets -set -filter {name =~ "ARM Cortex-A9*#0"}
rst -system
after 1000
targets -set -filter {name =~ "ARM Cortex-A9*#0"}
stop
fpga -file $bit
source $init
ps7_init
ps7_post_config
if {$cpu} {
    # Only the A9 writes the AXI GPIO during the test. Poll its DDR mailbox.
    set mailbox 0x03000000
    set rc [catch {
        dow $elf
        mwr -force $mailbox 0
        rwr cpsr 0xd3
        rwr pc 0x02000000
        con
        set last 0
        set deadline [expr {[clock seconds]+15}]
        while {1} {
            after 150
            set stage [mrd -force -value $mailbox]
            if {$stage == 3} break
            if {$stage != $last} {
                if {$stage == 1} {
                    puts "CPU0 running. Press BTN0 BTN1 BTN2 BTN2 for rejection."
                } elseif {$stage == 2} {
                    puts "PASS rejection. Press BTN0 BTN1 BTN2 BTN2 again for acceptance."
                } else {
                    error "CPU0 reported unexpected state $stage"
                }
                set last $stage
                set deadline [expr {[clock seconds]+45}]
            }
            if {[clock seconds] >= $deadline} {error "CPU0 timeout at stage $last"}
        }
    } msg]
    if {$rc} {
        catch {stop}
        catch {mwr -force 0x41200000 0}
        catch {disconnect}
        error $msg
    }
    puts "PASS Cortex-A9 DDR and AXI handshake. Relocked."
    disconnect
    exit
}
if {$boot} {
    # Place the compressed kernel above its decompression area and the DTB
    # above the kernel. Both are within the 512 MiB DDR window.
    dow -data $kernel 0x04000000
    dow -data $dtb 0x0c000000
    rwr cpsr 0xd3
    rwr r0 0
    rwr r1 0xffffffff
    rwr r2 0x0c000000
    rwr pc 0x04000000
    con
    puts "Started CPU0. Verify Linux on UART0 at 115200 8N1."
    disconnect
    exit
}
# The board runner checks the HWH base before this test. Scope XSDB's
# per-operation override to GPIO channel 1 writes and channel 2 reads.
proc lock_write {word} {mwr -force 0x41200000 $word}
proc lock_read {} {return [mrd -force -value 0x41200008]}
proc check_pin {verdict} {
    lock_write 0
    after 50
    if {[lock_read] & 7} {error "Reset failed"}
    puts "GPIO reset and status read OK"
    set pin 0x14001a
    lock_write $pin
    puts "Press BTN0 BTN1 BTN2 BTN2 for simulated voice result $verdict"
    set deadline [expr {[clock seconds] + 45}]
    while {1} {
        set state [lock_read]
        if {($state & 7) == 3} break
        if {[clock seconds] >= $deadline} {error "Timed out waiting for PIN"}
        after 100
    }
    set word [expr {$pin | (($state >> 3) << 23) | ($verdict << 21)}]
    lock_write $word
    lock_write [expr {$word | 0x400000}]
    after 10
    set result [lock_read]
    if {($result & 7) != ($verdict ? 5 : 0)} {error "Bad GPIO result $result"}
    puts "PASS simulated voice $verdict"
}
set code [catch {
    puts "Checking AXI GPIO at 0x41200000"
    check_pin 0
    check_pin 1
} why]
set reset_failed [catch {lock_write 0} reset_error]

catch {disconnect}
if {$code} {error $why}
if {$reset_failed} {error "Could not relock: $reset_error"}
puts "PASS AXI handshake. Board relocked."
exit
