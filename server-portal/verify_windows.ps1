param(
    [string]$Origin = 'http://adamserver',
    [Parameter(Mandatory=$true)][string]$ExpectedTailscaleIP
)
$ErrorActionPreference = 'Stop'
$uri = [Uri]$Origin
if ($uri.Host -ne 'adamserver' -or $uri.Scheme -notin @('http','https') -or $uri.UserInfo -or $uri.AbsolutePath -ne '/') {
    throw 'Use the configured adamserver portal origin without credentials or a path.'
}
$addresses = [Net.Dns]::GetHostAddresses($uri.DnsSafeHost) | ForEach-Object { $_.IPAddressToString }
if ($ExpectedTailscaleIP -notin $addresses) { throw 'MagicDNS did not resolve adamserver to the expected Tailscale IP. No password was requested or sent.' }
Write-Host "PASS: MagicDNS resolves adamserver to $ExpectedTailscaleIP"
Add-Type -AssemblyName System.Net.Http
$handler = [Net.Http.HttpClientHandler]::new()
$handler.AllowAutoRedirect = $false
$handler.UseProxy = $false
$handler.CookieContainer = [Net.CookieContainer]::new()
$client = [Net.Http.HttpClient]::new($handler)
$client.Timeout = [TimeSpan]::FromSeconds(20)
$base = $Origin.TrimEnd('/')
function Send-Check([string]$Path, [int]$Expected, $Fields = $null, [string]$RequestOrigin = '', [string]$Replay = '') {
    $method = if ($null -eq $Fields) { 'GET' } else { 'POST' }
    $request = [Net.Http.HttpRequestMessage]::new([Net.Http.HttpMethod]::new($method), $base + $Path)
    if ($null -ne $Fields) {
        $values = [Collections.Generic.Dictionary[string,string]]::new()
        foreach ($key in $Fields.Keys) { $values.Add($key, [string]$Fields[$key]) }
        $request.Content = [Net.Http.FormUrlEncodedContent]::new($values)
        $request.Headers.Add('Origin', $(if ($RequestOrigin) { $RequestOrigin } else { $base }))
    }
    if ($Replay) { [void]$request.Headers.TryAddWithoutValidation('Cookie', $Replay) }
    $response = $client.SendAsync($request).GetAwaiter().GetResult()
    if ([int]$response.StatusCode -ne $Expected) { throw "$method $Path returned HTTP $([int]$response.StatusCode), expected $Expected" }
    if ($response.Headers.WwwAuthenticate.Count) { throw 'Unexpected second application password challenge.' }
    $body = $response.Content.ReadAsStringAsync().GetAwaiter().GetResult()
    $response.Dispose();$request.Dispose()
    return $body
}
function Read-Token([string]$Html) {
    $match = [regex]::Match($Html, 'name="csrfmiddlewaretoken" value="([^"]+)"')
    if (-not $match.Success) { throw 'CSRF form token missing.' }
    return $match.Groups[1].Value
}
$secure = $null
$pointer = [IntPtr]::Zero
try {
    [void](Send-Check '/' 302)
    [void](Send-Check '/apps/email-agent/' 302)
    [void](Send-Check '/apps/email-agent/api/accounts' 401)
    $login = Send-Check '/login/' 200
    $secure = Read-Host 'Portal password for adam (not SSH)' -AsSecureString
    $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    $password = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
    [void](Send-Check '/login/' 302 @{username='adam';password=$password;csrfmiddlewaretoken=(Read-Token $login);next='/'})
    $home = Send-Check '/' 200
    $cookie = $handler.CookieContainer.GetCookies($uri)['server_portal_session']
    if (-not $cookie -or -not $cookie.HttpOnly) { throw 'HttpOnly server session missing.' }
    $replay = 'server_portal_session=' + $cookie.Value
    $app = Send-Check '/apps/email-agent/' 200
    if (-not $app.Contains('/apps/email-agent/assets/')) { throw 'Application prefix build missing.' }
    $accounts = Send-Check '/apps/email-agent/api/accounts' 200 | ConvertFrom-Json
    if ('personal' -notin $accounts.id -or 'university' -notin $accounts.id) { throw 'Both account APIs must be present.' }
    [void](Send-Check '/apps/email-agent/api/health' 405 @{})
    [void](Send-Check '/apps/email-agent/api/health' 403 @{} 'http://attacker.invalid')
    [void](Send-Check '/logout/' 302 @{csrfmiddlewaretoken=(Read-Token $home)})
    [void](Send-Check '/apps/email-agent/api/accounts' 401)
    [void](Send-Check '/apps/email-agent/api/accounts' 401 $null '' $replay)
    Write-Host 'PASS: actual short-name login, Email Agent and both APIs without a second login, CSRF and logout/session revocation.'
    Write-Host 'No Gmail/model request or mailbox change was made. This test logged you out; open http://adamserver and sign in normally.'
} finally {
    if ($pointer -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer) }
    $password = $null
    if ($secure) { $secure.Dispose() }
    $client.Dispose();$handler.Dispose()
}
