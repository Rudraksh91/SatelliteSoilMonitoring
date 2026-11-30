# TERRA-CORE: undo autostart_install.ps1 on this PC.
$dir = Join-Path $env:LOCALAPPDATA 'TERRA-CORE'
$vbs = Join-Path ([Environment]::GetFolderPath('Startup')) 'TERRA-CORE-autostart.vbs'
Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" | Where-Object { $_.CommandLine -like '*autostart_watch.ps1*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Remove-Item $vbs -Force -ErrorAction SilentlyContinue
Remove-Item $dir -Recurse -Force -ErrorAction SilentlyContinue
Write-Host 'TERRA-CORE autostart was removed from this PC.'
