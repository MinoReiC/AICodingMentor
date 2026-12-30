$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$repoRoot = $PSScriptRoot
$toolsRoot = Join-Path $repoRoot '.tools'
$pythonRoot = Join-Path $toolsRoot 'python312'
$portablePython = Join-Path $pythonRoot 'python\python.exe'
$venvRoot = Join-Path $repoRoot '.venv'
$venvPython = Join-Path $venvRoot 'Scripts\python.exe'
$specifyExe = Join-Path $venvRoot 'Scripts\specify.exe'
$specKitVersion = (Get-Content -Raw -LiteralPath (Join-Path $repoRoot '.specify\init-options.json') | ConvertFrom-Json).speckit_version

if (!(Test-Path -LiteralPath $venvRoot)) {
    if (!(Test-Path -LiteralPath $portablePython -PathType Leaf)) {
        if ([System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture -ne 'X64') {
            throw 'This bootstrap downloads Python for Windows x64. For other architectures, create .venv using Python 3.12 before running setup.ps1.'
        }

        $pythonUrl = 'https://github.com/astral-sh/python-build-standalone/releases/download/20261201/cpython-3.12.16%2B20261201-x86_64-pc-windows-msvc-install_only_stripped.tar.gz'
        $pythonSha256 = '952f83b16f7e8023bac5e1c48dba9e4c1b9a14d63341eb5433c05869093acb97'
        $stageRoot = Join-Path $toolsRoot ('python-download-' + [guid]::NewGuid().ToString('N'))
        $archive = Join-Path $stageRoot 'python.tar.gz'
        $tar = Join-Path $env:SystemRoot 'System32\tar.exe'

        if (!(Test-Path -LiteralPath $tar -PathType Leaf)) {
            throw 'Windows tar.exe was not found.'
        }

        New-Item -ItemType Directory -Path $stageRoot | Out-Null
        try {
            Write-Host 'Downloading Python 3.12 into .tools...'
            Invoke-WebRequest -Uri $pythonUrl -OutFile $archive -UseBasicParsing -TimeoutSec 120
            if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $pythonSha256) {
                throw 'The downloaded Python archive failed the SHA-256 check.'
            }

            & $tar -xzf $archive -C $stageRoot
            if ($LASTEXITCODE -ne 0 -or !(Test-Path -LiteralPath (Join-Path $stageRoot 'python\python.exe') -PathType Leaf)) {
                throw 'Python extraction failed.'
            }

            Remove-Item -LiteralPath $archive
            Rename-Item -LiteralPath $stageRoot -NewName 'python312'
        } finally {
            $resolvedStage = [System.IO.Path]::GetFullPath($stageRoot)
            $resolvedTools = [System.IO.Path]::GetFullPath($toolsRoot)
            if ([System.IO.Path]::GetDirectoryName($resolvedStage) -eq $resolvedTools -and (Test-Path -LiteralPath $resolvedStage)) {
                Remove-Item -LiteralPath $resolvedStage -Recurse -Force
            }
        }
    }

    & $portablePython -m venv $venvRoot
    if ($LASTEXITCODE -ne 0) { throw 'Creating .venv failed.' }
}

if (!(Test-Path -LiteralPath $venvPython -PathType Leaf)) {
    throw 'Existing .venv is incomplete. Rename .venv and rerun setup.ps1.'
}

& $venvPython -I -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3, 12) else 1)'
if ($LASTEXITCODE -ne 0) {
    throw 'Existing .venv cannot run Python 3.12. Rename .venv and rerun setup.ps1.'
}

$installedVersion = @'
from importlib.metadata import PackageNotFoundError, version

try:
    print(version('specify-cli'))
except PackageNotFoundError:
    pass
'@ | & $venvPython -I -
if ($LASTEXITCODE -ne 0) { throw 'Reading the installed Specify CLI version failed.' }

if ($installedVersion -ne $specKitVersion -or !(Test-Path -LiteralPath $specifyExe -PathType Leaf)) {
    $repairArgs = @()
    if ($installedVersion -eq $specKitVersion) { $repairArgs = @('--force-reinstall', '--no-deps') }
    & $venvPython -m pip --disable-pip-version-check --no-cache-dir install @repairArgs "specify-cli==$specKitVersion"
    if ($LASTEXITCODE -ne 0) { throw 'Installing Specify CLI failed.' }
}

$requirements = Join-Path $repoRoot 'requirements.txt'
& $venvPython -m pip --disable-pip-version-check --no-cache-dir install -r $requirements
if ($LASTEXITCODE -ne 0) { throw 'Installing Module 3 dependencies failed.' }

$featureState = Join-Path $repoRoot '.specify\feature.json'
if (!(Test-Path -LiteralPath $featureState)) {
    '{"feature_directory":"specs/001-module-3-diagnose"}' | Set-Content -LiteralPath $featureState -Encoding ascii
}

Write-Host "Ready: Python 3.12, Module 3 API and Specify CLI $specKitVersion in .venv."
Write-Host 'From moudle-3, run .\.venv\Scripts\specify.exe check.'
