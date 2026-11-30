using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

/// <summary>Extracts independent source baselines for cross-engine map verification.</summary>
public static class PereulkiSourceRoadEvidence
{
    public static void Export()
    {
        var args = Environment.GetCommandLineArgs();
        var index = Array.IndexOf(args, "-pereulkiTransfer");
        if (index < 0 || index + 1 >= args.Length)
            throw new ArgumentException("Specify -pereulkiTransfer followed by the transfer directory.");
        var transfer = Path.GetFullPath(args[index + 1]);
        var project = Path.GetDirectoryName(Application.dataPath);
        if (transfer.Equals(project, StringComparison.OrdinalIgnoreCase) ||
            transfer.StartsWith(project + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
            throw new ArgumentException("The transfer directory must be outside the Unity project.");
        var directory = Path.Combine(transfer, "SourceEvidence");
        Directory.CreateDirectory(directory);
        var scene = EditorSceneManager.OpenScene("Assets/Scenes/Street.unity", OpenSceneMode.Single);
        var roots = scene.GetRootGameObjects();
        T[] Components<T>() where T : Component => roots.SelectMany(root => root.GetComponentsInChildren<T>(false)).ToArray();
        Physics.SyncTransforms();

        var evidence = new Report
        {
            streetRoads = Components<StreetRoadNetwork>().Select(road => new Road
            {
                name = road.name,
                streetLength = road.streetLength,
                profileSections = road.profileSections,
                mappedCrossings = road.mappedCrossings,
                walkingChecks = Probes(road.walkingChecks),
                profileTransitions = Probes(road.transitionProbePoints),
                sourceJunctions = Probes(road.junctionProbePoints),
            }).ToArray(),
            residentialAccess = Components<ResidentialAccess>().Select(access => new Residential
            {
                address = access.name,
                entranceCount = access.entranceCount,
                connectedEntrances = access.connectedEntrances,
                routes = access.routes,
                surfaceChecks = Probes(access.surfaceChecks),
                entranceLandings = Probes(access.entranceLandingChecks),
            }).ToArray(),
            parkingSites = Components<ParkingSite>().Select(site => new Parking
            {
                name = site.name,
                address = site.address,
                location = site.transform.position,
                boundary = site.boundary,
                accessRoute = site.accessRoute,
                probes = Probes(site.accessChecks),
                connectedToServiceRoad = site.connectedToServiceRoad,
            }).ToArray(),
            buildings = Components<StreetBuilding>().Select(building => new Building
            {
                name = building.name,
                address = building.address,
                osmId = building.osmId,
                sectionStoreys = building.sectionStoreys,
                position = building.transform.position,
                rotation = building.transform.rotation,
                localBounds = building.localBounds,
                activeBodyColliderNames = building.bodyColliders.Where(collider => collider && collider.enabled && collider.gameObject.activeInHierarchy)
                    .Select(collider => collider.name).ToArray(),
            }).ToArray(),
            authoredDriveSeams = Probes(new[]
            {
                new Vector3(101.2f, .06f, -212.1f),
                new Vector3(102.5f, .03f, -214.2f),
                new Vector3(210.3524f, 0f, 50.7860f),
                new Vector3(212.0076f, 0f, 47.4809f),
                new Vector3(208.0601f, 0f, 53.7865f),
            }),
            lampNetworks = Components<StreetLampNetwork>().Select(network => new LampNetwork
            {
                name = network.name,
                visibleDistance = network.visibleDistance,
                nightIntensityMultiplier = network.nightIntensityMultiplier,
                lamps = LightIds(network.lamps),
                shadowlessLamps = LightIds(network.shadowlessLamps),
            }).ToArray(),
        };
        File.WriteAllText(Path.Combine(directory, "StreetNavigation.json"), JsonUtility.ToJson(evidence, true), new UTF8Encoding(false));
        ExportWeather(directory, Components<StreetWindblownLeaves>(), Components<StreetDistrictWeather>());
        File.Copy("Assets/StreetSource/street.json", Path.Combine(directory, "SourceOsmStreet.json"), true);
        File.Copy("Assets/StreetSource/road_profiles.json", Path.Combine(directory, "SourceRoadProfiles.json"), true);
        Debug.Log($"PEREULKI_SOURCE_ROAD_EVIDENCE buildings={evidence.buildings.Length} parkingSites={evidence.parkingSites.Length} " +
            $"junctionProbes={evidence.streetRoads.Sum(road => road.sourceJunctions.Length)} " +
            $"entranceRoutes={evidence.residentialAccess.Sum(access => access.routes.Length)}");
    }

    private static string[] LightIds(Light[] lights) => (lights ?? Array.Empty<Light>()).Where(light => light)
        .Select(light => GlobalObjectId.GetGlobalObjectIdSlow(light).ToString()).ToArray();

    private static void ExportWeather(string directory, StreetWindblownLeaves[] leaves, StreetDistrictWeather[] districts)
    {
        var report = new WeatherReport
        {
            leafGroups = leaves.Select(group => new LeafGroup
            {
                name = group.name,
                enabled = group.enabled,
                viewDistance = group.viewDistance,
                maximumVisibleFallingLeaves = group.maximumVisibleFallingLeaves,
                paths = group.paths.Select(path => new LeafPath
                {
                    objectId = path.renderer ? GlobalObjectId.GetGlobalObjectIdSlow(path.renderer.gameObject).ToString() : "",
                    rendererId = path.renderer ? GlobalObjectId.GetGlobalObjectIdSlow(path.renderer).ToString() : "",
                    from = path.from,
                    to = path.to,
                    period = path.period,
                    phase = path.phase,
                    flightTime = path.flightTime,
                    scale = path.scale,
                }).ToArray(),
            }).ToArray(),
            districts = districts.Select(district =>
            {
                var serialized = new SerializedObject(district);
                var locations = serialized.FindProperty("sites");
                var songs = serialized.FindProperty("songs");
                return new District
                {
                    name = district.name,
                    sites = Enumerable.Range(0, locations.arraySize).Select(i =>
                    {
                        var site = locations.GetArrayElementAtIndex(i);
                        return new SoundSite
                        {
                            crown = site.FindPropertyRelative("crown").vector3Value,
                            foliage = site.FindPropertyRelative("foliage").vector3Value,
                        };
                    }).ToArray(),
                    songAudio = Enumerable.Range(0, songs.arraySize).Select(i => CopyAudio(directory,
                        songs.GetArrayElementAtIndex(i).objectReferenceValue as AudioClip)).ToArray(),
                    rustleAudio = CopyAudio(directory, serialized.FindProperty("rustle").objectReferenceValue as AudioClip),
                };
            }).ToArray(),
        };
        File.WriteAllText(Path.Combine(directory, "StreetWeather.json"), JsonUtility.ToJson(report, true), new UTF8Encoding(false));
        Debug.Log($"PEREULKI_SOURCE_WEATHER_EVIDENCE leafPaths={report.leafGroups.Sum(group => group.paths.Length)} " +
            $"soundSites={report.districts.Sum(district => district.sites.Length)}");
    }

    private static string CopyAudio(string directory, AudioClip clip)
    {
        if (!clip)
            return "";
        var assetPath = AssetDatabase.GetAssetPath(clip);
        var basename = Path.GetFileName(assetPath);
        File.Copy(assetPath, Path.Combine(directory, basename), true);
        return "SourceEvidence/" + basename;
    }

    private static Probe[] Probes(Vector3[] positions) => (positions ?? Array.Empty<Vector3>()).Select(position =>
    {
        bool hit = Physics.Raycast(position + Vector3.up * 2f, Vector3.down, out var support, 4f,
            Physics.DefaultRaycastLayers, QueryTriggerInteraction.Ignore);
        return new Probe { position = position, hit = hit, hitPoint = support.point, hitNormal = support.normal,
            collider = hit ? support.collider.name : "" };
    }).ToArray();

    [Serializable] private sealed class Report
    {
        public string source = "Assets/Scenes/Street.unity";
        public string coordinateSystem = "Unity world coordinates, meters: Unreal X=Unity Z*100, Unreal Y=Unity X*100, Unreal Z=Unity Y*100.";
        public string authoredDriveSeamSource = "Assets/Editor/DistrictDriveSeams.cs. Southern points 0–1, eastern points 2–4.";
        public Road[] streetRoads;
        public Residential[] residentialAccess;
        public Parking[] parkingSites;
        public Building[] buildings;
        public Probe[] authoredDriveSeams;
        public LampNetwork[] lampNetworks;
    }

    [Serializable] private sealed class Road
    {
        public string name;
        public float streetLength;
        public int profileSections, mappedCrossings;
        public Probe[] walkingChecks, profileTransitions, sourceJunctions;
    }

    [Serializable] private sealed class Residential
    {
        public string address;
        public int entranceCount, connectedEntrances;
        public ResidentialAccess.Route[] routes;
        public Probe[] surfaceChecks, entranceLandings;
    }

    [Serializable] private sealed class Parking
    {
        public string name, address;
        public Vector3 location;
        public Vector3[] boundary, accessRoute;
        public Probe[] probes;
        public bool connectedToServiceRoad;
    }

    [Serializable] private sealed class Building
    {
        public string name, address;
        public long osmId;
        public int[] sectionStoreys;
        public Vector3 position;
        public Quaternion rotation;
        public Bounds localBounds;
        public string[] activeBodyColliderNames;
    }

    [Serializable] private sealed class LampNetwork
    {
        public string name;
        public float visibleDistance, nightIntensityMultiplier;
        public string[] lamps, shadowlessLamps;
    }

    [Serializable] private sealed class Probe
    {
        public Vector3 position, hitPoint, hitNormal;
        public bool hit;
        public string collider;
    }

    [Serializable] private sealed class WeatherReport
    {
        public string source = "Assets/Scenes/Street.unity";
        public LeafGroup[] leafGroups;
        public District[] districts;
    }

    [Serializable] private sealed class LeafGroup
    {
        public string name;
        public bool enabled;
        public float viewDistance;
        public int maximumVisibleFallingLeaves;
        public LeafPath[] paths;
    }

    [Serializable] private sealed class LeafPath
    {
        public string objectId, rendererId;
        public Vector3 from, to;
        public float period, phase, flightTime, scale;
    }

    [Serializable] private sealed class District
    {
        public string name, rustleAudio;
        public string[] songAudio;
        public SoundSite[] sites;
    }

    [Serializable] private sealed class SoundSite
    {
        public Vector3 crown, foliage;
    }
}
