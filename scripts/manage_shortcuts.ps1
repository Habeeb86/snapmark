param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("create", "remove")]
    [string]$Action,

    [string]$AppDir = "",
    [string[]]$TargetDirs = @()
)

if ($TargetDirs.Count -eq 0) {
    $TargetDirs = @(
        [Environment]::GetFolderPath("Desktop"),
        [Environment]::GetFolderPath("Programs")
    )
}

if ($Action -eq "remove") {
    foreach ($dir in $TargetDirs) {
        if (-not $dir) { continue }
        $lnk = Join-Path $dir "SnapMark.lnk"
        if (Test-Path $lnk) {
            Remove-Item -Force $lnk
        }
    }
    exit 0
}

if (-not $AppDir) {
    throw "AppDir is required for Action=create"
}

$ws = New-Object -ComObject WScript.Shell
$target = Join-Path $AppDir ".venv\Scripts\pythonw.exe"
$mainPy = Join-Path $AppDir "main.py"
$icon = Join-Path $AppDir "snapmark.ico"

foreach ($dir in $TargetDirs) {
    if (-not $dir -or -not (Test-Path $dir)) { continue }
    $lnkPath = Join-Path $dir "SnapMark.lnk"
    $sc = $ws.CreateShortcut($lnkPath)
    $sc.TargetPath = $target
    $sc.Arguments = "`"$mainPy`""
    $sc.WorkingDirectory = $AppDir
    if (Test-Path $icon) {
        $sc.IconLocation = "$icon,0"
    }
    $sc.Description = "SnapMark - Screen Capture and Object Annotator"
    $sc.Save()
}
