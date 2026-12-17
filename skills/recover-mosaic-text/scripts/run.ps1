# Pass arguments through to Python without interpreting the image name as a command.
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONIOENCODING = 'utf-8'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$paths = @()
if ($env:MOSAIC_PYTHON) {
    $paths = @($env:MOSAIC_PYTHON)
} else {
    if ($env:VIRTUAL_ENV) { $paths += Join-Path $env:VIRTUAL_ENV 'Scripts\python.exe' }
    foreach ($name in @('python.exe','python3.exe')) {
        $command = Get-Command $name -CommandType Application -ErrorAction SilentlyContinue
        if ($command -and $command.Source -notmatch '\\WindowsApps\\') { $paths += $command.Source }
    }
    $paths += @(Get-ChildItem -Path "$env:LOCALAPPDATA\Programs\Python\Python*\python.exe","$env:USERPROFILE\AppData\Local\Programs\Python\Python*\python.exe","$env:ProgramFiles\Python*\python.exe","$env:USERPROFILE\miniconda3\python.exe","$env:USERPROFILE\anaconda3\python.exe" -File -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName })
}
foreach ($py in ($paths | Select-Object -Unique)) {
    if (!(Test-Path -LiteralPath $py -PathType Leaf)) {continue}
    & $py -B -c 'import sys,numpy,PIL; from scipy.optimize import milp; assert sys.version_info >= (3,9)' 2>$null
    if ($LASTEXITCODE -eq 0) {
        & $py -B (Join-Path $PSScriptRoot 'recover.py') @args
        exit $LASTEXITCODE
    }
}
throw 'Need Windows Python 3.9+ with numpy, Pillow and scipy>=1.9. Set MOSAIC_PYTHON to python.exe or run recover.py directly.'

