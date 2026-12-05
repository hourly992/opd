[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string] $UnityProject,
    [Parameter(Mandatory)] [string] $Snapshot,
    [string] $UnityEditor = 'C:\Program Files\Unity\Hub\Editor\6000.6.7f1\Editor\Unity.exe',
    [string] $Transfer,
    [string] $Scene = 'Assets/Scenes/Street.unity',
    [switch] $ReuseSnapshot,
    [switch] $WithoutLibrary,
    [switch] $WithSourceEvidence,
    [string] $Python = "python",
    [string] $Ffmpeg = "ffmpeg"
)

$ErrorActionPreference = 'Stop'
if (-not $Transfer) { $Transfer = Join-Path $PSScriptRoot '..\..\Transfer' }
$source = (Resolve-Path -LiteralPath $UnityProject).Path
$editor = (Resolve-Path -LiteralPath $UnityEditor).Path
$snapshotPath = [IO.Path]::GetFullPath($Snapshot)
$transferPath = [IO.Path]::GetFullPath($Transfer)

function Test-ContainsPath([string] $Container, [string] $Path) {
    $root = $Container.TrimEnd([IO.Path]::DirectorySeparatorChar, [IO.Path]::AltDirectorySeparatorChar)
    return $Path.Equals($root, [StringComparison]::OrdinalIgnoreCase) -or
        $Path.StartsWith($root + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)
}

if ((Test-ContainsPath $source $snapshotPath) -or (Test-ContainsPath $snapshotPath $source) -or
    (Test-ContainsPath $source $transferPath) -or (Test-ContainsPath $transferPath $source) -or
    (Test-ContainsPath $snapshotPath $transferPath) -or (Test-ContainsPath $transferPath $snapshotPath)) {
    throw 'The source Unity project, isolated snapshot, and transfer output must use separate directory trees.'
}
if (-not (Test-Path -LiteralPath (Join-Path $source 'ProjectSettings\ProjectVersion.txt') -PathType Leaf)) {
    throw "Unity project was not found at '$source'."
}

$marker = Join-Path $snapshotPath '.pereulki-unity-snapshot'
if ($ReuseSnapshot) {
    if (-not (Test-Path -LiteralPath $marker -PathType Leaf) -or (Get-Content -Raw -LiteralPath $marker).Trim() -ne $source) {
        throw 'Reuse requires an isolated snapshot previously created by this script from the same source.'
    }
} else {
    if ((Test-Path -LiteralPath $snapshotPath) -and (Get-ChildItem -LiteralPath $snapshotPath -Force | Select-Object -First 1)) {
        throw 'Specify a new empty snapshot path or use -ReuseSnapshot with a snapshot created by this script.'
    }
    New-Item -ItemType Directory -Path $snapshotPath -Force | Out-Null
    $folders = @('Assets', 'Packages', 'ProjectSettings')
    if (-not $WithoutLibrary -and (Test-Path -LiteralPath (Join-Path $source 'Library') -PathType Container)) {
        $folders += 'Library'
    }
    foreach ($folder in $folders) {
        & robocopy.exe (Join-Path $source $folder) (Join-Path $snapshotPath $folder) /E /R:1 /W:1 /MT:16 /NFL /NDL /NP /XJ /XF EditorInstance.json
        if ($LASTEXITCODE -ge 8) { throw "Could not copy '$folder'. Robocopy exit code was $LASTEXITCODE." }
    }
    Set-Content -LiteralPath $marker -Value $source -Encoding UTF8
}

$pluginDir = Join-Path $snapshotPath 'Assets\Editor\PereulkiMigration'
New-Item -ItemType Directory -Path $pluginDir -Force | Out-Null
Get-ChildItem -LiteralPath $PSScriptRoot -Filter '*.cs' -File | Copy-Item -Destination $pluginDir -Force
Copy-Item -LiteralPath (Join-Path $PSScriptRoot '..\materials\PereulkiMaterialExport.cs') -Destination $pluginDir -Force
New-Item -ItemType Directory -Path $transferPath -Force | Out-Null

function Invoke-UnityExport([string] $Method, [string] $LogName, [string] $CompletedPattern) {
    $log = Join-Path $transferPath $LogName
    $arguments = "-batchmode -nographics -quit -projectPath `"$snapshotPath`" -executeMethod $Method -pereulkiUnityScene `"$Scene`" -pereulkiTransfer `"$transferPath`" -logFile `"$log`""
    $process = Start-Process -FilePath $editor -ArgumentList $arguments -WindowStyle Hidden -Wait -PassThru
    if ($process.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $log) -or
        -not (Select-String -LiteralPath $log -Pattern $CompletedPattern -Quiet)) {
        throw "Unity did not complete $Method. Exit code $($process.ExitCode). Review '$log'."
    }
    Select-String -LiteralPath $log -Pattern 'PEREULKI_(EXPORT_COMPLETE|MATERIAL_EXPORT|MESH_EXPORT_ERROR|SOURCE_)'
}

$sceneName = [IO.Path]::GetFileNameWithoutExtension($Scene).ToLowerInvariant()
Invoke-UnityExport 'PereulkiGeometryExport.Export' "unity-export-$sceneName.log" 'PEREULKI_EXPORT_COMPLETE'
if ($WithSourceEvidence -and $Scene -eq 'Assets/Scenes/Street.unity') {
    Invoke-UnityExport 'PereulkiSourceRoadEvidence.Export' 'unity-export-navigation-weather.log' 'PEREULKI_SOURCE_ROAD_EVIDENCE'
    Invoke-UnityExport 'PereulkiSourceLabels.Export' 'unity-export-labels.log' 'PEREULKI_SOURCE_LABELS'
    Invoke-UnityExport 'PereulkiGeometryExport.ExportAutumnClusters' 'unity-export-autumn-clusters.log' 'PEREULKI_SOURCE_AUTUMN_CLUSTERS'
    $renderer = Join-Path $PSScriptRoot 'Render-SourceLabelTextures.ps1'
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $renderer -Transfer $transferPath
    if ($LASTEXITCODE -ne 0) { throw 'The legacy label raster export failed.' }
    & $Python (Join-Path $PSScriptRoot 'extract-window-emitters.py') $transferPath
    if ($LASTEXITCODE -ne 0) { throw 'Could not extract the original window emitters.' }
    $evidence = Join-Path $transferPath 'SourceEvidence'
    foreach ($entry in @(@{Source='HouseSparrow.ogg';Name='HouseSparrow'}, @{Source='GreatTit.ogg';Name='GreatTit'}, @{Source='TreeLeaves.mp3';Name='TreeLeaves'})) {
        $original = Join-Path $evidence $entry.Source
        $wave = Join-Path $evidence ($entry.Name + '.wav')
        if (!(Test-Path -LiteralPath $wave)) {
            if (!(Get-Command $Ffmpeg -ErrorAction SilentlyContinue)) {
                throw 'ffmpeg is required once to decode the three original positional atmosphere clips to PCM WAV.'
            }
            & $Ffmpeg -v error -i $original -ac 1 -ar 48000 -c:a pcm_s16le $wave
            if ($LASTEXITCODE -ne 0) { throw "Cannot convert $original" }
        }
    }

}


