# Local EFE3 playback only. Never scans or connects to a Bluetooth device.
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path "$PSScriptRoot/../..").Path
$base = "$repo/agent/local/artifacts"
$original = "$base/bigrun-preflight/diagnostics/SRPBigRun-cda1ba7d9cb34bcba7eadf41f1b0f8ad/bluetooth.pcapng"
$python = "$repo/agent/local/venvs/bigrun/Scripts/python.exe"
$execution = "$repo/agent/tasks/T-01/execution"
$exe = "$repo/human/deliverables/bigrun-connector/BigRun-Connector.exe"
if (Get-NetUDPEndpoint -LocalPort 5005 -ErrorAction SilentlyContinue) { throw 'UDP 5005 is in use; close the existing receiver first.' }
$dir = (New-Item -ItemType Directory "$base/bigrun-replay-$([guid]::NewGuid().ToString('N'))").FullName
& "$repo/agent/local/tools/bigrun-trace/tshark/tshark.exe" -r $original -Y 'frame.number > 101 && frame.number < 3366 && btatt.handle == 0x002d && btatt.opcode == 0x1b' -T fields -e frame.time_relative -e btatt.value | Set-Content "$dir/efe3.tsv" -Encoding utf8
if ($LASTEXITCODE -or (Get-Content "$dir/efe3.tsv").Count -ne 2976) { throw 'Unexpected capture slice' }
& $python "$execution/package_bigrun_workbench.py" --out "$dir/replay.toe"
if ($LASTEXITCODE) { throw 'TOE packaging failed' }
$saved = $env:SRP_BIGRUN_REPLAY_RECEIPT
try {
    $env:SRP_BIGRUN_REPLAY_RECEIPT = "$dir/td.jsonl"
    $td = Start-Process 'D:/TouchDesigner/bin/TouchDesigner.exe' -ArgumentList "`"$dir/replay.toe`"" -PassThru
} finally { $env:SRP_BIGRUN_REPLAY_RECEIPT = $saved }
try {
    $until = [datetime]::UtcNow.AddSeconds(60)
    while (!(Get-NetUDPEndpoint -LocalPort 5005 -OwningProcess $td.Id -ErrorAction SilentlyContinue)) {
        if ($td.HasExited -or [datetime]::UtcNow -gt $until) { throw 'TD receiver did not start' }
        Start-Sleep -Milliseconds 300
    }
    Start-Sleep -Seconds 2
    $p = Start-Process $exe -ArgumentList "--replay-ble `"$dir/efe3.tsv`" `"$dir/run`"" -WindowStyle Hidden -Wait -PassThru
    if ($p.ExitCode) { throw 'EXE playback failed' }
    Start-Sleep -Seconds 1
    & $python "$execution/check_bigrun_forward.py" $dir
    if ($LASTEXITCODE) { throw "Forwarding mismatch: $dir" }
    Write-Output "$dir/comparison.json"
} finally { if (!$td.HasExited) { $null = $td.CloseMainWindow() } }
