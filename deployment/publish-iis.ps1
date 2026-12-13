param([switch]$PrepareOnly)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Net.Http
$root = Split-Path -Parent $PSScriptRoot
$local = Join-Path $root '.local\iis'
$origin = 'http://127.0.0.1:8081'
$backend = 'http://127.0.0.1:8002'
$passwordFile = Join-Path $local 'public-password.txt'
$urlFile = Join-Path $local 'public-url.txt'
New-Item -ItemType Directory -Force -Path $local | Out-Null
$handler = [Net.Http.HttpClientHandler]::new()
$handler.AllowAutoRedirect = $false
$handler.UseProxy = $false
$http = [Net.Http.HttpClient]::new($handler)
$http.Timeout = [TimeSpan]::FromSeconds(5)

function Test-Route($uri, $credential, $edge) {
    if ($edge) {
        $target = [uri]$uri
        $destination = '{0}:{1}:{2}' -f $target.Host, $target.Port, $edge
        $config = if ($credential) { 'header = "Authorization: Basic ' + $credential + '"' } else { '' }
        $headers = ($config | curl.exe -q --noproxy '*' --silent --max-time 7 --resolve $destination --output NUL --dump-header - --config - $uri) -join "`n"
        $status = if ($headers -match '(?m)^HTTP/\S+ (\d{3})\b') { [int]$Matches[1] } else { 0 }
        return @{
            Status = $status
            Iis = $headers -match '(?im)^X-BI-IIS:\s*BI-MVP\s*$'
            Protected = $headers -match '(?im)^X-BI-Public:\s*protected\s*$'
            Challenge = $headers -match '(?im)^WWW-Authenticate:\s*Basic\b'
        }
    }
    $request = [Net.Http.HttpRequestMessage]::new([Net.Http.HttpMethod]::Get, $uri)
    if ($credential) {
        $request.Headers.Authorization = [Net.Http.Headers.AuthenticationHeaderValue]::new('Basic', $credential)
    }
    try {
        $response = $http.SendAsync($request).GetAwaiter().GetResult()
        try {
            $iis = $response.Headers.Contains('X-BI-IIS')
            $protected = $response.Headers.Contains('X-BI-Public')
            $challenge = $response.Headers.WwwAuthenticate.Scheme -contains 'Basic'
            return @{ Status = [int]$response.StatusCode; Iis = $iis; Protected = $protected; Challenge = $challenge }
        } finally {
            $response.Dispose()
        }
    } catch [Net.Http.HttpRequestException], [System.OperationCanceledException] {
        return @{ Status = 0; Iis = $false; Protected = $false; Challenge = $false }
    } finally {
        $request.Dispose()
    }
}

function Test-Iis($result) {
    return ($result.Status -eq 401 -and $result.Iis -and $result.Protected -and $result.Challenge)
}

function Get-PublicEdge($url) {
    $hostname = ([uri]$url).Host
    try {
        $answer = $http.GetStringAsync("https://dns.google/resolve?name=$hostname&type=A").GetAwaiter().GetResult() | ConvertFrom-Json
        return $answer.Answer | Where-Object { $_.type -eq 1 -and $_.data -match '^\d{1,3}(\.\d{1,3}){3}$' } |
            Select-Object -First 1 -ExpandProperty data
    } catch [Net.Http.HttpRequestException], [System.OperationCanceledException] {
        return $null
    }
}

