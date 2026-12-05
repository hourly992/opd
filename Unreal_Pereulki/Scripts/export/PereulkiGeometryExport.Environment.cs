using System;
using System.Globalization;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEngine;

public static partial class PereulkiGeometryExport
{
    private static void ExportTerrain(Terrain terrain)
    {
        var transform = terrain.transform;
        var path = ObjectPath(transform);
        var data = terrain.terrainData;
        if (!data)
        {
            Issue("missing_terrain_data", path, "Terrain has no TerrainData asset.", terrain.gameObject.activeInHierarchy && terrain.enabled);
            return;
        }
        if (terrain.drawHeightmap)
        {
            var mesh = ExportTerrainHeightmap(data, path);
            manifest.instances.Add(new RenderInstance
            {
                id = Id(terrain, "terrain/" + UniquePath(transform)),
                objectId = ObjectId(terrain.gameObject),
                name = terrain.name,
                path = path,
                mesh = mesh,
                materials = new[] { PereulkiMaterialExport.Register(terrain.materialTemplate) },
                active = terrain.gameObject.activeInHierarchy,
                enabled = terrain.enabled,
                shadowCasting = terrain.shadowCastingMode.ToString(),
                receiveShadows = true,
                matrix = Matrix(transform.localToWorldMatrix),
                position = Vector(transform.position),
                rotation = Rotation(transform.rotation),
                scale = Vector(transform.lossyScale),
                boundsCenter = Vector(transform.TransformPoint(data.bounds.center)),
                boundsSize = Vector(data.bounds.size),
            });
            if (data.terrainLayers.Length > 0)
                Issue("terrain_layer_blending", path, "Heightmap geometry exported; terrain splat maps need a separate UE material.", terrain.gameObject.activeInHierarchy && terrain.enabled);
        }
        if (!terrain.drawTreesAndFoliage)
            return;

        var terrainDataPath = AssetDatabase.GetAssetPath(data);
        var prototypes = data.detailPrototypes;
        for (int layer = 0; layer < prototypes.Length; layer++)
        {
            var prototype = prototypes[layer];
            if (prototype == null || !prototype.prototype)
            {
                Issue("texture_terrain_detail", path, $"Terrain detail layer {layer} has no mesh prefab.", terrain.gameObject.activeInHierarchy && terrain.enabled);
                continue;
            }
            var prototypePath = AssetDatabase.GetAssetPath(prototype.prototype);
            var record = TerrainBatch(terrain, layer, prototypePath, terrainDataPath, "detail");
            record.drawDistance = terrain.detailObjectDistance;
            record.parts = ExportParts(prototype.prototype, prototypePath);
            record.alignToGround = prototype.alignToGround;
            var densities = data.GetDetailLayer(0, 0, data.detailWidth, data.detailHeight, layer);
            int patches = data.detailPatchCount;
            int perPatch = data.detailResolutionPerPatch;
            var target = Path.Combine(transferRoot, record.file);
            using (var writer = new BinaryWriter(File.Create(target), Utf8))
                for (int z = 0; z < patches; z++)
                for (int x = 0; x < patches; x++)
                {
                    if (!HasTerrainDetail(densities, x, z, perPatch))
                        continue;
                    var instances = data.ComputeDetailInstanceTransforms(x, z, layer, terrain.detailObjectDensity, out _);
                    record.count += instances.Length;
                    foreach (var detail in instances)
                    {
                        writer.Write(detail.posX);
                        writer.Write(detail.posY);
                        writer.Write(detail.posZ);
                        writer.Write(detail.rotationY);
                        writer.Write(detail.scaleXZ);
                        writer.Write(detail.scaleY);
                    }
                }
            FinishFoliageBatch(record, target);
        }

        var instancesByPrototype = data.treeInstances.GroupBy(item => item.prototypeIndex);
        foreach (var group in instancesByPrototype)
        {
            int prototypeIndex = group.Key;
            if (prototypeIndex < 0 || prototypeIndex >= data.treePrototypes.Length || !data.treePrototypes[prototypeIndex].prefab)
            {
                Issue("terrain_tree_missing_prefab", path, $"Tree prototype {prototypeIndex} has no prefab.", terrain.gameObject.activeInHierarchy && terrain.enabled);
                continue;
            }
            var prefab = data.treePrototypes[prototypeIndex].prefab;
            var prototypePath = AssetDatabase.GetAssetPath(prefab);
            var record = TerrainBatch(terrain, prototypeIndex, prototypePath, terrainDataPath, "tree");
            record.drawDistance = terrain.treeDistance;
            record.parts = ExportParts(prefab, prototypePath);
            var target = Path.Combine(transferRoot, record.file);
            using (var writer = new BinaryWriter(File.Create(target), Utf8))
                foreach (var tree in group)
                {
                    Write(writer, Vector3.Scale(tree.position, data.size));
                    writer.Write(tree.rotation);
                    writer.Write(tree.widthScale);
                    writer.Write(tree.heightScale);
                    record.count++;
                }
            FinishFoliageBatch(record, target);
        }
    }

