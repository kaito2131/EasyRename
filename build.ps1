param(
    [string]$Python = "$PSScriptRoot\.python\cpython-3.13.16-windows-x86_64-none\python.exe",
    [switch]$SkipInstall,
    [switch]$RequirePublicRelease
)
$ErrorActionPreference = "Stop"

Set-Location $PSScriptRoot

function Invoke-CheckedPython {
    param([string]$Executable, [string[]]$Arguments)
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Python command failed with exit code $LASTEXITCODE"
    }
}

if (-not (Test-Path -LiteralPath $Python)) {
    throw "Python 3.13.16 x64 is required. Run build.ps1 -Python <python.exe>."
}
Invoke-CheckedPython $Python @("-c", "import sys,struct,ssl; assert sys.version_info[:3] == (3,13,16); assert struct.calcsize('P') == 8; assert ssl.OPENSSL_VERSION_INFO >= (3,5)")
$venvPath = Join-Path $PSScriptRoot ".venv-build313"
$venvPython = Join-Path $venvPath "Scripts\python.exe"

if (-not (Test-Path $venvPython)) {
    Invoke-CheckedPython $Python @("-m", "venv", $venvPath)
}

Invoke-CheckedPython $venvPython @("-c", "import sys; assert sys.version_info[:3] == (3,13,16)")
if (-not $SkipInstall) {
    # uv-created virtual environments may not contain pip yet.
    & $venvPython -c "import importlib.util,sys; sys.exit(0 if importlib.util.find_spec('pip') else 1)"
    if ($LASTEXITCODE -ne 0) {
        Invoke-CheckedPython $venvPython @("-m", "ensurepip", "--upgrade")
    }
    Invoke-CheckedPython $venvPython @("-m", "pip", "install", "--require-hashes", "-r", "requirements-build.txt")
}
Invoke-CheckedPython $venvPython @("-B", "-m", "unittest", "-v", "test_review", "test_release")
$prepareArgs = @("release_tools.py", "prepare")
if ($RequirePublicRelease) { $prepareArgs += "--require-public" }
Invoke-CheckedPython $venvPython $prepareArgs

# Keep the working release until the new build has completed successfully.
$stagePath = Join-Path $PSScriptRoot ("build\release-" + [guid]::NewGuid().ToString("N"))
Invoke-CheckedPython $venvPython @("-m", "PyInstaller", "--clean", "-y", "--distpath", $stagePath, "easyrename.spec")
Invoke-CheckedPython $venvPython @("release_tools.py", "package", "--stage", $stagePath)
Write-Host "Build and package finished. See dist and RELEASE_STATUS.md."
