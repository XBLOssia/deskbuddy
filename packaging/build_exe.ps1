param([switch]$Force, [switch]$Preview, [switch]$Stage, [switch]$WithNameAlerts, [switch]$WithGoogleCalendar)

$ErrorActionPreference = 'Stop'
$project = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$output = Join-Path $project $(if ($Preview) { 'Desk Buddy Preview.exe' } else { 'Desk Buddy.exe' })
if (-not $Stage -and (Test-Path -LiteralPath $output) -and -not $Force) {
    throw "$output already exists. Close the app and run this script with -Force to replace it."
}

# Only copy the curated public runtime artwork. The source tree also contains
# ignored private Library exports and production archives: never bundle it whole.
$assetFiles = @(
    'appearance.json', 'spritesheet.png', 'LICENSE-ART.md',
    'skins/default.png', 'skins/working.png', 'skins/attention.png',
    'skins/done.png', 'skins/name.png', 'skins/exhausted.png',
    'skins/low_idle.png', 'skins/low_working.png',
    'skins/exhausted_idle.png', 'skins/exhausted_working.png',
    'symbols/idle.png', 'symbols/working.png', 'symbols/attention.png',
    'symbols/done.png', 'symbols/name.png', 'symbols/exhausted.png',
    'symbols/low_idle.png', 'symbols/low_working.png',
    'symbols/status-motion.png',
    'symbols/exhausted_idle.png', 'symbols/exhausted_working.png'
)
$buildBase = Join-Path $project '.local/packaging'
$runDir = Join-Path $buildBase ([IO.Path]::GetRandomFileName())
$stagedPet = Join-Path $runDir 'input/assets/pets/diogenes'
New-Item -ItemType Directory -Force -Path (Join-Path $stagedPet 'skins') | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $stagedPet 'symbols') | Out-Null
foreach ($file in $assetFiles) {
    Copy-Item -LiteralPath (Join-Path $project "assets/pets/diogenes/$file") -Destination (Join-Path $stagedPet $file)
}
$stagedRobot = Join-Path $runDir 'input/assets/pets/robot'
New-Item -ItemType Directory -Force -Path (Join-Path $stagedRobot 'symbols') | Out-Null
foreach ($file in $assetFiles | Where-Object { $_ -like 'symbols/*' }) {
    Copy-Item -LiteralPath (Join-Path $project "assets/pets/robot/$file") -Destination (Join-Path $stagedRobot $file)
}
$stagedClock = Join-Path $runDir 'input/assets/clock'
New-Item -ItemType Directory -Force -Path $stagedClock | Out-Null
foreach ($file in @('Bangers-Regular.ttf', 'Bangers-OFL.txt')) {
    Copy-Item -LiteralPath (Join-Path $project "assets/clock/$file") -Destination $stagedClock
}

$toolPaths = @('.local/packaging-tools', '.local/solar-tools', '.local/timezone-tools',
    '.local/hardware-tools', '.local/approval-tools', '.local/tray-tools', '.local/image-tools')
$nameArgs = @()
if ($WithNameAlerts) {
    $toolPaths += '.local/name-alert-tools'
    $nameArgs = @('--collect-all', 'vosk', '--collect-all', '_sounddevice_data', '--hidden-import', 'sounddevice')
}
if ($WithGoogleCalendar) {
    $toolPaths += '.local/calendar-tools'
}
$toolDirs = $toolPaths |
    ForEach-Object { Join-Path $project $_ } | Where-Object { Test-Path -LiteralPath $_ }
$oldPythonPath = $env:PYTHONPATH
try {
    $env:PYTHONPATH = (($toolDirs + @($project)) | Where-Object { $_ }) -join ';'
    python -c "import PyInstaller, astral, tzdata, serial, websockets, pystray, PIL.ImageTk"
    if ($LASTEXITCODE -ne 0) { throw 'Missing build dependencies. See docs/WINDOWS-EXE.md.' }
    if ($WithNameAlerts) {
        python -c "import sounddevice, vosk"
        if ($LASTEXITCODE -ne 0) { throw 'Missing name alert dependencies. See docs/WINDOWS-EXE.md.' }
    }
    if ($WithGoogleCalendar) {
        python -c "import google_auth_oauthlib.flow, google.auth.transport.requests"
        if ($LASTEXITCODE -ne 0) { throw 'Missing Google Calendar dependencies. See docs/WINDOWS-EXE.md.' }
    }
    python -m PyInstaller --noconfirm --clean --onefile --windowed --name 'Desk Buddy' `
        --paths $project --distpath (Join-Path $runDir 'dist') --workpath (Join-Path $runDir 'work') `
        --specpath (Join-Path $runDir 'spec') --add-data "$(Join-Path $runDir 'input/assets');assets" `
        --collect-submodules astral --collect-data tzdata --hidden-import tzdata `
        --hidden-import serial --hidden-import firmware.prism_test.setup_prism `
        @nameArgs `
        (Join-Path $project 'packaging/desktop_entry.py')
    if ($LASTEXITCODE -ne 0) { throw 'Executable build failed.' }
    $bundle = Join-Path $runDir 'dist/Desk Buddy.exe'
    if ($Stage) {
        Write-Output "Built $bundle"
    } else {
        Copy-Item -LiteralPath $bundle -Destination $output -Force:$Force
        Write-Output "Built $output"
    }
} finally {
    $env:PYTHONPATH = $oldPythonPath
}
