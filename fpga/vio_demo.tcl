# Source in Vivado Hardware Manager with the matching debug probes loaded.
proc lock_probe {name} {
    set core [get_hw_vios]
    if {[llength $core] != 1} { error "Select one programmed board with VIO." }
    set ports [dict create voice_verified probe_out0 voice_valid probe_out1 pin_verified probe_in0 voice_ready probe_in1 unlock probe_in2]
    set port [dict get $ports $name]
    set fallback {}
    foreach probe [get_hw_probes -of_objects $core] {
        set leaf [file tail [get_property NAME $probe]]
        if {$leaf eq $name} { return $probe }
        if {$leaf eq $port} { set fallback $probe }
    }
    if {$fallback ne ""} { return $fallback }
    error "Missing $name probe. Check the .ltx file."
}

proc lock_drive {name value} {
    set probe [lock_probe $name]
    set_property OUTPUT_VALUE $value $probe
    commit_hw_vio $probe
}

proc lock_voice {verified} {
    if {$verified ni {0 1}} {error "Use 1 for pass or 0 for fail"}
    lock_drive voice_valid 0
    lock_drive voice_verified $verified
    lock_drive voice_valid 1
    lock_drive voice_valid 0
}

proc lock_status {} {
    refresh_hw_vio [get_hw_vios]
    foreach name {pin_verified voice_ready unlock} {
        set bit [get_property INPUT_VALUE [lock_probe $name]]
        if {$bit ni {0 1}} {error "Invalid $name reading"}
        set $name $bit
    }
    if {$unlock} {return unlocked}
    if {$pin_verified && $voice_ready} {return ready}
    return locked
}

proc lock_stop {} {
    if {[info exists ::lock_timer]} {after cancel $::lock_timer}
    unset -nocomplain ::lock_timer ::lock_attempt
    if {[info exists ::lock_dir]} {file delete -force [file join $::lock_dir status]}
}

proc lock_poll {} {
    if {[catch {
        set state [lock_status]
        set now [clock milliseconds]
        # A reset and new PIN can reach ready again in just over 2.5 seconds.
        if {$state ne "ready" || $now - $::lock_last > 2000} {set ::lock_attempt -}
        if {$state eq "ready"} {
            if {$::lock_attempt eq "-"} {set ::lock_attempt [clock microseconds]}
            set reply [file join $::lock_dir $::lock_attempt.result]
            if {[file exists $reply]} {
                set fd [open $reply r]
                set decision [string trim [read $fd]]
                close $fd
                file delete $reply
                if {[lock_status] eq "ready"} {lock_voice $decision}
                set state [lock_status]
                if {$state eq "ready"} {error "Board did not acknowledge voice result"}
                set ::lock_attempt -
            }
        }
        set ::lock_last $now
        set tmp [file join $::lock_dir status.tmp]
        set fd [open $tmp w]
        puts $fd "$state $::lock_attempt $now"
        close $fd
        file rename -force $tmp [file join $::lock_dir status]
    } message]} {
        lock_stop
        puts "Door lock bridge stopped: $message"
        return
    }
    set ::lock_timer [after 300 lock_poll]
}

proc lock_start {} {
    lock_stop
    set ::lock_dir [file join $::env(LOCALAPPDATA) PBLVoiceGateWeb vio]
    file mkdir $::lock_dir
    set ::lock_attempt -
    set ::lock_last 0
    lock_drive voice_valid 0
    lock_poll
}