    private static bool HasTerrainDetail(int[,] density, int patchX, int patchZ, int perPatch)
    {
        int fromX = patchX * perPatch;
        int fromZ = patchZ * perPatch;
        for (int z = fromZ; z < Math.Min(fromZ + perPatch, density.GetLength(0)); z++)
        for (int x = fromX; x < Math.Min(fromX + perPatch, density.GetLength(1)); x++)
            if (density[z, x] > 0)
                return true;
        return false;
    }

    private static FoliageBatch TerrainBatch(Terrain terrain, int prototypeIndex, string prototypePath, string terrainDataPath, string kind)
    {
        var id = Hash(Id(terrain, UniquePath(terrain.transform)) + "/" + kind + "/" + prototypeIndex.ToString(CultureInfo.InvariantCulture));
        return new FoliageBatch
        {
            id = id,
            objectId = ObjectId(terrain.gameObject),
            name = terrain.name,
            path = ObjectPath(terrain.transform),
            kind = kind,
            terrainDataPath = terrainDataPath,
            prototypePath = prototypePath,
            prototypeIndex = prototypeIndex,
            file = "Foliage/" + id + ".detailbin",
            matrix = Matrix(terrain.transform.localToWorldMatrix),
            active = terrain.gameObject.activeInHierarchy,
            enabled = terrain.enabled,
        };
    }

    private static void FinishFoliageBatch(FoliageBatch record, string target)
    {
        if (record.count == 0)
        {
            File.Delete(target);
            return;
        }
        if (record.parts.Length == 0)
            Issue("missing_foliage_geometry", record.path, record.prototypePath, record.active && record.enabled);
        manifest.foliage.Add(record);
    }

