# Windows host/controller tracing; does not open a second BLE connection.
[CmdletBinding()]
param(
    [ValidateSet('Capture','Analyze')][string]$Mode = 'Capture',
    [ValidateRange(15,600)][int]$Seconds = 180,
    [string]$Log,
    [string]$DataRoot = (Join-Path $PSScriptRoot '../local/artifacts/bigrun-preflight')
)
$ErrorActionPreference = 'Stop'
$tools = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../local/tools/bigrun-trace'))
$profileFile = Join-Path $tools 'BluetoothStack.wprp'
$parser = Join-Path $tools 'BTETLParse.exe'
$logDir = Join-Path $DataRoot 'connector-logs'
$outputBase = Join-Path $DataRoot 'diagnostics'
function Utc($value) { ([datetimeoffset]$value).UtcDateTime }
function Stamp([datetime]$value) { $value.ToUniversalTime().ToString('o') }
function Report([IO.FileInfo]$file, [string]$dir) {
    $rows = @(Get-Content -LiteralPath $file.FullName -Encoding UTF8 | ForEach-Object { ConvertFrom-Json $_ })
    if (!$rows.Count) { throw "Empty timeline: $file" }
    $first = Utc $rows[0].utc
    $last = Utc $rows[-1].utc
    $events = [Collections.Generic.List[object]]::new()
    function Entry($when,$source,$attempt,$event,$detail) {
        $events.Add([pscustomobject]@{utc=Stamp $when; source=$source; attempt=$attempt; event=$event; detail=$detail})
    }
    foreach ($row in $rows) {
        Entry (Utc $row.utc) $row.source $row.attempt $row.event ($row | ConvertTo-Json -Depth 6 -Compress)
        if ($row.event -ne 'segment_created') { continue }
        if ($row.archive -notmatch '^[a-f0-9]{64}$') { throw "Unexpected archive id" }
        $l1 = Join-Path $DataRoot "sessions/$($row.archive)/l1"
        foreach ($chunk in Get-ChildItem -LiteralPath $l1 -Filter '*.jsonl') {
            foreach ($line in Get-Content -LiteralPath $chunk.FullName -Encoding UTF8) {
                $rec = $line | ConvertFrom-Json
                if ($rec.record_type -notin 'bigrun_gatt','session_summary','bigrun_notification') { continue }
                if ($rec.record_type -eq 'bigrun_notification' -and $rec.payload.decoded_kind -ne 'config') { continue }
                # P-02 and connector timestamps share the host monotonic clock.
                $when = (Utc $row.utc).AddTicks([long](($rec.recorded_monotonic_ns - $row.monotonic_ns) / 100))
                Entry $when 'P-02' $row.attempt $rec.record_type ($rec.payload | ConvertTo-Json -Depth 8 -Compress)
            }
        }
    }
    foreach ($channel in 'System','Microsoft-Windows-Kernel-PnP/Configuration') {
        try {
            $osEvents = Get-WinEvent -FilterHashtable @{LogName=$channel;StartTime=$first.ToLocalTime();EndTime=$last.ToLocalTime()}
        } catch {
            if ($_.FullyQualifiedErrorId -like 'NoMatchingEventsFound*') { continue }
            throw
        }
        foreach ($ev in $osEvents) {
            if ($ev.ProviderName -notmatch 'Bluetooth|BTH|USB|Kernel-PnP|Kernel-Power|Power-Troubleshooter') { continue }
            Entry $ev.TimeCreated $ev.ProviderName '' "id=$($ev.Id);record=$($ev.RecordId)" $ev.Message
        }
    }
    $null = New-Item -ItemType Directory -Force -Path $dir
    $events | Sort-Object utc | Export-Csv (Join-Path $dir 'timeline.csv') -Encoding UTF8 -NoTypeInformation
    $groups = $rows | Group-Object attempt | ForEach-Object {
        $end = $_.Group | Where-Object event -eq segment_ended | Select-Object -Last 1
        $adv = $_.Group | Where-Object event -eq recovery_advertisement | Select-Object -Last 1
        $tail = $_.Group[-1]
        [pscustomobject]@{attempt=$_.Name; broadcast=$adv.found; last_event=$tail.event;
            phase=$end.phase; gatt=$end.gatt_connected; packets=if($end){$end.counts|ConvertTo-Json -Compress}
            error=if($end){$end.error}else{$tail.error};
            last_packet_to_segment_end_s=if($end.last_data_ns){[math]::Round(($end.monotonic_ns-$end.last_data_ns)/1e9,3)}}
    }
    $groups | Export-Csv (Join-Path $dir 'attempts.csv') -Encoding UTF8 -NoTypeInformation
    $groups | Format-Table attempt,broadcast,phase,gatt,packets,last_event -AutoSize | Out-Host
    Write-Host "Timeline: $dir"
}
if ($Mode -eq 'Analyze') {
    $file = if ($Log) { Get-Item -LiteralPath $Log } else { Get-ChildItem $logDir -Filter '*.jsonl' | Sort-Object LastWriteTime -Descending | Select-Object -First 1 }
    if (!$file) { throw 'No connector timeline available.' }
    Report $file (Join-Path $outputBase $file.BaseName)
    return
}
$principal = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if (!$principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Capture requires administrator PowerShell. No trace was started.'
}
if (!(Test-Path -LiteralPath $profileFile) -or !(Test-Path -LiteralPath $parser)) { throw "Missing BluetoothStack.wprp or BTETLParse.exe in $tools" }
$instance = 'SRPBigRun-' + [guid]::NewGuid().ToString('N')
$dir = (New-Item -ItemType Directory -Path (Join-Path $outputBase $instance)).FullName
$etl = Join-Path $dir 'bluetooth.etl'
$start = [datetime]::UtcNow
& wpr.exe -start "${profileFile}!BluetoothStack" -filemode -instancename $instance
if ($LASTEXITCODE) { throw "WPR start failed ($LASTEXITCODE); no session stopped." }
try {
    Write-Host "Tracing for $Seconds seconds. Now scan and connect ONCE in BigRun Connector. Leave auto-reconnect on."
    Start-Sleep -Seconds $Seconds
} finally {
    & wpr.exe -stop $etl -instancename $instance
    if ($LASTEXITCODE) { throw "WPR stop failed. Recover only this instance: wpr -stop $etl -instancename $instance" }
}
$stop = [datetime]::UtcNow
$pcap = Join-Path $dir 'bluetooth.pcapng'
& $parser -pcapng $pcap -hci (Join-Path $dir 'bluetooth.hci') $etl
$parserCode = $LASTEXITCODE
$targets = @()
foreach ($file in Get-ChildItem -LiteralPath $logDir -Filter '*.jsonl') {
    if ($file.LastWriteTimeUtc -lt $start) { continue }
    $head = Get-Content -LiteralPath $file.FullName -Encoding UTF8 -TotalCount 1 | ConvertFrom-Json
    if ((Utc $head.utc) -ge $start -and (Utc $head.utc) -le $stop) {
        Report $file (Join-Path $dir $file.BaseName)
        $targets += $head.address
    }
}
Write-Host "Local capture (may include other Bluetooth devices): $dir"
if ($parserCode -or !(Test-Path $pcap) -or (Get-Item $pcap).Length -le 48) { throw 'No usable HCI export confirmed. Preserve ETL; do not infer a disconnect reason.' }
if (!$targets) { Write-Warning 'No new connector timeline overlapped this capture; no target attribution.' }
foreach ($target in $targets | Sort-Object -Unique) {
    if ($target -notmatch '^([0-9a-f]{2}:){5}[0-9a-f]{2}$') { throw 'Invalid target address in connector log.' }
    & (Join-Path $PSScriptRoot '../local/venvs/bigrun/Scripts/python.exe') -B (Join-Path $PSScriptRoot bigrun_hci.py) $pcap (Join-Path $tools 'tshark/tshark.exe') $target (Join-Path $dir ($target -replace ':',''))
    if ($LASTEXITCODE) { throw 'Offline target HCI analysis failed; preserve the original ETL and PCAPNG.' }
}
