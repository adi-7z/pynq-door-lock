$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$toolsDir = "$env:LOCALAPPDATA\PBLTools"
$venv = "$toolsDir\door-lock-web"
$python = "$venv\Scripts\python.exe"
$models = Join-Path $PSScriptRoot 'voice\models'
$stage = Join-Path $models ('.setup-' + [guid]::NewGuid())
New-Item -ItemType Directory -Path $stage -Force | Out-Null

function Fetch($url, $file) {
    Write-Host "Downloading $(Split-Path -Leaf $file)..."
    & curl.exe --fail --location --retry 3 --silent --show-error --output $file $url
    if ($LASTEXITCODE) { throw "Download failed: $url" }
}

function Install-ArchiveModel($name, $url, $required) {
    $dest = Join-Path $models $name
    $missing = @($required | Where-Object { !(Test-Path -LiteralPath (Join-Path $dest $_) -PathType Leaf) })
    if (!$missing.Count) { return }
    $archive = Join-Path $stage ($url.Split('/')[-1])
    Fetch $url $archive
    & tar.exe -xf $archive -C $stage
    if ($LASTEXITCODE) { throw "Could not extract $name" }
    $source = Join-Path $stage $name
    foreach ($item in $required) {
        if (!(Test-Path -LiteralPath (Join-Path $source $item))) { throw "Missing $name/$item" }
    }
    New-Item -ItemType Directory -Path $dest -Force | Out-Null
    Copy-Item "$source\*" -Destination $dest -Recurse -Force
}

try {
    if (![Environment]::Is64BitOperatingSystem) { throw '64-bit Windows is required.' }
    if (!(Test-Path $python)) {
        # uv installs a user-local Python without changing the system Python or PATH.
        $archive = Join-Path $stage 'uv.zip'
        Fetch 'https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip' $archive
        Expand-Archive -LiteralPath $archive -DestinationPath "$stage\uv"
        $uv = (Get-ChildItem "$stage\uv" -Filter uv.exe -Recurse | Select-Object -First 1).FullName
        & $uv venv --managed-python --python 3.11 --seed $venv
        if ($LASTEXITCODE) { throw 'Python environment setup failed.' }
    }
    & $python -m ensurepip --upgrade
    if ($LASTEXITCODE) { throw 'pip setup failed.' }
    & $python -m pip install -r requirements.txt
    if ($LASTEXITCODE) { throw 'Python package installation failed.' }

    $speaker = '3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx'
    $digest = '98DAF9BCF1C8ABF3DB374FEC4C27A5EDA7C58705BB3F180D057B085A72A88BB5'
    if (!(Test-Path "$models\$speaker") -or (Get-FileHash "$models\$speaker").Hash -ne $digest) {
        Fetch "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/$speaker" "$stage\$speaker"
        if ((Get-FileHash "$stage\$speaker").Hash -ne $digest) { throw 'Speaker model checksum failed.' }
        Move-Item "$stage\$speaker" "$models\$speaker" -Force
    }
    $vosk = 'vosk-model-small-en-us-0.15'
    Install-ArchiveModel $vosk "https://alphacephei.com/vosk/models/$vosk.zip" @('am/final.mdl','graph/HCLr.fst','graph/Gr.fst','conf/model.conf','ivector/final.ie')
    $whisper = 'sherpa-onnx-whisper-base.en'
    Install-ArchiveModel $whisper "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/$whisper.tar.bz2" @('base.en-encoder.int8.onnx','base.en-decoder.int8.onnx','base.en-tokens.txt')

    $ngrokDir = "$env:LOCALAPPDATA\ngrok"
    if (!(Test-Path "$ngrokDir\ngrok.exe") -and (Read-Host 'Install optional ngrok for sharing? [y/N]') -eq 'y') {
        Fetch 'https://bin.equinox.io/c/bNyj1mQVY4c/ngrok-v3-stable-windows-amd64.zip' "$stage\ngrok.zip"
        Expand-Archive "$stage\ngrok.zip" -DestinationPath $ngrokDir -Force
        $token = Read-Host 'Your ngrok authtoken (Enter to skip)' -AsSecureString
        if ($token.Length) {
            $credential = New-Object System.Management.Automation.PSCredential('ngrok', $token)
            & "$ngrokDir\ngrok.exe" config add-authtoken $credential.GetNetworkCredential().Password
            if ($LASTEXITCODE) { Write-Warning 'ngrok configuration failed. Local mode is available.' }
        }
    }
} finally {
    $stagePath = (Resolve-Path -LiteralPath $stage).Path
    if ([IO.Path]::GetDirectoryName($stagePath) -eq $models -and [IO.Path]::GetFileName($stagePath) -like '.setup-*') {
        Remove-Item -LiteralPath $stagePath -Recurse -Force
    }
}
