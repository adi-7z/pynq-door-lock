$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

$python = "$env:LOCALAPPDATA\PBLTools\door-lock-web\Scripts\python.exe"
$ngrok = "$env:LOCALAPPDATA\ngrok\ngrok.exe"
$localUrl = 'http://127.0.0.1:8517'
$server = $null
$tunnel = $null

function Test-DoorLock {
    try {
        (Invoke-RestMethod "$localUrl/_stcore/health" -TimeoutSec 2) -eq 'ok'
    } catch { $false }
}

function Get-DoorLockTunnel {
    try {
        $info = Invoke-RestMethod 'http://127.0.0.1:4040/api/tunnels' -TimeoutSec 2
        $info.tunnels | Where-Object {
            $_.public_url -like 'https://*' -and $_.config.addr -match '^(https?://)?(127\.0\.0\.1|localhost):8517/?$'
        } | Select-Object -First 1 -ExpandProperty public_url
    } catch {}
}

try {
    if (!(Test-DoorLock)) {
        if (!(Test-Path -LiteralPath $python)) { throw "Python environment missing. See README.md." }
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
    try {
        $publicUrl = Get-DoorLockTunnel
        if (!$publicUrl) {
            if (!(Test-Path -LiteralPath $ngrok)) { throw 'ngrok is missing. See README.md.' }
            Write-Host 'Connecting ngrok...'
            $tunnel = Start-Process -FilePath $ngrok -ArgumentList @(
                'http', $localUrl, '--inspect=false', '--log=stdout', '--log-level=error'
            ) -NoNewWindow -PassThru
            for ($i = 0; $i -lt 30 -and !$publicUrl; $i++) {
                if ($tunnel.HasExited) { throw 'ngrok stopped. Check the error above and your ngrok authentication.' }
                Start-Sleep -Milliseconds 500
                $publicUrl = Get-DoorLockTunnel
            }
            if (!$publicUrl) { throw 'ngrok did not return a public URL.' }
        }
        Write-Host "Share: $publicUrl" -ForegroundColor Green
    } catch {
        Write-Warning $_.Exception.Message
        Write-Host 'You can still present using the local link.'
    }
    Start-Process $localUrl
    [void](Read-Host 'Keep this window open. Press Enter here to stop this launcher')
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
} finally {
    foreach ($process in @($tunnel, $server)) {
        if ($process -and !$process.HasExited) {
            & taskkill.exe /PID $process.Id /T /F | Out-Null
        }
    }
}
