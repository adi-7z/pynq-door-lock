[CmdletBinding()]
param(
    [ValidateSet('Bridge','Compile','Probe','Build','Test','Cpu')][string]$Action = 'Bridge',
    [string]$Bin = 'C:\AMDDesignTools\2026.1\Vivado\bin'
)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
$out = Join-Path $root 'fpga\build\arm'
$xsdb = Join-Path $Bin 'xsdb.bat'
$script = Join-Path $PSScriptRoot 'jtag.tcl'

function Build-ArmElf([string]$SourceName, [string]$Stem) {
    $tools = Join-Path (Split-Path (Split-Path $Bin)) 'tps'
    $cc = Join-Path $tools 'win64\clangd-21.1.8\bin\clang.exe'
    $llvm = Join-Path $tools 'llvm\7.0\win64\bin'
    $srcFile = Join-Path $PSScriptRoot $SourceName
    $objFile = Join-Path $out "$Stem.o"
    $elfFile = Join-Path $out "$Stem.elf"
    & $cc --target=arm-none-eabi -mcpu=cortex-a9 -c $srcFile -o $objFile
    if ($LASTEXITCODE) { throw "ARM assembly failed for $SourceName" }
    & "$llvm\ld.lld.exe" -m armelf -Ttext=0x02000000 -e _start -o $elfFile $objFile
    if ($LASTEXITCODE) { throw "ARM link failed for $Stem.elf" }
}

if ($Action -eq 'Probe') {
    & $xsdb $script
} elseif ($Action -eq 'Compile') {
    New-Item -ItemType Directory -Path $out -Force | Out-Null
    Build-ArmElf 'uart_bridge.S' 'uart_bridge'
    Build-ArmElf 'axis_test.S' 'axis'
    Write-Host "Compiled uart_bridge.elf and axis.elf in $out"
    exit 0
} elseif ($Action -eq 'Build') {
    # A short staging path avoids Vivado's path limit on Windows.
    $stage = Join-Path $env:TEMP ('pynq-' + [guid]::NewGuid().ToString('N').Substring(0,8))
    New-Item -ItemType Directory -Path $stage | Out-Null
    foreach ($file in 'build_arm.tcl','buttons.v','pin_lock.v','arm_lock.v','door_top.v','arm.xdc') {
        Copy-Item -LiteralPath (Join-Path $root "fpga\$file") -Destination $stage
    }
    $previous = $env:LOCK_BUILD
    Push-Location $stage
    try {
        $env:LOCK_BUILD = Join-Path $stage 'out'
        Write-Host "Working in $stage"
        & (Join-Path $Bin 'vivado.bat') -mode batch -source build_arm.tcl
        $result = $LASTEXITCODE
        New-Item -ItemType Directory -Path $out -Force | Out-Null
        foreach ($required in 'door.bit','door.hwh','ps7_init.tcl','timing.rpt') {
            if (!(Test-Path -LiteralPath (Join-Path $env:LOCK_BUILD $required))) {
                throw "Incomplete build. Existing outputs left alone. Check $stage\vivado.log"
            }
        }
        foreach ($file in 'door.bit','door.hwh','ps7_init.tcl','door.xsa','timing.rpt') {
            $source = Join-Path $env:LOCK_BUILD $file
            if (Test-Path -LiteralPath $source) { Copy-Item -LiteralPath $source -Destination $out }
        }
        if ($result -ne 0) { throw "Vivado failed. Inspect $stage\vivado.log" }
        Write-Host "Build output in $out"
    } finally {
        Pop-Location
        $env:LOCK_BUILD = $previous
    }
    exit 0
} else {
    foreach ($file in 'door.bit','door.hwh','ps7_init.tcl','timing.rpt') {
        if (!(Test-Path -LiteralPath (Join-Path $out $file))) { throw "Missing $file. Run Build first." }
    }
    if (!(Select-String -LiteralPath "$out\timing.rpt" -SimpleMatch 'All user specified timing constraints are met' -Quiet)) {
        throw "Timing has not been confirmed."
    }
    [xml]$handoff = Get-Content -LiteralPath "$out\door.hwh" -Raw
    if (!$handoff.SelectSingleNode("//MEMRANGE[@INSTANCE='lock_gpio' and @BASEVALUE='0x41200000']")) {
        throw 'Unexpected GPIO mapping.'
    }
    if ($Action -eq 'Bridge') {
        if ((Test-Path -LiteralPath (Join-Path (Split-Path (Split-Path $Bin)) 'tps\win64\clangd-21.1.8\bin\clang.exe')) -or
            !(Test-Path -LiteralPath (Join-Path $out 'uart_bridge.elf'))) {
            Build-ArmElf 'uart_bridge.S' 'uart_bridge'
        }
        Write-Host 'Programming door.bit and starting Cortex-A9 UART-to-AXI bridge...'
        & $xsdb $script bridge $out
    } elseif ($Action -eq 'Cpu') {
        if ((Test-Path -LiteralPath (Join-Path (Split-Path (Split-Path $Bin)) 'tps\win64\clangd-21.1.8\bin\clang.exe')) -or
            !(Test-Path -LiteralPath (Join-Path $out 'axis.elf'))) {
            Build-ArmElf 'axis_test.S' 'axis'
        }
        Write-Host 'Resetting the board for the CPU0 LED-only test. Voice results are simulated.'
        & $xsdb $script cpu $out
    } else {
        Write-Host 'Resetting the Zynq for an LED-only JTAG test. Voice results will be simulated.'
        & $xsdb $script test $out
    }
}
if ($LASTEXITCODE -ne 0) { throw "XSDB failed with code $LASTEXITCODE" }