try {
    $check = Test-Route "$backend/" $null
    if ($check.Status -eq 0) {
        $venv = Join-Path $root '.venv\Scripts\python.exe'
        $legacy = Join-Path $root '..\bi-prototype\.python\python.exe'
        if (Test-Path -LiteralPath $venv) {
            $python = $venv
        } elseif (Test-Path -LiteralPath $legacy) {
            $python = $legacy
        } else {
            $python = (Get-Command python -ErrorAction Stop).Source
        }
        Push-Location -LiteralPath $root
        try {
            & $python .\local.py setup
            if ($LASTEXITCODE -ne 0) { throw 'PostgreSQL initialization failed.' }
            $worker = Start-Process -FilePath $python -ArgumentList '.\local.py serve-public' -WorkingDirectory $root -WindowStyle Hidden -RedirectStandardOutput (Join-Path $local 'backend.out.log') -RedirectStandardError (Join-Path $local 'backend.err.log') -PassThru
        } finally {
            Pop-Location
        }
        for ($i = 0; $i -lt 12; $i++) {
            $check = Test-Route "$backend/" $null
            if ($check.Status -ne 0 -or $worker.HasExited) { break }
            Start-Sleep -Milliseconds 250
        }
    }
    if ($check.Status -ne 401 -or !$check.Protected -or !$check.Challenge) {
        throw "The protected FastAPI instance did not start. See $local\backend.err.log."
    }
    $password = (Get-Content -LiteralPath $passwordFile -Raw).Trim()
    $credential = [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes("bi:$password"))
    if ((Test-Route "$backend/api/health" $credential).Status -ne 200) { throw 'Protected FastAPI health check failed.' }
    Write-Output 'Protected FastAPI checked on localhost:8002.'
    if ($PrepareOnly) { return }

    if (!(Test-Iis (Test-Route "$origin/" $null))) {
        $installPath = Join-Path $PSScriptRoot 'install-iis.ps1'
        $arguments = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"{0}"' -f $installPath))
        Write-Output 'Windows administrator approval is required to configure IIS.'
        $installer = Start-Process powershell.exe -ArgumentList $arguments -Verb RunAs -WindowStyle Hidden -Wait -PassThru
        if ($installer.ExitCode -ne 0) { throw "IIS configuration failed (exit $($installer.ExitCode)). See $local\install-iis.log." }
    }
    $iis = Test-Route "$origin/" $null
    $health = Test-Route "$origin/api/health" $credential
    if (!(Test-Iis $iis) -or $health.Status -ne 200 -or !$health.Iis -or !$health.Protected) {
        throw "IIS validation failed. Anonymous status: $($iis.Status). Signed-in status: $($health.Status)."
    }
    Write-Output 'IIS checked anonymously and with the local password.'

    if (Test-Path -LiteralPath $urlFile) {
        $savedUrl = (Get-Content -LiteralPath $urlFile -Raw).Trim()
        if ($savedUrl -match '^https://[a-z0-9-]+\.trycloudflare\.com$') {
            $savedEdge = Get-PublicEdge $savedUrl
            if ((Test-Iis (Test-Route "$savedUrl/" $null $savedEdge)) -and
                (Test-Route "$savedUrl/api/health" $credential $savedEdge).Status -eq 200) {
                Write-Output $savedUrl
                return
            }
        }
    }
    $cloudflared = Join-Path $local 'cloudflared.exe'
    $tunnelLog = Join-Path $local 'tunnel.err.log'
    $tunnel = Start-Process -FilePath $cloudflared -ArgumentList "tunnel --no-autoupdate --protocol auto --url $origin" -WorkingDirectory $local -WindowStyle Hidden -RedirectStandardOutput (Join-Path $local 'tunnel.out.log') -RedirectStandardError $tunnelLog -PassThru
    $verified = $false
    try {
        $url = $null
        for ($i = 0; $i -lt 20; $i++) {
            $contents = Get-Content -LiteralPath $tunnelLog -Raw -ErrorAction SilentlyContinue
            if ($contents -match 'https://[a-z0-9-]+\.trycloudflare\.com') { $url = $Matches[0]; break }
            if ($tunnel.HasExited) { break }
            Start-Sleep -Milliseconds 750
        }
        if (!$url) { throw "The tunnel did not return a URL. See $tunnelLog." }
        $edge = $null
        for ($i = 0; $i -lt 14; $i++) {
            if (!$edge) { $edge = Get-PublicEdge $url }
            if ($edge -and (Test-Iis (Test-Route "$url/" $null $edge))) { break }
            if ($tunnel.HasExited) { break }
            Start-Sleep -Milliseconds 650
        }
        $anonymous = Test-Route "$url/" $null $edge
        $authenticated = Test-Route "$url/api/health" $credential $edge
        $plain = Test-Route ($url -replace '^https:', 'http:') $null $edge
        if (!(Test-Iis $anonymous) -or $authenticated.Status -ne 200 -or !$authenticated.Iis -or
            !$authenticated.Protected -or $plain.Status -notin @(301, 302, 307, 308)) {
            throw "External validation failed. HTTPS anonymous: $($anonymous.Status); signed in: $($authenticated.Status); HTTP: $($plain.Status). See $tunnelLog."
        }
        Set-Content -LiteralPath $urlFile -Encoding ascii -Value $url
        $verified = $true
        Write-Output $url
    } finally {
        if (!$verified -and !$tunnel.HasExited) { Stop-Process -Id $tunnel.Id }
    }
} finally {
    $http.Dispose()
}
