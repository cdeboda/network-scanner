# Gets the python folder for Network Scanner after downloading the source from GitHub.
# Double-click Setup.bat in the main folder to run it. It needs internet and takes about a minute.
# It makes the same python folder as the full zip: the package, its SHA-256 and the parts to leave
# out are in python-package.json, which build.py uses too. Nothing is installed on the PC itself.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # much faster downloads

$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root 'python'
$Unfinished = Join-Path $Root 'python.unfinished'   # beside python, so the last step is only a rename
$Temp = Join-Path ([IO.Path]::GetTempPath()) ('network-scanner-setup-' + [guid]::NewGuid().ToString('N'))

function Remove-Folder($Path) {
    # A virus scanner or OneDrive can hold a new file for a moment.
    foreach ($wait in 200, 500, 1000, 2000, 0) {
        if (-not (Test-Path -LiteralPath $Path)) { return }
        try { Remove-Item -LiteralPath $Path -Recurse -Force; return }
        catch { if (-not $wait) { throw }; Start-Sleep -Milliseconds $wait }
    }
}

if (Test-Path -LiteralPath (Join-Path $Python 'python.exe')) {
    Write-Host 'The python folder is already here, so nothing was changed.'
    Write-Host 'Start the app with "Network Scanner.bat".'
    exit 0
}

$mutex = New-Object Threading.Mutex($false, 'Local\NetworkScannerSetup')
$mine = $false
$code = 1
try {
    try { $mine = $mutex.WaitOne(0) } catch [Threading.AbandonedMutexException] { $mine = $true }
    if (-not $mine) { throw 'Setup is already running in another window.' }
    if (-not [Environment]::Is64BitOperatingSystem) { throw 'Network Scanner needs 64-bit Windows.' }
    if (-not (Test-Path -LiteralPath (Join-Path $Root 'app\main.py'))) { throw 'The app folder is missing. Extract the whole zip first.' }
    if (Test-Path -LiteralPath $Python) { throw 'There is already a python folder here without python.exe in it. Delete or rename that folder first.' }
    # Left behind if an earlier setup window was closed partway
    Remove-Folder $Unfinished
    [IO.Directory]::GetDirectories([IO.Path]::GetTempPath(), 'network-scanner-setup-*') | ForEach-Object { try { Remove-Folder $_ } catch { } }
    New-Item -ItemType Directory -Path $Temp | Out-Null

    $package = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'python-package.json')) | ConvertFrom-Json
    $file = Join-Path $Temp 'python.nupkg'
    Write-Host "Downloading Python $($package.version)..."
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest ($package.url -f $package.version) -OutFile $file -UseBasicParsing

    $stream = [IO.File]::OpenRead($file)
    $sha = [Security.Cryptography.SHA256]::Create()
    try { $found = [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-', '').ToLower() } finally { $stream.Dispose() }
    if ($found -ne $package.sha256) { throw "The download is not the expected Python $($package.version) file, so it was not used." }

    Write-Host 'Extracting it...'
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $zip = [IO.Compression.ZipFile]::OpenRead($file)
    try {
        foreach ($entry in $zip.Entries) {
            if (-not $entry.FullName.StartsWith('tools/') -or $entry.FullName.EndsWith('/')) { continue }
            $name = $entry.FullName.Substring(6)
            if ($name.Contains('__pycache__') -or ($package.leaveOut | Where-Object { $name.StartsWith($_, [StringComparison]::Ordinal) })) { continue }
            $target = Join-Path $Unfinished $name.Replace('/', '\')
            [IO.Directory]::CreateDirectory((Split-Path -Parent $target)) | Out-Null
            [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $target)
        }
    }
    finally { $zip.Dispose() }

    Write-Host 'Checking that it works...'
    & (Join-Path $Unfinished 'python.exe') -I -B -c 'import ctypes, http.server, ssl, zipfile'
    if ($LASTEXITCODE -ne 0) { throw 'Python did not start.' }

    foreach ($wait in 200, 500, 1000, 2000, 0) {
        try { [IO.Directory]::Move($Unfinished, $Python); break }
        catch { if (-not $wait) { throw }; Start-Sleep -Milliseconds $wait }
    }
    Write-Host ''
    Write-Host 'Done. Start the app with "Network Scanner.bat".'
    $code = 0
}
catch {
    Write-Host ''
    Write-Host "Setup did not finish: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host 'Nothing else was changed, so you can run Setup.bat again.'
    Write-Host 'If the download is blocked, use the full zip instead. It already has the python folder.'
}
finally {
    # Also runs after Ctrl+C. If the window is closed, the next run cleans up instead.
    try { if ($mine) { Remove-Folder $Unfinished; $mutex.ReleaseMutex() } } catch { }
    try { Remove-Folder $Temp } catch { }
}
exit $code
