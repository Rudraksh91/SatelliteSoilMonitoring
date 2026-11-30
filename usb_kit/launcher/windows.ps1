# TERRA-CORE AgriSat pendrive launcher (Windows). Two buttons: install (Raspberry Pi only) or run the demo.
param([switch]$Demo)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$demoDir = Join-Path $root 'demo'

function Start-Demo {
  if (-not (Test-Path (Join-Path $demoDir 'index.html'))) { Write-Host 'The demo folder is missing.'; exit 1 }
  $port = 7440
  while ($true) {
    $l = New-Object System.Net.HttpListener
    $l.Prefixes.Add("http://127.0.0.1:$port/")
    try { $l.Start(); break } catch { $port++ ; if ($port -gt 7480) { throw } }
  }
  $mime = @{ '.html'='text/html'; '.js'='text/javascript'; '.css'='text/css'; '.json'='application/json'; '.png'='image/png';
             '.jpg'='image/jpeg'; '.jpeg'='image/jpeg'; '.svg'='image/svg+xml'; '.woff2'='font/woff2'; '.csv'='text/csv'; '.ico'='image/x-icon' }
  $base = [System.IO.Path]::GetFullPath($demoDir)
  Start-Process "http://127.0.0.1:$port/index.html?campus=1"
  Write-Host "TERRA-CORE AgriSat demo is running at http://127.0.0.1:$port/index.html?campus=1"
  Write-Host 'Close this window to stop the demo.'
  while ($l.IsListening) {
    $ctx = $l.GetContext()
    try {
      $rel = [Uri]::UnescapeDataString($ctx.Request.Url.AbsolutePath.TrimStart('/'))
      if ($rel -eq '') { $rel = 'index.html' }
      $path = [System.IO.Path]::GetFullPath((Join-Path $base $rel))
      if ($path.StartsWith($base) -and (Test-Path $path -PathType Leaf)) {
        $ext = [System.IO.Path]::GetExtension($path).ToLower()
        $ctx.Response.ContentType = $(if ($mime.ContainsKey($ext)) { $mime[$ext] } else { 'application/octet-stream' })
        $bytes = [System.IO.File]::ReadAllBytes($path)
        $ctx.Response.OutputStream.Write($bytes, 0, $bytes.Length)
      } else { $ctx.Response.StatusCode = 404 }
    } catch { $ctx.Response.StatusCode = 500 }
    $ctx.Response.Close()
  }
}

if ($Demo) { Start-Demo; exit 0 }

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$form = New-Object System.Windows.Forms.Form
$form.Text = 'TERRA-CORE AgriSat'; $form.Size = New-Object System.Drawing.Size(460, 230); $form.StartPosition = 'CenterScreen'
$form.FormBorderStyle = 'FixedDialog'; $form.MaximizeBox = $false; $form.TopMost = $true
$label = New-Object System.Windows.Forms.Label
$label.Text = 'What do you want to do?'; $label.Location = New-Object System.Drawing.Point(20, 20); $label.Size = New-Object System.Drawing.Size(400, 30)
$label.Font = New-Object System.Drawing.Font('Segoe UI', 12)
$install = New-Object System.Windows.Forms.Button
$install.Text = 'Install on a Raspberry Pi'; $install.Location = New-Object System.Drawing.Point(20, 70); $install.Size = New-Object System.Drawing.Size(190, 70)
$demo = New-Object System.Windows.Forms.Button
$demo.Text = 'Run the demo'; $demo.Location = New-Object System.Drawing.Point(230, 70); $demo.Size = New-Object System.Drawing.Size(190, 70)
$note = New-Object System.Windows.Forms.Label
$note.Text = 'Install works only on a Raspberry Pi.'; $note.Location = New-Object System.Drawing.Point(20, 155); $note.Size = New-Object System.Drawing.Size(400, 25)
$install.Add_Click({ $form.Tag = 'install'; $form.Close() })
$demo.Add_Click({ $form.Tag = 'demo'; $form.Close() })
$form.Controls.AddRange(@($label, $install, $demo, $note))
[void]$form.ShowDialog()

if ($form.Tag -eq 'install') {
  [System.Windows.Forms.MessageBox]::Show("This is a Windows PC, not a Raspberry Pi, so nothing was installed.`n`nPlug this pendrive into the Raspberry Pi and run START_HERE_RaspberryPi_or_Linux.sh there (see README_FIRST.txt).", 'TERRA-CORE AgriSat') | Out-Null
  exit 1
}
if ($form.Tag -eq 'demo') { Start-Demo }
