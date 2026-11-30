# TERRA-CORE: starts the pendrive program when THIS pendrive (matched by its volume serial number) is plugged into this PC.
# Runs hidden in the background for the current user only. Installed by autostart_install.ps1, removed by Remove_AutoStart.bat.
$ErrorActionPreference = 'Stop'
$mutex = New-Object System.Threading.Mutex($false, 'Local\TerraCoreAutoStartWatcher')
if (-not $mutex.WaitOne(0)) { exit }                                  # already running
$cfg = Get-Content (Join-Path $PSScriptRoot 'autostart.json') -Raw | ConvertFrom-Json
Register-WmiEvent -Class Win32_VolumeChangeEvent -SourceIdentifier TerraCoreVolume
while ($true) {
  $e = Wait-Event -SourceIdentifier TerraCoreVolume
  Remove-Event -EventIdentifier $e.EventIdentifier
  try {
    if ($e.SourceEventArgs.NewEvent.EventType -ne 2) { continue }     # 2 = a drive arrived
    $dn = $e.SourceEventArgs.NewEvent.DriveName                      # for example E:
    Start-Sleep -Seconds 2                                           # let Windows finish mounting it
    $disk = Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='$dn'"
    if ($disk -and $disk.VolumeSerialNumber -eq $cfg.serial) {       # only the pendrive that was set up, never another drive with the same name
      $file = Join-Path ($dn + '\') $cfg.file
      if (Test-Path $file) { Start-Process -FilePath $file -WorkingDirectory ($dn + '\') }
    }
  } catch { }
}
