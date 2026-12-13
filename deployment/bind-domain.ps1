param(
    [Parameter(Mandatory = $true)]
    [ValidateLength(3, 253)]
    [ValidatePattern('^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9]{2,63}$')]
    [string]$Domain
)

$ErrorActionPreference = 'Stop'
$hostname = $Domain.ToLowerInvariant()
$escapedHostname = [regex]::Escape($hostname)
$ruleName = "BI-MVP - $hostname HTTPS"
$backend = 'http://127.0.0.1:8002'
$local = Join-Path (Split-Path -Parent $PSScriptRoot) '.local\iis'
Start-Transcript -Path (Join-Path $local 'bind-domain.log') -Force | Out-Null
trap {
    Write-Output ("Domain setup failed: " + $_.Exception.Message)
    Stop-Transcript | Out-Null
    exit 1
}

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if (!$principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Administrator rights are required to configure IIS.'
}

function Test-PasswordGate($headers) {
    $text = $headers -join "`n"
    return ($text -match '(?m)^HTTP/\S+ 401\b' -and
            $text -match '(?im)^X-BI-Public:\s*protected\s*$' -and
            $text -match '(?im)^WWW-Authenticate:\s*Basic\b')
}

$backendHeaders = & curl.exe -q --noproxy '*' -sS --max-time 8 -o NUL -D - "$backend/"
if ($LASTEXITCODE -ne 0 -or !(Test-PasswordGate $backendHeaders)) {
    throw 'The password-protected FastAPI backend is not ready.'
}

$iis = Join-Path $env:windir 'System32\inetsrv'
Add-Type -Path (Join-Path $iis 'Microsoft.Web.Administration.dll')
$manager = [Microsoft.Web.Administration.ServerManager]::new()
try {
    $sites = @($manager.Sites | Where-Object {
        @($_.Bindings | Where-Object {
            $_.Protocol -eq 'https' -and $_.BindingInformation -match ":443:$escapedHostname$"
        }).Count -gt 0
    })
    if ($sites.Count -ne 1) { throw "Expected a single IIS HTTPS binding for $hostname on port 443." }
    $site = $sites[0]
    $rules = $manager.GetApplicationHostConfiguration().GetSection('system.webServer/rewrite/rules', $site.Name).GetCollection()
    $rule = $rules | Where-Object { $_.GetAttributeValue('name') -eq $ruleName } | Select-Object -First 1
    $domainProbe = @('-q', '--noproxy', '*', '-sS', '--max-time', '8', '--resolve', ('{0}:443:127.0.0.1' -f $hostname))
    if (!$rule) {
        $welcome = & curl.exe @domainProbe "https://$hostname/"
        if ($LASTEXITCODE -ne 0 -or ($welcome -join "`n") -notmatch '<title>IIS Windows</title>') {
            throw 'The domain no longer shows the default IIS page. Check its current content before replacing the route.'
        }
        $backup = 'BI-Domain-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
        & (Join-Path $iis 'appcmd.exe') add backup $backup
        if ($LASTEXITCODE -ne 0) { throw 'Could not back up IIS configuration.' }

        $rule = $rules.CreateElement('rule')
        $rule.SetAttributeValue('name', $ruleName)
        $rule.SetAttributeValue('stopProcessing', $true)
        $rule.GetChildElement('match').SetAttributeValue('url', '^(?!\.well-known/acme-challenge(?:/|$))(.*)$')
        $conditions = $rule.GetCollection('conditions')
        $hostCondition = $conditions.CreateElement('add')
        $hostCondition.SetAttributeValue('input', '{HTTP_HOST}')
        $hostCondition.SetAttributeValue('pattern', ('^{0}(?::443)?$' -f $escapedHostname))
        $conditions.Add($hostCondition) | Out-Null
        $httpsCondition = $conditions.CreateElement('add')
        $httpsCondition.SetAttributeValue('input', '{HTTPS}')
        $httpsCondition.SetAttributeValue('pattern', '^ON$')
        $conditions.Add($httpsCondition) | Out-Null
        $action = $rule.GetChildElement('action')
        $action.SetAttributeValue('type', 'Rewrite')
        $action.SetAttributeValue('url', "$backend/{R:1}")
        $action.SetAttributeValue('appendQueryString', $true)
        $rules.AddAt(0, $rule) | Out-Null
        $manager.CommitChanges()
        $created = $true
    }

    for ($i = 0; $i -lt 12; $i++) {
        $headers = & curl.exe @domainProbe -o NUL -D - "https://$hostname/"
        if ($LASTEXITCODE -eq 0 -and (Test-PasswordGate $headers)) { break }
        Start-Sleep -Milliseconds 300
    }
    if ($LASTEXITCODE -ne 0 -or !(Test-PasswordGate $headers)) {
        if ($created) {
            $rollback = [Microsoft.Web.Administration.ServerManager]::new()
            try {
                $current = $rollback.GetApplicationHostConfiguration().GetSection('system.webServer/rewrite/rules', $site.Name).GetCollection()
                $added = $current | Where-Object { $_.GetAttributeValue('name') -eq $ruleName } | Select-Object -First 1
                if ($added) { $current.Remove($added); $rollback.CommitChanges() }
            } finally {
                $rollback.Dispose()
            }
        }
        throw 'IIS did not return the expected password challenge on HTTPS.'
    }
    Write-Output "IIS site $($site.Name): https://$hostname/ checked with its existing port 443 certificate."
} finally {
    $manager.Dispose()
}
Stop-Transcript | Out-Null
