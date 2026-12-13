$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$downloads = Join-Path $root '.local\iis'
$transcript = Join-Path $downloads 'install-iis.log'
Start-Transcript -Path $transcript -Force | Out-Null
trap {
    Write-Output ("IIS setup failed: " + $_.Exception.Message)
    Stop-Transcript | Out-Null
    exit 1
}

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if (!$principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Run this script from an administrator PowerShell.'
}

$web = Join-Path $PSScriptRoot 'iis-site'
$appcmd = Join-Path $env:windir 'System32\inetsrv\appcmd.exe'
$site = 'BI-MVP'
$binding = 'http/127.0.0.1:8081:'

function Invoke-AppCmd {
    $output = & $appcmd @args
    if ($LASTEXITCODE -ne 0) { throw "IIS command failed: $args. $($output -join ' ')" }
    $output
}

function Install-ModuleMsi($filename) {
    $path = Join-Path $downloads $filename
    $signature = Get-AuthenticodeSignature -LiteralPath $path
    if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch 'Microsoft Corporation') {
        throw "The Microsoft installer signature could not be verified: $filename"
    }
    $log = Join-Path $downloads "$filename.log"
    $arguments = @('/i', ('"{0}"' -f $path), '/quiet', '/norestart', '/log', ('"{0}"' -f $log))
    $installer = Start-Process msiexec.exe -ArgumentList $arguments -WindowStyle Hidden -Wait -PassThru
    if ($installer.ExitCode -ne 0) {
        throw "Microsoft installer returned $($installer.ExitCode). See $log"
    }
}

if (!(Test-Path -LiteralPath $appcmd)) { throw 'IIS is missing.' }
[xml]$sites = Invoke-AppCmd list site '/xml' | Out-String
$existing = $sites.SelectSingleNode("/appcmd/SITE[@SITE.NAME='$site']")
if ($existing -and $existing.GetAttribute('bindings') -ne $binding) { throw "An unrelated site named $site already exists." }
if ($existing) {
    $sitePath = Invoke-AppCmd list vdir "$site/" '/text:physicalPath'
    if ($sitePath -ne $web) { throw "Site $site uses a different physical path." }
}
$bindings = $sites.SelectNodes('/appcmd/SITE/@bindings') | ForEach-Object Value
if (!$existing -and (($bindings -join ',') -match 'http/(?:\*|127\.0\.0\.1):8081:')) {
    throw 'Port 8081 is already assigned to an IIS site.'
}

$backup = 'BI-MVP-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
Invoke-AppCmd add backup $backup
$modules = Invoke-AppCmd list modules
if (($modules -join ' ') -notmatch '\bRewriteModule\b') { Install-ModuleMsi 'rewrite-x64.msi' }
if (($modules -join ' ') -notmatch 'ApplicationRequestRouting') { Install-ModuleMsi 'arr-x64.msi' }
Invoke-AppCmd set config '-section:system.webServer/proxy' '/enabled:true' '/commit:apphost'
[xml]$pools = Invoke-AppCmd list apppool '/xml' | Out-String
if (!$pools.SelectSingleNode("/appcmd/APPPOOL[@APPPOOL.NAME='$site']")) {
    Invoke-AppCmd add apppool "/name:$site"
}

& icacls.exe $web /grant ("IIS AppPool\{0}:(OI)(CI)(RX)" -f $site) /q
if ($LASTEXITCODE -ne 0) { throw 'Could not grant the site pool permission to read web.config.' }

if (!$existing) {
    Invoke-AppCmd add site "/name:$site" "/bindings:$binding" "/physicalPath:$web"
}
Invoke-AppCmd set app "$site/" "/applicationPool:$site"
if ((Invoke-AppCmd list site "/name:$site" '/text:state') -ne 'Started') {
    Invoke-AppCmd start site $site
}
Write-Output 'IIS site ready on http://127.0.0.1:8081/'
Stop-Transcript | Out-Null
