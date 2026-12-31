param([string]$Python = 'python')
$ErrorActionPreference = 'Stop'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    $version = (Get-Content VERSION -Raw).Trim()
    $name = "MemoFlow-v$version"
    $msi = ".\dist\$name-Setup-x64.msi"
    $zip = ".\dist\$name-Portable-x64.zip"
    if ((Test-Path $msi) -or (Test-Path $zip)) { throw 'Release already exists' }
    & $Python -m unittest discover -s tests -v
    if ($LASTEXITCODE) { throw 'Tests failed' }
    & $Python -m PyInstaller --clean --noconfirm --onefile --windowed --name MemoFlow --icon frontend\memo.ico --version-file packaging\version.txt --add-data 'frontend;frontend' main.py
    if ($LASTEXITCODE) { throw 'EXE build failed' }
    & powershell.exe -NoProfile -File .\packaging\build-msi.ps1 -Exe .\dist\MemoFlow.exe -OutputPath $msi
    if ($LASTEXITCODE) { throw 'MSI build failed' }
    Compress-Archive -LiteralPath .\dist\MemoFlow.exe -DestinationPath $zip
    Get-FileHash -LiteralPath $msi,$zip,'.\dist\MemoFlow.exe' -Algorithm SHA256 |
        ForEach-Object { $_.Hash + '  ' + (Split-Path -Leaf $_.Path) } |
        Set-Content -LiteralPath .\dist\SHA256SUMS.txt -Encoding ASCII
} finally {
    Pop-Location
}
