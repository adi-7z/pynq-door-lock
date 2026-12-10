# Source after programming with the matching .ltx file in Hardware Manager.
proc lock_probe {name} {
    set core [get_hw_vios]
    if {[llength $core] != 1} { error "Select the programmed PYNQ-Z2 with one VIO core" }
    foreach probe [get_hw_probes -of_objects $core -filter {TYPE == vio_output}] {
        if {[regexp [format {(^|/)%s(\[[^\]]+\])?$} $name] [get_property NAME $probe]]} {
            return $probe
        }
    }
    error "Missing $name probe. Check the matching .ltx file and VIO nets."
}

proc lock_drive {name value} {
    set probe [lock_probe $name]
    set_property OUTPUT_VALUE $value $probe
    commit_hw_vio $probe
}

proc lock_voice {verified} {
    if {$verified ni {0 1}} {error "Use 1 for pass or 0 for fail"}
    # VIO hardware probes are named probe_out0/1 (verified/valid respectively).
    lock_drive probe_out1 0
    after 100
    lock_drive probe_out0 $verified
    lock_drive probe_out1 1
    after 100
    lock_drive probe_out1 0
}
