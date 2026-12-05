[CmdletBinding()]
param(
    [ValidateSet('Build', 'Import', 'Verify', 'Navigation', 'Courtyard5', 'VerifyCourtyard5',
                 'Courtyard5Winter', 'VerifyCourtyard5Winter', 'Courtyard5CurbSnow',
                 'VerifyCourtyard5CurbSnow', 'StreetSnow', 'VerifyStreetSnow',
                 'Courtyard5Snowfall', 'VerifyCourtyard5Snowfall',
                 'StreetSnowfall', 'VerifyStreetSnowfall', 'WinterMenu',
                 'StreetNoGrass', 'VerifyStreetNoGrass', 'House5SnowDetails',
                 'VerifyHouse5SnowDetails', 'StreetSnowScans', 'VerifyStreetSnowScans',
                 'House5WinterPalette', 'VerifyHouse5WinterPalette',
                 'House5SnowJoin', 'VerifyHouse5SnowJoin',
                 'House5CurbReveal', 'VerifyHouse5CurbReveal',
                 'StreetSnowContacts', 'VerifyStreetSnowContacts',
                 'StreetWinterFacades', 'VerifyStreetWinterFacades', 'SnowTrialMaterial', 'Open', 'Play')]
    [string]$Mode = 'Open',
    [string]$UnrealRoot = 'C:\Program Files\Epic Games\UE_5.8',
    [string]$UnrealProject,
    [string]$TransferRoot,
    [string]$AutoSdkRoot,
    [string]$MenuPhoto,
    [string[]]$UnrealArguments = @()
)

$ErrorActionPreference = 'Stop'
if (!$UnrealProject) { $UnrealProject = Join-Path $PSScriptRoot 'Pereulki.uproject' }
if (!$TransferRoot) { $TransferRoot = Join-Path $PSScriptRoot 'Transfer' }
$UnrealProject = (Resolve-Path -LiteralPath $UnrealProject).Path
$UnrealRoot = (Resolve-Path -LiteralPath $UnrealRoot).Path
$editor = Join-Path $UnrealRoot 'Engine\Binaries\Win64\UnrealEditor.exe'
$editorCmd = Join-Path $UnrealRoot 'Engine\Binaries\Win64\UnrealEditor-Cmd.exe'
if (!(Test-Path -LiteralPath $editorCmd -PathType Leaf)) { throw "UnrealEditor-Cmd.exe: $editorCmd" }

if ($Mode -eq 'Build') {
    $options = @{ EngineRoot = $UnrealRoot }
    if ($AutoSdkRoot) { $options.AutoSdkRoot = $AutoSdkRoot }
    if ($UnrealProject -ne (Join-Path $PSScriptRoot 'Pereulki.uproject')) {
        throw 'Build mode uses the project beside Run-Editor.ps1.'
    }
    & (Join-Path $PSScriptRoot 'Scripts\Build-Native.ps1') @options
    return
}

if ($Mode -eq 'Open' -or $Mode -eq 'Play') {
    $argsForEditor = @('"' + $UnrealProject + '"')
    if ($Mode -eq 'Play') { $argsForEditor += '/Game/Pereulki/Maps/Street'; $argsForEditor += '-game' }
    $argsForEditor += $UnrealArguments
    Start-Process -FilePath $editor -ArgumentList $argsForEditor -WindowStyle Normal
    return
}

