# Installs InsanePrime Game Studio for the current Windows user and puts its icon on the OneDrive desktop.
# Usage: powershell -ExecutionPolicy Bypass -File install_windows.ps1 [-Source <folder>] [-SkipTests]
#        [-Commit <sha>] [-Channel stable|preview]
# Games (OneDrive\Documents\InsanePrime Games) and settings (%LOCALAPPDATA%\InsanePrime) are never touched; only the
# program in %LOCALAPPDATA%\InsanePrimeStudio\app is replaced. It writes app\version.json (commit, channel, tests).
param([string]$Source = '', [switch]$SkipTests, [string]$Commit = '', [string]$Channel = 'stable')
$ErrorActionPreference = 'Stop'
$repoApi = 'https://api.github.com/repos/hawpetossjustin25-collab/insaneprime/commits/main'
$repoArchive = 'https://github.com/hawpetossjustin25-collab/insaneprime/archive'
$root = Join-Path $env:LOCALAPPDATA 'InsanePrimeStudio'
$app = Join-Path $root 'app'

$py = (Get-ChildItem "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe" -ErrorAction SilentlyContinue |
       Sort-Object FullName -Descending | Select-Object -First 1).FullName
if (-not $py) { $py = (Get-Command python -ErrorAction SilentlyContinue).Source }
if (-not $py) { throw 'Python 3 not found' }
$pyw = Join-Path (Split-Path $py) 'pythonw.exe'

New-Item -ItemType Directory -Force -Path $root | Out-Null
$lock = Join-Path $root 'installing.lock'
Set-Content -Path $lock -Value (Get-Date -Format o)
try {
# Only the InsanePrime program stops; Jarvis Book Writer (-m jarvis_books) keeps running.
Get-CimInstance Win32_Process -Filter "Name = 'pythonw.exe' OR Name = 'python.exe'" |
    Where-Object { $_.CommandLine -like '*-m insaneprime*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
$tmp = Join-Path $root 'extract'
Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
if ($Source) {
    New-Item -ItemType Directory -Force -Path $tmp | Out-Null
    Copy-Item -Recurse -Force $Source (Join-Path $tmp 'src')
    if (-not $Commit -and (Test-Path (Join-Path $Source '.git'))) {
        $Commit = (& git -C $Source rev-parse HEAD 2>$null)
    }
} else {
    if (-not $Commit) { $Commit = (Invoke-RestMethod -UseBasicParsing $repoApi).sha }
    $zip = Join-Path $root 'src.zip'
    Invoke-WebRequest -UseBasicParsing "$repoArchive/$Commit.zip" -OutFile $zip
    Expand-Archive -Force $zip $tmp
    Remove-Item -Force $zip
}
# The new copy is installed and tested in app.new; the working app is only replaced once that passed.
$new = Join-Path $root 'app.new'
Remove-Item -Recurse -Force $new -ErrorAction SilentlyContinue
Move-Item (Get-ChildItem $tmp | Select-Object -First 1).FullName $new
Remove-Item -Recurse -Force $tmp

$tests = @{ ran = $false }
$ErrorActionPreference = 'Continue'
& $py -m pip install --user --quiet --disable-pip-version-check -r (Join-Path $new 'requirements-dev.txt') 2>&1 |
    Select-Object -Last 3
& $py -c "import PyQt6.QtWidgets, PyQt6.QtNetwork, requests"
if ($LASTEXITCODE -ne 0) { throw 'dependency install failed' }
if ($Commit) {
    @{ commit = "$Commit".Trim().ToLower(); channel = $Channel; tests = @{ ran = $false; summary = 'tests running' }
       installed_at = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() } |
        ConvertTo-Json -Depth 4 | Set-Content -Encoding UTF8 (Join-Path $new 'version.json')
}
if (-not $SkipTests) {
    Push-Location $new
    $summary = & $py -m pytest -q -p no:cacheprovider 2>&1 | Select-Object -Last 3
    $testExit = $LASTEXITCODE
    $summary
    $tests = @{ ran = $true; exit = $testExit; summary = (($summary | Out-String).Trim()) }
    Pop-Location
    if ($testExit -ne 0) { throw "tests failed ($testExit)" }
}
if ($Commit) {
    @{ commit = "$Commit".Trim().ToLower(); channel = $Channel; tests = $tests
       installed_at = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() } |
        ConvertTo-Json -Depth 4 | Set-Content -Encoding UTF8 (Join-Path $new 'version.json')
}
$old = Join-Path $root 'app.old'
Remove-Item -Recurse -Force $old -ErrorAction SilentlyContinue
$ErrorActionPreference = 'Stop'
if (Test-Path $app) { Move-Item $app $old }
try {
    Move-Item $new $app
} catch {
    if ((Test-Path $old) -and -not (Test-Path $app)) { Move-Item $old $app }  # the working program goes back
    throw "the new copy couldn't be put in place: $_"
}
Remove-Item -Recurse -Force $old -ErrorAction SilentlyContinue
# The launcher puts tested automatic updates in place at start and rolls them back (insaneprime\launcher.py).
Copy-Item -Force (Join-Path $app 'insaneprime\launcher.py') (Join-Path $root 'launcher.pyw')
Remove-Item -Recurse -Force (Join-Path $root 'app.next'), (Join-Path $root 'app.next.tmp') -ErrorAction SilentlyContinue
@{ state = 'ok'; commit = "$Commit".Trim().ToLower(); installed_by = 'installer'
   at = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() } | ConvertTo-Json | Set-Content -Encoding UTF8 (Join-Path $root 'update-state.json')
} finally {
    Remove-Item -Force $lock -ErrorAction SilentlyContinue
}

# Justin's icons go on the OneDrive desktop; the plain desktop only when OneDrive isn't there.
$desktop = if ($env:OneDrive) { Join-Path $env:OneDrive 'Desktop' } else { '' }
if (-not $desktop -or -not (Test-Path $desktop)) { $desktop = [Environment]::GetFolderPath('Desktop') }
$lnk = Join-Path $desktop 'InsanePrime Game Studio.lnk'
$shell = New-Object -ComObject WScript.Shell
$s = $shell.CreateShortcut($lnk)
$s.TargetPath = $pyw
$s.Arguments = '"' + (Join-Path $root 'launcher.pyw') + '"'
$s.WorkingDirectory = $root  # not app: Windows won't rename a folder that is a working directory
$s.IconLocation = (Join-Path $app 'insaneprime\assets\insaneprime.ico') + ',0'
$s.Description = 'InsanePrime Game Studio'
$s.Save()
Write-Output "INSTALLED $app"
Write-Output "SHORTCUT $lnk"
