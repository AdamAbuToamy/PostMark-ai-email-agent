param([string]$SourceRoot=(Split-Path -Parent (Split-Path -Parent $PSScriptRoot)),[string]$RuntimeRoot=(Join-Path $env:LOCALAPPDATA 'Postmark\runtime'),[switch]$SkipDependencies,[switch]$SkipBrowser)
$ErrorActionPreference='Stop'
$RuntimeRoot=[IO.Path]::GetFullPath($RuntimeRoot)
if($RuntimeRoot.StartsWith('\\') -or $RuntimeRoot.Contains('"')){throw 'Choose a local Windows runtime path'}
if(Test-Path (Join-Path $RuntimeRoot '.runtime\migration-ready.json')){throw 'A verified runtime already owns the mailbox; use an audited update, not the migration installer'}
$oldTask=Get-ScheduledTask -TaskName 'Postmark.NativeHost' -ErrorAction SilentlyContinue
if($oldTask){
 if($oldTask.Actions.Arguments -notlike ('*'+$RuntimeRoot+'*')){throw 'An existing task belongs to another installation'}
 $statusFile=Join-Path $RuntimeRoot '.runtime\host-status.json'
 if(Test-Path $statusFile){$status=Get-Content -LiteralPath $statusFile -Raw | ConvertFrom-Json;if($status.state -eq 'waiting_for_verified_migration'){Stop-ScheduledTask -TaskName 'Postmark.NativeHost'}}
}
New-Item -ItemType Directory -Force -Path $RuntimeRoot | Out-Null
$python=Join-Path $RuntimeRoot '.venv\Scripts\python.exe'
if(-not (Test-Path $python)){& py -3.11 -m venv (Join-Path $RuntimeRoot '.venv');if($LASTEXITCODE){throw 'Could not create native Python environment'}}
if(-not $SkipDependencies){& $python -m pip install -r (Join-Path $SourceRoot 'requirements-runtime.txt');if($LASTEXITCODE){throw 'Native dependencies did not install'}}
# Copy only executable code/assets; never copy a live SQLite file or OAuth grant.
foreach($name in @('src\email_agent','frontend\dist','browser')){
 $from=Join-Path $SourceRoot $name;$to=Join-Path $RuntimeRoot $name
 New-Item -ItemType Directory -Force -Path $to | Out-Null
 & robocopy $from $to /E /XD __pycache__ node_modules /XF *.pyc /R:0 /W:0 /NFL /NDL /NJH /NJS | Out-Null
 if($LASTEXITCODE -ge 8){throw "Could not stage $name"}
}
foreach($name in @('scripts\run_native.py','scripts\snapshot_storage.py','scripts\migrate_native_runtime.py','desktop\windows\Start-Postmark.ps1','desktop\windows\EmailAgentTray.ps1','desktop\windows\email-agent.ico','requirements-runtime.txt')){
 $to=Join-Path $RuntimeRoot $name;New-Item -ItemType Directory -Force -Path (Split-Path -Parent $to) | Out-Null
 Copy-Item -LiteralPath (Join-Path $SourceRoot $name) -Destination $to -Force
}
if(-not $SkipBrowser){
 & npm --prefix (Join-Path $RuntimeRoot 'browser') ci --omit=dev
 if($LASTEXITCODE){throw 'Isolated browser dependencies did not install'}
 & node (Join-Path $RuntimeRoot 'browser\node_modules\playwright\cli.js') install chromium
 if($LASTEXITCODE){throw 'Native isolated Chromium did not install'}
}
$env:PYTHONPATH=Join-Path $RuntimeRoot 'src'
& $python -X utf8 -c 'import sys; from email_agent.infrastructure.private_files import make_private; make_private(sys.argv[1])' $RuntimeRoot
if($LASTEXITCODE){throw 'Could not secure native runtime ACL'}
$private=Join-Path $RuntimeRoot '.runtime';New-Item -ItemType Directory -Force -Path $private | Out-Null
$entry=Join-Path $RuntimeRoot 'scripts\run_native.py';$pythonw=Join-Path $RuntimeRoot '.venv\Scripts\pythonw.exe'
$arguments='-X utf8 "{0}" --root "{1}"' -f $entry,$RuntimeRoot
$account=[Security.Principal.WindowsIdentity]::GetCurrent().Name
$scheduled=$false
try{
 $action=New-ScheduledTaskAction -Execute $pythonw -Argument $arguments -WorkingDirectory $RuntimeRoot
 $trigger=@(New-ScheduledTaskTrigger -AtLogOn -User $account)
 $trigger+=New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 1)
 $principal=New-ScheduledTaskPrincipal -UserId $account -LogonType Interactive -RunLevel Limited
 $settings=New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)
 Register-ScheduledTask -TaskName 'Postmark.NativeHost' -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Description 'Native Postmark host; resumes saved work without WSL or an open terminal.' -Force | Out-Null
 $scheduled=$true
}catch{Write-Warning 'Scheduled-task registration unavailable; the user Startup entry still launches the same supervised host.'}
$startup=Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Startup\Email Agent.lnk'
if(Test-Path $startup){$backup=Join-Path $private 'Email Agent.before-native.lnk';if(-not (Test-Path $backup)){Copy-Item -LiteralPath $startup -Destination $backup}}
$link=(New-Object -ComObject WScript.Shell).CreateShortcut($startup)
$link.TargetPath="$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
$link.Arguments='-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "{0}"' -f (Join-Path $RuntimeRoot 'desktop\windows\Start-Postmark.ps1')
$link.WorkingDirectory=$RuntimeRoot;$link.IconLocation=Join-Path $RuntimeRoot 'desktop\windows\email-agent.ico';$link.Save()
if($scheduled){Start-ScheduledTask -TaskName 'Postmark.NativeHost'}else{Start-Process -FilePath $pythonw -ArgumentList $arguments -WorkingDirectory $RuntimeRoot -WindowStyle Hidden}
@{runtime=$RuntimeRoot;startup='Current user sign-in';scheduled_task=$scheduled;state='Waiting for verified mailbox handoff';wsl_required=$false} | ConvertTo-Json
