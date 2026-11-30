[CmdletBinding()]
param(
    [string]$EngineRoot = 'C:\Program Files\Epic Games\UE_5.8',
    [string]$AutoSdkRoot = $env:UE_SDKS_ROOT,
    [ValidateRange(1, 16)]
    [int]$MaxParallelActions = 2
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$projectRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$engineBuilder = Join-Path $EngineRoot 'Engine\Build\BatchFiles\Build.bat'
if (-not (Test-Path -LiteralPath $engineBuilder -PathType Leaf)) {
    throw "Unreal Build.bat was not found at $engineBuilder"
}
if ($AutoSdkRoot) {
    $AutoSdkRoot = (Resolve-Path -LiteralPath $AutoSdkRoot).Path
}

$originalAutoSdk = $env:UE_SDKS_ROOT
$drive = $null
try {
    $buildRoot = $projectRoot
    if ($projectRoot -match '[^\u0020-\u007e]' -or $projectRoot.Length -gt 70) {
        $freeDrive = 'P', 'Q', 'R', 'S', 'T', 'U', 'V', 'W', 'X', 'Y', 'Z' |
            Where-Object { -not (Get-PSDrive -Name $_ -ErrorAction SilentlyContinue) } |
            Select-Object -First 1
        if (-not $freeDrive) {
            throw 'No free drive letter is available for a temporary ASCII build path.'
        }
        $candidate = "${freeDrive}:"
        & subst.exe $candidate $projectRoot
        if ($LASTEXITCODE -ne 0) {
            throw "Could not map temporary build drive $candidate"
        }
        $drive = $candidate
        $buildRoot = "$drive\"
    }

    $stagingPath = Join-Path $buildRoot 'Intermediate\NativeBuild'
    New-Item -ItemType Directory -Path $stagingPath -Force | Out-Null
    Copy-Item -LiteralPath (Join-Path $buildRoot 'Pereulki.uproject') -Destination $stagingPath -Force
    foreach ($folder in 'Source', 'Config') {
        $source = Join-Path $buildRoot $folder
        $stagedFolder = Join-Path $stagingPath $folder
        New-Item -ItemType Directory -Path $stagedFolder -Force | Out-Null
        $sourceNames = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
        foreach ($item in Get-ChildItem -LiteralPath $source -Recurse -File) {
            $relative = $item.FullName.Substring($source.Length + 1)
            $null = $sourceNames.Add($relative)
            $target = Join-Path $stagedFolder $relative
            $targetFolder = Split-Path $target
            if (-not (Test-Path -LiteralPath $targetFolder -PathType Container)) {
                New-Item -ItemType Directory -Path $targetFolder -Force | Out-Null
            }
            $prior = Get-Item -LiteralPath $target -ErrorAction SilentlyContinue
            if (-not $prior -or $prior.Length -ne $item.Length -or $prior.LastWriteTimeUtc -ne $item.LastWriteTimeUtc) {
                Copy-Item -LiteralPath $item.FullName -Destination $target -Force
            }
        }
        foreach ($previous in Get-ChildItem -LiteralPath $stagedFolder -Recurse -File) {
            $relative = $previous.FullName.Substring($stagedFolder.Length + 1)
            if (-not $sourceNames.Contains($relative)) {
                Remove-Item -LiteralPath $previous.FullName -Force
            }
        }
    }

    if ($AutoSdkRoot) {
        $env:UE_SDKS_ROOT = $AutoSdkRoot
    }
    $project = Join-Path $stagingPath 'Pereulki.uproject'
    $log = Join-Path $stagingPath 'PereulkiEditor.log'
    & $engineBuilder PereulkiEditor Win64 Development "-Project=$project" -NoHotReloadFromIDE -WaitMutex `
        -NoUBA "-MaxParallelActions=$MaxParallelActions" "-Log=$log"
    if ($LASTEXITCODE -ne 0) {
        throw "Unreal Build Tool exited with code $LASTEXITCODE. Log: $log"
    }

    $products = Join-Path $stagingPath 'Binaries\Win64'
    $destination = Join-Path $projectRoot 'Binaries\Win64'
    New-Item -ItemType Directory -Path $destination -Force | Out-Null
    foreach ($product in 'UnrealEditor-Pereulki.dll', 'UnrealEditor-Pereulki.pdb', 'UnrealEditor.modules', 'PereulkiEditor.target') {
        Copy-Item -LiteralPath (Join-Path $products $product) -Destination $destination -Force
    }
    Write-Host "PereulkiEditor built successfully. Binaries: $destination"
}
finally {
    $env:UE_SDKS_ROOT = $originalAutoSdk
    if ($drive) {
        & subst.exe $drive /D
    }
}
