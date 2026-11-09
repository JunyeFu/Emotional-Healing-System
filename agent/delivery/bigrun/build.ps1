$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path "$PSScriptRoot/../../..").Path
$python = "$repo/agent/local/venvs/bigrun/Scripts/python.exe"
$build = "$repo/agent/local/artifacts/bigrun-exe-build"
$delivery = "$repo/human/deliverables/bigrun-connector"
& $python -m PyInstaller --noconfirm --workpath "$build/work" --distpath "$build/dist" "$PSScriptRoot/BigRun-Connector.spec"
if ($LASTEXITCODE) { throw 'Packaging failed.' }
$exe = "$build/dist/BigRun-Connector.exe"
$receipt = "$build/check-$([guid]::NewGuid().ToString('N')).json"
$p = Start-Process -FilePath $exe -ArgumentList "--self-test `"$receipt`"" -WorkingDirectory $build -WindowStyle Hidden -PassThru -Wait
if ($p.ExitCode -or !(Test-Path -LiteralPath $receipt) -or (Get-Content $receipt -Raw | ConvertFrom-Json).status -ne 'passed') {
    throw "Packaged smoke test failed: $receipt"
}
$null = New-Item -ItemType Directory -Force -Path $delivery
Copy-Item -LiteralPath $exe -Destination $delivery
Write-Output "$delivery/BigRun-Connector.exe"
