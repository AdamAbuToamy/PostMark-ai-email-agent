param([string]$Origin='http://adamserver.tail744b0c.ts.net',[string]$Destination='',[switch]$NoStart)
$ErrorActionPreference='Stop'
Import-Module (Join-Path $PSScriptRoot 'ServerMonitor.psm1') -Force
$null=Get-MonitorCredentialTarget $Origin
if(-not $Destination){$Destination=if(Test-Path 'G:\Postmark'){'G:\Postmark\server-monitor'}else{Join-Path $env:LOCALAPPDATA 'Postmark\ServerMonitor'}}
$Destination=[IO.Path]::GetFullPath($Destination)
$null=New-Item -ItemType Directory -Force -Path $Destination
foreach($name in @('EmailAgentTray.ps1','ServerMonitor.psm1','Connect-ServerMonitor.ps1','email-agent.ico')){Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination (Join-Path $Destination $name) -Force}
@{origin=$Origin.TrimEnd('/');portal_origin='http://adamserver'}|ConvertTo-Json|Set-Content -LiteralPath (Join-Path $Destination 'monitor.json') -Encoding UTF8
$script=Join-Path $Destination 'EmailAgentTray.ps1'
$command='powershell.exe -NoProfile -STA -WindowStyle Hidden -File "'+$script+'" -ServerMonitor'
$run='HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
$null=New-Item -Path $run -Force
$null=New-ItemProperty -Path $run -Name 'PostmarkServerMonitor' -Value $command -PropertyType String -Force
if(-not $NoStart){Start-Process powershell.exe -WindowStyle Hidden -ArgumentList @('-NoProfile','-STA','-WindowStyle','Hidden','-File',('"'+$script+'"'),'-ServerMonitor')}
Write-Output 'Installed read-only server Tray and current-user logon startup. No local agent or AI started.'
