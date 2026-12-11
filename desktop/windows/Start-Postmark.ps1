param([string]$RuntimeRoot=(Join-Path $env:LOCALAPPDATA 'Postmark\runtime'))
$ErrorActionPreference='Stop'
$python=Join-Path $RuntimeRoot '.venv\Scripts\pythonw.exe'
$entry=Join-Path $RuntimeRoot 'scripts\run_native.py'
Start-Process -FilePath $python -ArgumentList @('-X','utf8',('"{0}"' -f $entry),'--root',('"{0}"' -f $RuntimeRoot)) -WorkingDirectory $RuntimeRoot -WindowStyle Hidden
$existing=Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" -ErrorAction SilentlyContinue | Where-Object {$_.CommandLine -like '*EmailAgentTray.ps1*'}
if(-not $existing){
 $tray=Join-Path $RuntimeRoot 'desktop\windows\EmailAgentTray.ps1'
 Start-Process -FilePath "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File',('"{0}"' -f $tray)) -WorkingDirectory $RuntimeRoot -WindowStyle Hidden
}
