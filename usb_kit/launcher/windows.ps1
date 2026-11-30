# TERRA-CORE AgriSat pendrive launcher (Windows): runs a small local web server and opens the TERRA-CORE welcome page.
# (Install is only offered on a Raspberry Pi; on Windows the page offers the demo.)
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
  Start-Process "http://127.0.0.1:$port/welcome.html"
  Write-Host "TERRA-CORE AgriSat is running at http://127.0.0.1:$port/welcome.html"
  Write-Host 'Close this window to stop the demo.'
  while ($l.IsListening) {
    $ctx = $l.GetContext()
    try {
      $rel = [Uri]::UnescapeDataString($ctx.Request.Url.AbsolutePath.TrimStart('/'))
      if ($rel -eq '') { $rel = 'welcome.html' }
      if ($rel -eq 'api/info') {          # this is a Windows PC: install is never available here
        $b = [System.Text.Encoding]::UTF8.GetBytes('{"ok":true,"isPi":false,"os":"Windows","token":"","installer":false,"terminal":false}')
        $ctx.Response.ContentType = 'application/json'; $ctx.Response.OutputStream.Write($b, 0, $b.Length); $ctx.Response.Close(); continue
      }
      if ($ctx.Request.Url.Host -ne '127.0.0.1' -and $ctx.Request.Url.Host -ne 'localhost') { $ctx.Response.StatusCode = 403; $ctx.Response.Close(); continue }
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

Start-Demo