$env:PEREULKI_ROOT = $PSScriptRoot
if ($Mode -notin @('WinterMenu', 'StreetNoGrass', 'VerifyStreetNoGrass')) {
    $env:PEREULKI_TRANSFER = (Resolve-Path -LiteralPath $TransferRoot).Path
}
$script = switch ($Mode) {
    'Import' { 'import_street.py' }
    'Verify' { 'verify_street.py' }
    'Navigation' { 'validate_street_navigation.py' }
    'Courtyard5' { 'courtyard5.py' }
    'VerifyCourtyard5' { 'courtyard5.py' }
    'Courtyard5Winter' { 'courtyard5_winter.py' }
    'VerifyCourtyard5Winter' { 'courtyard5_winter.py' }
    'Courtyard5CurbSnow' { 'courtyard5_curb_snow.py' }
    'VerifyCourtyard5CurbSnow' { 'courtyard5_curb_snow.py' }
    'StreetSnow' { 'street_snow.py' }
    'VerifyStreetSnow' { 'street_snow.py' }
    'Courtyard5Snowfall' { 'courtyard5_snowfall.py' }
    'VerifyCourtyard5Snowfall' { 'courtyard5_snowfall.py' }
    'StreetSnowfall' { 'courtyard5_snowfall.py' }
    'VerifyStreetSnowfall' { 'courtyard5_snowfall.py' }
    'WinterMenu' { 'import_winter_menu.py' }
    'StreetNoGrass' { 'street_no_grass.py' }
    'VerifyStreetNoGrass' { 'street_no_grass.py' }
    'House5SnowDetails' { 'house5_snow_details.py' }
    'VerifyHouse5SnowDetails' { 'house5_snow_details.py' }
    'House5WinterPalette' { 'house5_winter_palette.py' }
    'VerifyHouse5WinterPalette' { 'house5_winter_palette.py' }
    'House5SnowJoin' { 'house5_snow_join.py' }
    'VerifyHouse5SnowJoin' { 'house5_snow_join.py' }
    'House5CurbReveal' { 'house5_curb_reveal.py' }
    'VerifyHouse5CurbReveal' { 'house5_curb_reveal.py' }
    'StreetSnowContacts' { 'street_snow_contacts.py' }
    'VerifyStreetSnowContacts' { 'street_snow_contacts.py' }
    'StreetWinterFacades' { 'street_winter_facades.py' }
    'VerifyStreetWinterFacades' { 'street_winter_facades.py' }
    'SnowTrialMaterial' { 'import_snow004.py' }
    'StreetSnowScans' { 'street_snow_scans.py' }
    'VerifyStreetSnowScans' { 'street_snow_scans.py' }
}
$script = Join-Path $PSScriptRoot "Scripts\unreal\$script"
$saved = Join-Path (Split-Path -Parent $UnrealProject) 'Saved'
New-Item -ItemType Directory -Force -Path $saved | Out-Null
$report = Join-Path $saved "Street$Mode.json"
if ($Mode -eq 'WinterMenu') {
    if (!$MenuPhoto) { $MenuPhoto = Join-Path $PSScriptRoot 'Art\MenuWinter.png' }
    $env:PEREULKI_MENU_PHOTO = (Resolve-Path -LiteralPath $MenuPhoto).Path
    $env:PEREULKI_MENU_REPORT = $report
}
if ($Mode -in @('StreetNoGrass', 'VerifyStreetNoGrass')) {
    $env:PEREULKI_GRASS_VERIFY = if ($Mode -eq 'VerifyStreetNoGrass') { '1' } else { '0' }
    $leaf = if ($Mode -eq 'VerifyStreetNoGrass') { 'Verified.json' } else { 'Applied.json' }
    $report = Join-Path (Join-Path $saved 'StreetNoGrass') $leaf
}
if ($Mode -in @('House5SnowDetails', 'VerifyHouse5SnowDetails')) {
    $env:PEREULKI_HOUSE5_DETAIL_VERIFY = if ($Mode -eq 'VerifyHouse5SnowDetails') { '1' } else { '0' }
    $leaf = if ($Mode -eq 'VerifyHouse5SnowDetails') { 'Verified.json' } else { 'Applied.json' }
    $report = Join-Path (Join-Path $saved 'House5SnowDetails') $leaf
}
if ($Mode -in @('House5WinterPalette', 'VerifyHouse5WinterPalette')) {
    $env:PEREULKI_HOUSE5_PALETTE_VERIFY = if ($Mode -eq 'VerifyHouse5WinterPalette') { '1' } else { '0' }
    $leaf = if ($Mode -eq 'VerifyHouse5WinterPalette') { 'Verified.json' } else { 'Applied.json' }
    $report = Join-Path (Join-Path $saved 'House5WinterPalette') $leaf
}
if ($Mode -in @('StreetSnowScans', 'VerifyStreetSnowScans')) {
    $env:PEREULKI_SNOW_SCANS_VERIFY = if ($Mode -eq 'VerifyStreetSnowScans') { '1' } else { '0' }
    $leaf = if ($Mode -eq 'VerifyStreetSnowScans') { 'Verified.json' } else { 'Applied.json' }
    $report = Join-Path (Join-Path $saved 'StreetSnowScans') $leaf
}
if ($Mode -in @('House5SnowJoin', 'VerifyHouse5SnowJoin')) {
    $env:PEREULKI_HOUSE5_JOIN_VERIFY = if ($Mode -eq 'VerifyHouse5SnowJoin') { '1' } else { '0' }
    $leaf = if ($Mode -eq 'VerifyHouse5SnowJoin') { 'Verified.json' } else { 'Applied.json' }
    $report = Join-Path (Join-Path $saved 'House5SnowJoin') $leaf
}
if ($Mode -in @('House5CurbReveal', 'VerifyHouse5CurbReveal')) {
    $env:PEREULKI_CURB_REVEAL_VERIFY = if ($Mode -eq 'VerifyHouse5CurbReveal') { '1' } else { '0' }
    $leaf = if ($Mode -eq 'VerifyHouse5CurbReveal') { 'Verified.json' } else { 'Applied.json' }
    $report = Join-Path (Join-Path $saved 'House5CurbReveal') $leaf
}
if ($Mode -in @('StreetSnowContacts', 'VerifyStreetSnowContacts')) {
    $env:PEREULKI_SNOW_CONTACTS_VERIFY = if ($Mode -eq 'VerifyStreetSnowContacts') { '1' } else { '0' }
    $leaf = if ($Mode -eq 'VerifyStreetSnowContacts') { 'Verified.json' } else { 'Applied.json' }
    $report = Join-Path (Join-Path $saved 'StreetSnowContacts') $leaf
}
if ($Mode -in @('StreetWinterFacades', 'VerifyStreetWinterFacades')) {
    $env:PEREULKI_STREET_FACADE_VERIFY = if ($Mode -eq 'VerifyStreetWinterFacades') { '1' } else { '0' }
    $leaf = if ($Mode -eq 'VerifyStreetWinterFacades') { 'Verified.json' } else { 'Applied.json' }
    $report = Join-Path (Join-Path $saved 'StreetFacadePalette') $leaf
}
if ($Mode -eq 'SnowTrialMaterial') {
    $report = Join-Path $saved 'Snow004-Import.json'
}
if ($Mode -eq 'Navigation') {
    $report = Join-Path $saved 'StreetNavigationUE.json'
    $env:PEREULKI_NAV_REPORT = $report
}
if ($Mode -in 'Courtyard5', 'VerifyCourtyard5') {
    $env:PEREULKI_COURTYARD5_VERIFY = if ($Mode -eq 'VerifyCourtyard5') { '1' } else { '0' }
    $leaf = if ($Mode -eq 'VerifyCourtyard5') { 'Verified.json' } else { 'Applied.json' }
    $report = Join-Path (Join-Path $saved 'Courtyard5') $leaf
}
if ($Mode -in 'Courtyard5Winter', 'VerifyCourtyard5Winter') {
    $env:PEREULKI_WINTER_VERIFY = if ($Mode -eq 'VerifyCourtyard5Winter') { '1' } else { '0' }
    $leaf = if ($Mode -eq 'VerifyCourtyard5Winter') { 'Verified.json' } else { 'Applied.json' }
    $report = Join-Path (Join-Path $saved 'Courtyard5Winter') $leaf
}
if ($Mode -in 'Courtyard5CurbSnow', 'VerifyCourtyard5CurbSnow') {
    $env:PEREULKI_CURB_SNOW_VERIFY = if ($Mode -eq 'VerifyCourtyard5CurbSnow') { '1' } else { '0' }
    $leaf = if ($Mode -eq 'VerifyCourtyard5CurbSnow') { 'Verified.json' } else { 'Applied.json' }
    $report = Join-Path (Join-Path $saved 'Courtyard5CurbSnow') $leaf
}
if ($Mode -in 'StreetSnow', 'VerifyStreetSnow') {
    $env:PEREULKI_STREET_SNOW_VERIFY = if ($Mode -eq 'VerifyStreetSnow') { '1' } else { '0' }
    $leaf = if ($Mode -eq 'VerifyStreetSnow') { 'Verified.json' } else { 'Applied.json' }
    $report = Join-Path (Join-Path $saved 'StreetSnow') $leaf
}
if ($Mode -like '*Snowfall') {
    $env:PEREULKI_SNOWFALL_VERIFY = if ($Mode -like 'Verify*') { '1' } else { '0' }
    $env:PEREULKI_SNOWFALL_SCOPE = if ($Mode -like '*StreetSnowfall') { 'street' } else { 'courtyard' }
    $directory = if ($env:PEREULKI_SNOWFALL_SCOPE -eq 'street') { 'StreetSnowfall' } else { 'Courtyard5Snowfall' }
    $leaf = if ($env:PEREULKI_SNOWFALL_VERIFY -eq '1') { 'Verified.json' } else { 'Applied.json' }
    $report = Join-Path (Join-Path $saved $directory) $leaf
}
$log = Join-Path $saved "Pereulki-$Mode.log"
$before = Get-Item -LiteralPath $report -ErrorAction SilentlyContinue
$started = [DateTime]::UtcNow
$argsForEditor = @('"' + $UnrealProject + '"', '-run=pythonscript', '-script="' + $script + '"',
    "-abslog=`"$log`"", '-unattended', '-nullrhi', '-nosplash', '-nosound', '-nop4', '-NoCrashDialog')
if (!($UnrealArguments -like '-ddc=*')) { $argsForEditor += '-ddc=NoShared' }
$argsForEditor += $UnrealArguments
$process = Start-Process -FilePath $editorCmd -ArgumentList $argsForEditor -PassThru -Wait -WindowStyle Hidden
$current = Get-Item -LiteralPath $report -ErrorAction SilentlyContinue
if (!$current -or $current.LastWriteTimeUtc -lt $started.AddSeconds(-1) -or
    ($before -and $current.LastWriteTimeUtc -eq $before.LastWriteTimeUtc)) {
    throw "Unreal did not produce a new report. Exit $($process.ExitCode), log $log"
}
$result = Get-Content -LiteralPath $report -Raw -Encoding utf8 | ConvertFrom-Json
if ($Mode -eq 'Navigation') {
    Write-Output "Navigation checks $($result.passed)/$($result.probes)"
} else {
    Write-Output $result.counts
}
Write-Output "Report $report"
Write-Output "Log $log"
$succeeded = if ($Mode -eq 'Navigation') { $result.passed -eq $result.probes } else {
    $result.status -in ('imported', 'verified', 'applied')
}
if ($process.ExitCode -ne 0 -or !$succeeded) {
    throw "Unreal $Mode did not complete all checks. Exit $($process.ExitCode). Check $report"
}
