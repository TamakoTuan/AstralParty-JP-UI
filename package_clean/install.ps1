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
$PayloadDir = Join-Path $Here 'payload'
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

function Get-Targets([string]$Branch) {
    $cache = Join-Path $Branch 'AstralParty_CN_Data\com.unity.addressables\AssetBundles'
    return @{
        gamedata = @{
            Path = Join-Path $cache 'be8a6f7fa87357b26096b5a0ada25e0b\c93e0fa9c3853eb790aaf14223731604\__data'
            File = 'GameData_CN_jp.bundle'
            Backup = 'gamedata.original.bundle'
        }
        langslot = @{
            Path = Join-Path $cache 'd708472a611c14032aa4d70e96daa433\86b16395c1f06d5bff7463e8e685ed13\__data'
            File = 'Simplified_Chinese_slot_jp.bundle'
            Backup = 'langslot.original.bundle'
        }
    }
}

if (Get-Process -Name 'AstralParty_CN' -ErrorAction SilentlyContinue) {
    throw 'The CN game is running. Close it before installing.'
}

$Game = Find-Game
$Branch = Find-CnBranch $Game
$Targets = Get-Targets $Branch
New-Item -ItemType Directory -Path $BackupDir -Force | Out-Null

$NeedsRebuild = $false
foreach ($kind in $Targets.Keys) {
    $target = $Targets[$kind].Path
    $payloadFile = Join-Path $PayloadDir $Targets[$kind].File
    if (-not (Test-Path -LiteralPath $target -PathType Leaf)) { $NeedsRebuild = $true; continue }
    $current = Get-Hash $target
    $new = Get-Hash $payloadFile
    if ($current -ne $new -and $current -ne $Expected[$kind]) { $NeedsRebuild = $true }
}
if ($NeedsRebuild) {
    throw 'This package does not match the current game version. Download a newer release.'
}

foreach ($kind in $Targets.Keys) {
    $target = $Targets[$kind].Path
    $payloadFile = Join-Path $PayloadDir $Targets[$kind].File
    $backupFile = Join-Path $BackupDir $Targets[$kind].Backup
    if (-not (Test-Path -LiteralPath $target -PathType Leaf)) {
        throw "Bundle not found: $target. This package is for a different game version."
    }
    if (-not (Test-Path -LiteralPath $payloadFile -PathType Leaf)) {
        throw "Payload file missing: $payloadFile"
    }
    $current = Get-Hash $target
    $new = Get-Hash $payloadFile
    if ($current -eq $new) {
        Write-Host "Already patched: $target"
        continue
    }
    if ($current -ne $Expected[$kind]) {
        throw "Unsupported bundle version: $target. Download a package built for this game version."
    }
    if ((Test-Path -LiteralPath $backupFile -PathType Leaf) -and (Get-Hash $backupFile) -eq $Expected[$kind]) {
        Write-Host "Using existing original backup: $backupFile"
    } else {
        Copy-Item -LiteralPath $target -Destination $backupFile -Force
        if ((Get-Hash $backupFile) -ne $Expected[$kind]) { throw "Backup verification failed: $backupFile" }
    }
    Copy-Item -LiteralPath $payloadFile -Destination $target -Force
    if ((Get-Hash $target) -ne $new) { throw "Write verification failed: $target" }
    Write-Host "Applied: $target"
}

Write-Host "Done. Original files are backed up in: $BackupDir"
Write-Host "Start the CN game from Steam."
