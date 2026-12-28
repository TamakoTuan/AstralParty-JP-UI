$ErrorActionPreference = 'Stop'

$Expected = @{
    gamedata = '4a0715c43e6a07bae29a92498c68020070ea73705e4f17dcb31a82975529d181'
    langslot = '9a06217718338a59b040ee238a3068471d839eae3cab4ed892595b099e9d6078'
}
$Patched = @{
    gamedata = '381ea8689071c973879664dac491336ad95b871bef0aa7a5fd31b768c67a447e'
    langslot = '135ec5baa3b893b364c6bada67cd62ce0f849858092e67ac0929f6c0016c8ba5'
}
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$State = Join-Path $env:LOCALAPPDATA 'AstralPartyJpUi'
$BackupDir = Join-Path $State 'manual-backup'

function Get-Hash([string]$Path) {
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Find-Game {
    if ($env:ASTRAL_PARTY_DIR -and (Test-Path -LiteralPath $env:ASTRAL_PARTY_DIR -PathType Container)) {
        return (Resolve-Path -LiteralPath $env:ASTRAL_PARTY_DIR).Path
    }
    $roots = @()
    try {
        $steam = (Get-ItemProperty -LiteralPath 'HKCU:\Software\Valve\Steam' -ErrorAction Stop).SteamPath
        if ($steam) { $roots += $steam }
    } catch {}
    foreach ($root in @($roots)) {
        $vdf = Join-Path $root 'steamapps\libraryfolders.vdf'
        if (Test-Path -LiteralPath $vdf -PathType Leaf) {
            $text = Get-Content -LiteralPath $vdf -Raw
            foreach ($m in [regex]::Matches($text, '"path"\s+"([^"]+)"')) {
                $roots += ($m.Groups[1].Value -replace '\\\\', '\')
            }
        }
    }
    foreach ($root in @($roots)) {
        $candidate = Join-Path $root 'steamapps\common\Astral Party'
        if (Test-Path -LiteralPath $candidate -PathType Container) {
            return (Resolve-Path -LiteralPath $candidate).Path
        }
    }
    $manual = Read-Host 'Astral Party folder was not found. Enter the game folder path'
    if (-not (Test-Path -LiteralPath $manual -PathType Container)) { throw 'Game folder does not exist.' }
    return (Resolve-Path -LiteralPath $manual).Path
}

function Find-CnBranch([string]$GameDir) {
    $branch = Get-ChildItem -LiteralPath $GameDir -Directory | Where-Object {
        Test-Path -LiteralPath (Join-Path $_.FullName 'AstralParty_CN_Data\il2cpp_data')
    } | Select-Object -First 1
    if (-not $branch) { throw 'CN branch was not found.' }
    return $branch.FullName
}

if (Get-Process -Name 'AstralParty_CN' -ErrorAction SilentlyContinue) {
    throw 'The CN game is running. Close it before restoring.'
}

$Game = Find-Game
$Branch = Find-CnBranch $Game
$Cache = Join-Path $Branch 'AstralParty_CN_Data\com.unity.addressables\AssetBundles'
$Targets = @{
    gamedata = @{
        Path = Join-Path $Cache 'be8a6f7fa87357b26096b5a0ada25e0b\c93e0fa9c3853eb790aaf14223731604\__data'
        Backup = Join-Path $BackupDir 'gamedata.original.bundle'
    }
    langslot = @{
        Path = Join-Path $Cache 'd708472a611c14032aa4d70e96daa433\86b16395c1f06d5bff7463e8e685ed13\__data'
        Backup = Join-Path $BackupDir 'langslot.original.bundle'
    }
}

foreach ($kind in $Targets.Keys) {
    $target = $Targets[$kind].Path
    $backupFile = $Targets[$kind].Backup
    if (-not (Test-Path -LiteralPath $target -PathType Leaf)) {
        Write-Host "Skipped (bundle not found): $target"
        continue
    }
    $current = Get-Hash $target
    if ($current -eq $Expected[$kind]) {
        Write-Host "Already original: $target"
        continue
    }
    if ($current -ne $Patched[$kind]) {
        Write-Host "Skipped (game updated or file changed): $target"
        continue
    }
    if (-not (Test-Path -LiteralPath $backupFile -PathType Leaf)) {
        Write-Host "Skipped (backup missing): $target"
        continue
    }
    if ((Get-Hash $backupFile) -ne $Expected[$kind]) {
        Write-Host "Skipped (backup verification failed): $target"
        continue
    }
    Copy-Item -LiteralPath $backupFile -Destination $target -Force
    if ((Get-Hash $target) -ne $Expected[$kind]) { throw "Restore verification failed: $target" }
    Write-Host "Restored: $target"
}

Write-Host 'Restore finished.'