    private static void ExportRuntimeEvidence(Transform[] transforms)
    {
        var start = transforms.Select(item => item.GetComponent<StreetDayNight>()).FirstOrDefault(item => item);
        if (start)
        {
            var cycle = new SerializedObject(start);
            manifest.dayNight = new DayNightEvidence
            {
                objectId = ObjectId(start.gameObject),
                dayLengthMinutes = cycle.FindProperty("dayLengthMinutes").floatValue,
                startHour = cycle.FindProperty("startHour").floatValue,
                sunriseHour = cycle.FindProperty("sunriseHour").floatValue,
                sunsetHour = cycle.FindProperty("sunsetHour").floatValue,
                latitude = cycle.FindProperty("latitude").floatValue,
                northAzimuth = cycle.FindProperty("northAzimuth").floatValue,
                moonLux = cycle.FindProperty("moonLux").floatValue,
                nightAmbient = cycle.FindProperty("nightAmbient").floatValue,
                nightExposure = cycle.FindProperty("nightExposure").floatValue,
                starRadiance = cycle.FindProperty("starRadiance").floatValue,
                milkyWay = cycle.FindProperty("milkyWay").boolValue,
                sunLight = LightPropertyId(cycle.FindProperty("sun")),
                moonLight = LightPropertyId(cycle.FindProperty("moon")),
                daylightLights = ArrayValues(cycle.FindProperty("daylightFill"), LightPropertyId),
                entranceLights = ArrayValues(cycle.FindProperty("entranceLights"), LightPropertyId),
            };
        }

        var shift = transforms.Select(item => item.GetComponent<CleanupShift>()).FirstOrDefault(item => item);
        if (!shift)
            return;
        var serialized = new SerializedObject(shift);
        var settings = serialized.FindProperty("settings").objectReferenceValue as FirstShiftSettings;
        var walker = serialized.FindProperty("walker").objectReferenceValue as FirstPersonWalk;
        var arrival = serialized.FindProperty("arrival").objectReferenceValue as Transform;
        var view = serialized.FindProperty("view").objectReferenceValue as Camera;
        var playerSettings = walker ? new SerializedObject(walker) : null;
        manifest.cleanup = new CleanupEvidence
        {
            objectId = ObjectId(shift.gameObject),
            arrivalObject = arrival ? ObjectId(arrival.gameObject) : "",
            playerObject = walker ? ObjectId(walker.gameObject) : "",
            viewObject = view ? ObjectId(view.gameObject) : "",
            itemObjects = ArrayValues(serialized.FindProperty("items"), property => property.objectReferenceValue is Component item
                ? ObjectId(item.gameObject) : ""),
            reward = settings ? settings.Reward : 0,
            bagCapacity = settings ? settings.BagCapacity : 0,
            walkSpeed = playerSettings?.FindProperty("walkSpeed")?.floatValue ?? 0f,
            runSpeed = playerSettings?.FindProperty("runSpeed")?.floatValue ?? 0f,
            gravity = playerSettings?.FindProperty("gravity")?.floatValue ?? 0f,
            mouseSensitivity = playerSettings?.FindProperty("mouseSensitivity")?.floatValue ?? 0f,
            pickupAudio = CopyOriginal(serialized.FindProperty("pickup").objectReferenceValue),
            rustleAudio = CopyOriginal(serialized.FindProperty("rustle").objectReferenceValue),
        };
    }

    private static string[] ArrayValues(SerializedProperty array, Func<SerializedProperty, string> selector) =>
        array == null ? Array.Empty<string>() : Enumerable.Range(0, array.arraySize).Select(index => selector(array.GetArrayElementAtIndex(index))).ToArray();

    private static string LightPropertyId(SerializedProperty property) => property != null && property.objectReferenceValue is Light light
        ? Id(light, "light/" + UniquePath(light.transform)) : "";

    private static string CopyOriginal(UnityEngine.Object asset)
    {
        if (!asset)
            return "";
        string path = AssetDatabase.GetAssetPath(asset);
        if (String.IsNullOrEmpty(path) || !File.Exists(path))
            return "";
        string relative = "SourceEvidence/" + Path.GetFileName(path);
        File.Copy(path, Path.Combine(transferRoot, relative), true);
        return relative;
    }

    [Serializable] private sealed class FoliageBatch
    {
        public string id, objectId, name, path, kind, terrainDataPath, prototypePath, file;
        public int prototypeIndex, count;
        public bool active, enabled;
        public float drawDistance, alignToGround;
        public float[] matrix;
        public PrototypePart[] parts;
    }

    [Serializable] private sealed class DayNightEvidence
    {
        public string objectId, sunLight, moonLight;
        public string[] daylightLights, entranceLights;
        public bool milkyWay;
        public float dayLengthMinutes, startHour, sunriseHour, sunsetHour, latitude, northAzimuth, moonLux, nightAmbient, nightExposure, starRadiance;
    }

    [Serializable] private sealed class CleanupEvidence
    {
        public string objectId, arrivalObject, playerObject, viewObject, pickupAudio, rustleAudio;
        public string[] itemObjects;
        public int reward, bagCapacity;
        public float walkSpeed, runSpeed, gravity, mouseSensitivity;
    }
}
