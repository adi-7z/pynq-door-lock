$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

$python = "$env:LOCALAPPDATA\PBLTools\door-lock-web\Scripts\python.exe"
$localUrl = 'http://127.0.0.1:8517'
$server = $null

function Test-DoorLock {
    try {
        (Invoke-RestMethod "$localUrl/_stcore/health" -TimeoutSec 2) -eq 'ok'
    } catch { $false }
}

try {
    if (!(Test-DoorLock)) {
        if (!(Test-Path -LiteralPath $python)) { throw "Python environment missing. Run Setup Door Lock.bat first." }
        & $python -c "import cryptography, serial" 2>$null
        if ($LASTEXITCODE -ne 0) {
            Write-Host 'Installing UART bridge dependencies...'
            & $python -m pip install "cryptography>=42.0.0" "pyserial==3.5"
            if ($LASTEXITCODE -ne 0) { throw "Could not install pyserial/cryptography. Run Setup Door Lock.bat." }
        }
        Write-Host 'Starting Door Lock...'
        $server = Start-Process -FilePath $python -ArgumentList @(
            '-B', '-m', 'streamlit', 'run', 'voice/web_app.py',
            '--server.address', '127.0.0.1', '--server.port', '8517',
            '--server.headless', 'true', '--server.maxUploadSize', '2',
            '--browser.gatherUsageStats', 'false'
        ) -NoNewWindow -PassThru
        for ($i = 0; $i -lt 30 -and !(Test-DoorLock); $i++) {
            if ($server.HasExited) { throw "Streamlit stopped. See the error above." }
            Start-Sleep -Milliseconds 500
        }
        if (!(Test-DoorLock)) { throw 'Door Lock did not start.' }
    }

    Write-Host "Local: $localUrl"
    Write-Host 'Phone access (optional): run "ngrok http 8517" manually.'
    Write-Host 'FPGA tip: With PYNQ-Z2 connected in JTAG mode, run .\arm\board.ps1 Bridge before connecting in the app.'
    Start-Process $localUrl
    [void](Read-Host 'Keep this window open. Press Enter here to stop this launcher')
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
} finally {
    if ($server -and !$server.HasExited) {
        & taskkill.exe /PID $server.Id /T /F | Out-Null
    }
}
