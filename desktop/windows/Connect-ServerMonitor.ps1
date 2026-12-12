param([string]$Origin='http://adamserver.tail744b0c.ts.net',[string]$SshTarget='adam@100.77.176.85')
$ErrorActionPreference='Stop'
Import-Module (Join-Path $PSScriptRoot 'ServerMonitor.psm1') -Force
$null=Get-MonitorCredentialTarget $Origin
if($SshTarget -notmatch '^[a-z_][a-z0-9_-]*@[a-zA-Z0-9.:-]+$'){throw 'Invalid SSH destination'}
try {
 $token=(& ssh -T $SshTarget 'cd /srv/apps/server-portal && docker compose exec -T portal python manage.py monitor_token --issue-to-pipe' | Out-String).Trim()
 if($LASTEXITCODE -ne 0){throw 'SSH provisioning failed'}
 Set-MonitorCredential $Origin $token
 Write-Output 'Read-only monitoring credential saved in Windows Credential Manager. Portal and SSH passwords unchanged.'
}finally{Remove-Variable token -ErrorAction SilentlyContinue}
