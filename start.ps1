$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    $venv = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    $prototypePython = Join-Path $PSScriptRoot '..\bi-prototype\.python\python.exe'
    if (Test-Path -LiteralPath $venv) {
        $python = $venv
    } elseif (Test-Path -LiteralPath $prototypePython) {
        $python = $prototypePython
    } else {
        $python = (Get-Command python -ErrorAction Stop).Source
    }

    if (!(Test-Path -LiteralPath '.\dist\index.html')) {
        throw 'Run npm.cmd ci and npm.cmd run build before starting.'
    }

    & $python .\local.py setup
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    & $python .\local.py serve
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
