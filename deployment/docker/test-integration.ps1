$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$name = 'ledokol-test-' + [Guid]::NewGuid().ToString('N').Substring(0, 12)
$temp = Join-Path (Join-Path $root '.local') $name
$null = New-Item -ItemType Directory -Path $temp -Force
$settings = Join-Path $temp 'test.env'
$override = Join-Path $temp 'compose.json'
$image = "${name}:local"
$savedEnv = @{}
$keys = @('BI_ADMIN_PASSWORD', 'BI_APP_PASSWORD', 'BI_BIND_HOST', 'BI_HTTP_PORT', 'GIGACHAT_CREDENTIALS')
foreach ($key in $keys) {
    $savedEnv[$key] = [Environment]::GetEnvironmentVariable($key, 'Process')
}
$composeArgs = @('compose', '--project-directory', $root, '--env-file', $settings,
                 '-p', $name, '-f', (Join-Path $root 'compose.yaml'), '-f', $override)

function Invoke-TestCompose {
    param([string[]]$Arguments)
    & docker @composeArgs @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Docker Compose failed: $Arguments" }
}

try {
    $admin = [Guid]::NewGuid().ToString('N')
    $app = [Guid]::NewGuid().ToString('N')
    @("BI_ADMIN_PASSWORD=$admin", "BI_APP_PASSWORD=$app", 'BI_BIND_HOST=127.0.0.1',
      'BI_HTTP_PORT=3000', 'GIGACHAT_CREDENTIALS=') | Set-Content -LiteralPath $settings -Encoding utf8
    $env:BI_ADMIN_PASSWORD = $admin
    $env:BI_APP_PASSWORD = $app
    $env:BI_BIND_HOST = '127.0.0.1'
    $env:BI_HTTP_PORT = '3000'
    $env:GIGACHAT_CREDENTIALS = ''
    $config = @{ services = @{
        app = @{ image = $image; volumes = @(@{
            type = 'bind'; source = (Join-Path $root 'tests'); target = '/app/tests'; read_only = $true
        }) }
        init = @{ image = $image }
    } }
    $config | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $override -Encoding utf8
    Invoke-TestCompose @('build', 'app')
    Invoke-TestCompose @('up', '-d', '--wait', 'db')
    Invoke-TestCompose @('run', '--rm', '--no-deps', 'init')
    Invoke-TestCompose @('run', '--rm', '--no-deps', '-e', 'BI_RUN_HTTP_TESTS=1', 'app',
                         'python', '-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test_*.py', '-v')
}
finally {
    # The unique project name confines cleanup to resources created by this run.
    if (Test-Path -LiteralPath $override) {
        & docker @composeArgs down --volumes --remove-orphans
        & docker image rm $image 2>$null
    }
    foreach ($key in $keys) {
        [Environment]::SetEnvironmentVariable($key, $savedEnv[$key], 'Process')
    }
    foreach ($file in @($settings, $override)) {
        if (Test-Path -LiteralPath $file) { Remove-Item -LiteralPath $file }
    }
    if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp }
}
