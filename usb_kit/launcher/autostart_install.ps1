# TERRA-CORE: make THIS Windows PC start the pendrive program by itself whenever THIS pendrive is plugged in.
# No administrator rights; only for the current user. Undo with launcher\Remove_AutoStart.bat.
$ErrorActionPreference = 'Stop'
$root  = Split-Path -Parent $PSScriptRoot
$drive = Split-Path -Qualifier $root                                  # for example E:
$disk  = Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='$drive'"
if (-not $disk -or -not $disk.VolumeSerialNumber) { Write-Host 'Could not read this pendrive''s serial number. Nothing was changed.'; exit 1 }
$dir = Join-Path $env:LOCALAPPDATA 'TERRA-CORE'
New-Item -ItemType Directory -Force -Path $dir | Out-Null
@{ serial = $disk.VolumeSerialNumber; label = $disk.VolumeName; file = 'START_TERRA-CORE_Windows.bat' } | ConvertTo-Json | Set-Content -Path (Join-Path $dir 'autostart.json') -Encoding UTF8
Copy-Item (Join-Path $PSScriptRoot 'autostart_watch.ps1') (Join-Path $dir 'autostart_watch.ps1') -Force
$vbs = Join-Path ([Environment]::GetFolderPath('Startup')) 'TERRA-CORE-autostart.vbs'
$cmd = 'powershell -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + (Join-Path $dir 'autostart_watch.ps1') + '"'
Set-Content -Path $vbs -Encoding ASCII -Value ('CreateObject("WScript.Shell").Run "' + $cmd.Replace('"', '""') + '", 0, False')
Start-Process -FilePath 'wscript.exe' -ArgumentList ('"' + $vbs + '"')   # start it now, no restart needed
Write-Host ''
Write-Host '  Done. From now on, plugging in this pendrive starts TERRA-CORE on this PC by itself.'
Write-Host '  (Only this exact pendrive. To undo: launcher\Remove_AutoStart.bat on the pendrive.)'
Write-Host ''
