[CmdletBinding()]
param(
    [string]$UnrealRoot = 'C:\Program Files\Epic Games\UE_5.8',
    [string]$AutoSdkRoot = $env:UE_SDKS_ROOT,
    [ValidateSet('Development', 'Shipping')]
    [string]$Configuration = 'Development',
    [switch]$ReuseBinaries,
    [switch]$Candidate
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$automation = Join-Path $UnrealRoot 'Engine\Build\BatchFiles\RunUAT.bat'
if (-not (Test-Path -LiteralPath $automation -PathType Leaf)) {
    throw "Unreal Automation Tool was not found at $automation"
}
if (-not (Test-Path -LiteralPath (Join-Path $projectRoot 'Content\Pereulki\Maps\Street.umap') -PathType Leaf)) {
    throw 'Import and save the Street level before packaging the game.'
}

$oldAutoSdk = $env:UE_SDKS_ROOT
$drive = $null
try {
    $buildRoot = $projectRoot
    if ($projectRoot -match '[^\u0020-\u007e]' -or $projectRoot.Length -gt 70) {
        $letter = 'P', 'Q', 'R', 'S', 'T', 'U', 'V', 'W', 'X', 'Y', 'Z' |
            Where-Object { -not (Get-PSDrive -Name $_ -ErrorAction SilentlyContinue) } |
            Select-Object -First 1
        if (-not $letter) { throw 'No free drive letter is available for the Unreal build.' }
        $alias = $letter + ':'
        # UBT expects every project path to have a parent above it.
        & subst.exe $alias (Split-Path -Parent $projectRoot)
        if ($LASTEXITCODE -ne 0) { throw "Could not map $alias" }
        $drive = $alias
        $buildRoot = Join-Path ($drive + '\') (Split-Path -Leaf $projectRoot)
    }
    if ($AutoSdkRoot) {
        $env:UE_SDKS_ROOT = (Resolve-Path -LiteralPath $AutoSdkRoot).Path
    }

    $project = Join-Path $buildRoot 'Pereulki.uproject'
    $stageFolder = if ($Candidate) { 'Build\Candidate' } else { 'Build' }
    $stage = Join-Path $buildRoot $stageFolder
    $buildFlag = if ($ReuseBinaries) { '-skipbuild' } else { '-build' }
    $arguments = @(
        'BuildCookRun', "-project=$project", '-unattended', '-nop4', '-utf8output',
        '-targetplatform=Win64', "-clientconfig=$Configuration", $buildFlag, '-cook',
        '-map=/Game/Pereulki/Maps/Street', '-stage', '-pak', '-iostore', '-compressed',
        '-package', '-prereqs', '-nodebuginfo', "-stagingdirectory=$stage",
        '-ubtargs=-NoUBA -MaxParallelActions=2',
        '-AdditionalCookerOptions=-SkipZenStore -ddc=InstalledNoZenLocalFallback -ini:Engine:[ConsoleVariables]:Editor.AsyncAssetCompilationMaxMemoryUsage=2'
    )
    & $automation @arguments
    if ($LASTEXITCODE -ne 0) { throw "Unreal packaging exited with code $LASTEXITCODE" }

    $player = Join-Path (Join-Path $projectRoot $stageFolder) 'Windows\Pereulki.exe'
    if (-not (Test-Path -LiteralPath $player -PathType Leaf)) {
        throw "Packaging did not produce $player"
    }
    $licenses = Join-Path (Split-Path -Parent $player) 'Licenses'
    New-Item -ItemType Directory -Path $licenses -Force | Out-Null
    foreach ($notice in 'Caveat-OFL.txt', 'PTSans-OFL.txt', 'PTSerif-OFL.txt', 'EmploymentPaper-Credits.txt') {
        Copy-Item -LiteralPath (Join-Path $projectRoot "Content\Pereulki\Data\Menu\$notice") -Destination $licenses -Force
    }
    Write-Output "Packaged Windows game: $player"
}
finally {
    $env:UE_SDKS_ROOT = $oldAutoSdk
    if ($drive) { & subst.exe $drive /D }
}
