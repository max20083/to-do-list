# Install to-do daemon into Windows Startup (alerts + hold F8 for voice).
#
# Prerequisites (once):
#   1) Python 3.11+ from python.org — tick "Add python.exe to PATH"
#   2) ffmpeg in PATH (winget install Gyan.FFmpeg) — for Whisper STT
#   3) Microphone allowed for desktop apps in Windows Privacy settings
#
# Usage (PowerShell, from project folder):
#   Set-ExecutionPolicy -Scope Process Bypass
#   python -m pip install -r requirements.txt
#   .\install_watcher_windows.ps1

$ErrorActionPreference = "Stop"

$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$WatcherPy = Join-Path $ProjectDir "alert_watcher.py"
$Req = Join-Path $ProjectDir "requirements.txt"

if (-not (Test-Path $WatcherPy)) {
    Write-Error "alert_watcher.py not found in $ProjectDir"
}

$Python = $null
$Pythonw = $null
foreach ($name in @("python.exe", "py.exe")) {
    $cmd = Get-Command $name -ErrorAction SilentlyContinue
    if ($cmd) {
        $Python = $cmd.Source
        break
    }
}
if (-not $Python) {
    Write-Error "Python not found in PATH. Install Python 3 from python.org (Add to PATH)."
}

# Prefer pythonw (no console window) next to python.exe
if ($Python -match "python\.exe$") {
    $candidate = $Python -replace "python\.exe$", "pythonw.exe"
    if (Test-Path $candidate) { $Pythonw = $candidate }
}
if (-not $Pythonw) { $Pythonw = $Python }

if (Test-Path $Req) {
    Write-Host "Installing dependencies..."
    & $Python -m pip install -r $Req
}

# Stop previous daemon if PID file exists
$PidFile = Join-Path $ProjectDir "alert_watcher.pid"
if (Test-Path $PidFile) {
    $old = Get-Content $PidFile -ErrorAction SilentlyContinue
    if ($old) {
        Stop-Process -Id ([int]$old) -Force -ErrorAction SilentlyContinue
    }
    Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
}

$Startup = [Environment]::GetFolderPath("Startup")
$ShortcutPath = Join-Path $Startup "to-do-alert-watcher.lnk"

$Wsh = New-Object -ComObject WScript.Shell
$Shortcut = $Wsh.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = $Pythonw
$Shortcut.Arguments = "`"$WatcherPy`""
$Shortcut.WorkingDirectory = $ProjectDir
$Shortcut.WindowStyle = 7
$Shortcut.Description = "to-do daemon: timed alerts + hold F8 for voice"
$Shortcut.Save()

Write-Host "OK: Startup shortcut created:"
Write-Host "  $ShortcutPath"
Write-Host "Launcher: $Pythonw"
Write-Host "Script:   $WatcherPy"
Write-Host ""
Write-Host "Starting daemon now..."
$env:PYTHONUNBUFFERED = "1"
Start-Process -FilePath $Pythonw -ArgumentList "`"$WatcherPy`"" -WorkingDirectory $ProjectDir -WindowStyle Hidden
Write-Host ""
Write-Host "Done."
Write-Host "  TUI:        python main.py"
Write-Host "  Voice:      hold F8 → «поставь задачу … на …» / «закрой задачу …»"
Write-Host "  Alerts:     toast even if TUI is closed"
Write-Host ""
Write-Host "If F8 does nothing: run terminal as normal user (not admin) and allow mic access."
Write-Host "If no speech recognition: install ffmpeg (winget install Gyan.FFmpeg) and reopen the terminal."
