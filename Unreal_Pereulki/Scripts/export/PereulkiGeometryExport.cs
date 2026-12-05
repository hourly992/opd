using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using Unity.Collections;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.Rendering;
using UnityEngine.Rendering.HighDefinition;
using UnityEngine.SceneManagement;
using Object = UnityEngine.Object;

/// <summary>Exports saved scene data after Unity resolves model imports and prefab overrides.</summary>
public static partial class PereulkiGeometryExport
{
    private static readonly UTF8Encoding Utf8 = new(false);
    private static string transferRoot;
    private static Manifest manifest;
    private static Dictionary<Mesh, string> meshIds;
    private static Dictionary<Renderer, LodMembership> rendererLods;
    private static Dictionary<GameObject, string> objectIds;

    [MenuItem("Tools/Pereulki Migration/Export Scene")]
    public static void Export()
    {
        try
        {
            var args = Environment.GetCommandLineArgs();
            transferRoot = Argument(args, "-pereulkiTransfer");
            if (String.IsNullOrWhiteSpace(transferRoot))
                throw new ArgumentException("Specify -pereulkiTransfer followed by the destination directory.");
            transferRoot = Path.GetFullPath(transferRoot);
            if (InsideProject(transferRoot))
                throw new ArgumentException("The transfer directory must be outside the Unity project.");
            var scenePath = Argument(args, "-pereulkiUnityScene") ?? "Assets/Scenes/Street.unity";
            if (!scenePath.StartsWith("Assets/", StringComparison.Ordinal) || !scenePath.EndsWith(".unity", StringComparison.Ordinal))
                throw new ArgumentException("The scene must be a Unity asset path inside Assets/.");
            var manifestName = Path.GetFileNameWithoutExtension(scenePath).ToLowerInvariant() + ".json";

            Directory.CreateDirectory(Path.Combine(transferRoot, "Data"));
            Directory.CreateDirectory(Path.Combine(transferRoot, "Meshes"));
            Directory.CreateDirectory(Path.Combine(transferRoot, "Foliage"));
            Directory.CreateDirectory(Path.Combine(transferRoot, "SourceEvidence"));
            manifest = new Manifest
            {
                scene = scenePath,
                sourceSceneSha256 = Sha256File(scenePath),
                unityVersion = Application.unityVersion,
                unityBuildScenes = EditorBuildSettings.scenes.Select(item => item.path).ToArray(),
                unityPlayerBuildScenes = EditorBuildSettings.scenes.Where(item => item.enabled).Select(item => item.path).ToArray(),
            };
            meshIds = new Dictionary<Mesh, string>();
            objectIds = new Dictionary<GameObject, string>();
            rendererLods = new Dictionary<Renderer, LodMembership>();
            PereulkiMaterialExport.Reset();

            var scene = EditorSceneManager.OpenScene(scenePath, OpenSceneMode.Single);
            var objects = scene.GetRootGameObjects().SelectMany(root => root.GetComponentsInChildren<Transform>(true)).ToArray();
            foreach (var transform in objects)
                ObjectId(transform.gameObject);
            foreach (var transform in objects)
                foreach (var lod in transform.GetComponents<LODGroup>())
                    ExportLod(lod);
            foreach (var transform in objects)
                ExportObject(transform);

            if (scenePath == "Assets/Scenes/Street.unity")
            {
                ExportPrefab("CarriedBag", "Assets/Art/FirstShift/Bag/CarriedBag.prefab");
                ExportPrefab("Bottle", "Assets/Art/FirstShift/Litter/Bottle.prefab");
                ExportPrefab("Can", "Assets/Art/FirstShift/Litter/Can.prefab");
                ExportPrefab("Cup", "Assets/Art/FirstShift/Litter/Cup.prefab");
                ExportPrefab("Paper", "Assets/Art/FirstShift/Litter/Paper.prefab");
                ExportRuntimeEvidence(objects);
            }

            PereulkiMaterialExport.Write(transferRoot);
            File.WriteAllText(Path.Combine(transferRoot, "Data", manifestName), JsonUtility.ToJson(manifest, true), Utf8);
            Debug.Log($"PEREULKI_EXPORT_COMPLETE scene={scenePath} objects={manifest.objects.Count} " +
                $"meshes={manifest.meshes.Count} instances={manifest.instances.Count} colliders={manifest.colliders.Count} " +
                $"lights={manifest.lights.Count} foliageBatches={manifest.foliage.Count} " +
                $"foliageInstances={manifest.foliage.Sum(batch => (long)batch.count)} issues={manifest.issues.Count}");
        }
        catch (Exception exception)
        {
            Debug.LogException(exception);
            if (Application.isBatchMode)
                EditorApplication.Exit(1);
            else
                throw;
        }
    }

    private static void ExportObject(Transform transform)
    {
        var gameObject = transform.gameObject;
        var path = ObjectPath(transform);
        var components = gameObject.GetComponents<Component>();
        var record = new SceneObject
        {
            id = ObjectId(gameObject),
            parent = transform.parent ? ObjectId(transform.parent.gameObject) : null,
            name = gameObject.name,
            path = path,
            active = gameObject.activeInHierarchy,
            activeSelf = gameObject.activeSelf,
            staticEditorFlags = (int)GameObjectUtility.GetStaticEditorFlags(gameObject),
            layer = gameObject.layer,
            tag = gameObject.tag,
            sourcePrefab = PrefabUtility.GetPrefabAssetPathOfNearestInstanceRoot(gameObject),
            componentTypes = components.Select(component => component ? component.GetType().Name : "MissingScript").ToArray(),
            matrix = Matrix(transform.localToWorldMatrix),
            localMatrix = Matrix(Matrix4x4.TRS(transform.localPosition, transform.localRotation, transform.localScale)),
        };
        manifest.objects.Add(record);
        if (components.Any(component => !component))
            Issue("missing_script", path, "Unity component reference has no script.", record.active);

        foreach (var component in components)
        {
            if (component is MeshRenderer renderer)
                ExportRenderer(renderer, renderer.TryGetComponent<MeshFilter>(out var filter) ? filter.sharedMesh : null);
            else if (component is SkinnedMeshRenderer skinned)
                ExportRenderer(skinned, skinned.sharedMesh);
            else if (component is Collider collider)
                ExportCollider(collider);
            else if (component is Light light)
                ExportLight(light);
            else if (component is Terrain terrain)
                ExportTerrain(terrain);
            else if (component is DecalProjector decal)
                ExportDecal(decal);
            else if (component is Camera camera)
                ExportCamera(camera);
            else if (component is ParticleSystem particles)
                ExportParticles(particles);
            else if (component is Renderer unsupported && !(unsupported is ParticleSystemRenderer))
                Issue("unsupported_renderer", path, unsupported.GetType().Name, record.active && unsupported.enabled);
        }
    }

    private static void ExportRenderer(Renderer renderer, Mesh mesh)
    {
        var transform = renderer.transform;
        var path = ObjectPath(transform);
        var active = renderer.gameObject.activeInHierarchy;
        if (!mesh)
        {
            Issue("missing_renderer_mesh", path, renderer.GetType().Name, active && renderer.enabled);
            return;
        }
        var lod = rendererLods.TryGetValue(renderer, out var membership) ? membership : null;
        var matrix = transform.localToWorldMatrix;
        var instance = new RenderInstance
        {
            id = Id(renderer, "renderer/" + UniquePath(transform)),
            objectId = ObjectId(renderer.gameObject),
            path = path,
            name = renderer.name,
            mesh = ExportMesh(mesh, path),
            materials = MaterialIds(renderer),
            active = active,
            enabled = renderer.enabled,
            forceRenderingOff = renderer.forceRenderingOff,
            shadowCasting = renderer.shadowCastingMode.ToString(),
            receiveShadows = renderer.receiveShadows,
            lodGroup = lod?.id,
            lodLevel = lod?.level ?? -1,
            matrix = Matrix(matrix),
            position = Vector(transform.position),
            rotation = Rotation(transform.rotation),
            scale = Vector(transform.lossyScale),
            boundsCenter = Vector(renderer.bounds.center),
            boundsSize = Vector(renderer.bounds.size),
        };
        if (renderer is SkinnedMeshRenderer)
            Issue("skinned_rest_mesh", path, "Mesh exported in bind pose; animation and skin weights are not baked into this transfer.", active && renderer.enabled);
        if (!String.IsNullOrEmpty(instance.mesh))
            manifest.instances.Add(instance);
    }

    private static void ExportLod(LODGroup group)
    {
        var id = Id(group, "lod/" + UniquePath(group.transform));
        var lods = group.GetLODs();
        var levels = new LodLevel[lods.Length];
        for (int level = 0; level < lods.Length; level++)
        {
            var current = lods[level];
            var renderers = current.renderers.Where(renderer => renderer).ToArray();
            foreach (var renderer in renderers)
                if (!rendererLods.ContainsKey(renderer) && group.enabled)
                    rendererLods.Add(renderer, new LodMembership { id = id, level = level });
            levels[level] = new LodLevel
            {
                transitionHeight = current.screenRelativeTransitionHeight,
                fadeWidth = current.fadeTransitionWidth,
                renderers = renderers.Select(renderer => Id(renderer, "renderer/" + UniquePath(renderer.transform))).ToArray(),
            };
        }
        manifest.lodGroups.Add(new LodGroup
        {
            id = id,
            objectId = ObjectId(group.gameObject),
            path = ObjectPath(group.transform),
            enabled = group.enabled,
            active = group.gameObject.activeInHierarchy,
            localReferencePoint = Vector(group.localReferencePoint),
            size = group.size,
            fadeMode = group.fadeMode.ToString(),
            animateCrossFading = group.animateCrossFading,
            levels = levels,
        });
    }

    private static void ExportCollider(Collider collider)
    {
        var transform = collider.transform;
        var path = ObjectPath(transform);
        var record = new CollisionInstance
        {
            id = Id(collider, "collider/" + UniquePath(transform)),
            objectId = ObjectId(collider.gameObject),
            path = path,
            name = collider.name,
            active = collider.gameObject.activeInHierarchy,
            enabled = collider.enabled,
            trigger = collider.isTrigger,
            type = collider.GetType().Name,
            layer = collider.gameObject.layer,
            matrix = Matrix(transform.localToWorldMatrix),
            boundsCenter = Vector(collider.bounds.center),
            boundsSize = Vector(collider.bounds.size),
        };
        switch (collider)
        {
            case MeshCollider mesh:
                record.mesh = mesh.sharedMesh ? ExportMesh(mesh.sharedMesh, path) : null;
                record.convex = mesh.convex;
                break;
            case BoxCollider box:
                record.center = Vector(box.center);
                record.size = Vector(box.size);
                break;
            case CapsuleCollider capsule:
                record.center = Vector(capsule.center);
                record.radius = capsule.radius;
                record.height = capsule.height;
                record.direction = capsule.direction;
                break;
            case SphereCollider sphere:
                record.center = Vector(sphere.center);
                record.radius = sphere.radius;
                break;
            case CharacterController character:
                record.center = Vector(character.center);
                record.radius = character.radius;
                record.height = character.height;
                record.direction = 1;
                record.stepOffset = character.stepOffset;
                record.slopeLimit = character.slopeLimit;
                record.skinWidth = character.skinWidth;
                record.minMoveDistance = character.minMoveDistance;
                break;
            case TerrainCollider terrain:
                record.mesh = terrain.terrainData ? ExportTerrainHeightmap(terrain.terrainData, path) : null;
                break;
            default:
                Issue("unsupported_collider", path, record.type, record.active && record.enabled);
                break;
        }
        manifest.colliders.Add(record);
    }

    private static void ExportLight(Light light)
    {
        var transform = light.transform;
        var hdrp = light.GetComponent<HDAdditionalLightData>();
        manifest.lights.Add(new SceneLight
        {
            id = Id(light, "light/" + UniquePath(transform)),
            objectId = ObjectId(light.gameObject),
            name = light.name,
            path = ObjectPath(transform),
            active = light.gameObject.activeInHierarchy,
            enabled = light.enabled,
            type = light.type.ToString(),
            bakeType = light.lightmapBakeType.ToString(),
            color = ColorValues(light.color),
            colorTemperature = light.colorTemperature,
            useColorTemperature = light.useColorTemperature,
            intensity = light.intensity,
            unit = light.lightUnit.ToString(),
            lightDimmer = hdrp ? hdrp.lightDimmer : 1f,
            volumetricDimmer = hdrp ? hdrp.volumetricDimmer : 1f,
            affectsVolumetrics = !hdrp || hdrp.affectsVolumetric,
            range = light.range,
            spotAngle = light.spotAngle,
            innerSpotAngle = light.innerSpotAngle,
            shadowType = light.shadows.ToString(),
            areaSize = Vector(light.areaSize),
            matrix = Matrix(transform.localToWorldMatrix),
        });
    }

    private static void ExportDecal(DecalProjector decal)
    {
        var transform = decal.transform;
        manifest.decals.Add(new SceneDecal
        {
            id = Id(decal, "decal/" + UniquePath(transform)),
            objectId = ObjectId(decal.gameObject),
            name = decal.name,
            path = ObjectPath(transform),
            active = decal.gameObject.activeInHierarchy,
            enabled = decal.enabled,
            material = PereulkiMaterialExport.Register(decal.material),
            matrix = Matrix(transform.localToWorldMatrix),
            size = Vector(decal.size),
            pivot = Vector(decal.pivot),
            uvScale = Vector(decal.uvScale),
            uvBias = Vector(decal.uvBias),
            drawDistance = decal.drawDistance,
            fadeScale = decal.fadeScale,
            fadeFactor = decal.fadeFactor,
            startAngleFade = decal.startAngleFade,
            endAngleFade = decal.endAngleFade,
            scaleMode = decal.scaleMode.ToString(),
        });
    }

    private static void ExportCamera(Camera camera)
    {
        var transform = camera.transform;
        manifest.cameras.Add(new SceneCamera
        {
            id = Id(camera, "camera/" + UniquePath(transform)),
            objectId = ObjectId(camera.gameObject),
            name = camera.name,
            path = ObjectPath(transform),
            active = camera.gameObject.activeInHierarchy,
            enabled = camera.enabled,
            fieldOfView = camera.fieldOfView,
            near = camera.nearClipPlane,
            far = camera.farClipPlane,
            matrix = Matrix(transform.localToWorldMatrix),
            localPosition = Vector(transform.localPosition),
            localRotation = Rotation(transform.localRotation),
        });
    }

    private static void ExportParticles(ParticleSystem particles)
    {
        var path = ObjectPath(particles.transform);
        var renderer = particles.GetComponent<ParticleSystemRenderer>();
        var main = particles.main;
        var emission = particles.emission;
        var shape = particles.shape;
        manifest.particles.Add(new SceneParticles
        {
            id = Id(particles, "particles/" + UniquePath(particles.transform)),
            objectId = ObjectId(particles.gameObject),
            path = path,
            name = particles.name,
            active = particles.gameObject.activeInHierarchy,
            rendererEnabled = renderer && renderer.enabled,
            mesh = renderer && renderer.mesh ? ExportMesh(renderer.mesh, path) : null,
            materials = renderer ? MaterialIds(renderer) : Array.Empty<string>(),
            matrix = Matrix(particles.transform.localToWorldMatrix),
            loop = main.loop,
            duration = main.duration,
            maxParticles = main.maxParticles,
            emissionEnabled = emission.enabled,
            emissionRateMin = emission.rateOverTime.constantMin,
            emissionRateMax = emission.rateOverTime.constantMax,
            lifetimeMin = main.startLifetime.constantMin,
            lifetimeMax = main.startLifetime.constantMax,
            sizeMin = main.startSize.constantMin,
            sizeMax = main.startSize.constantMax,
            shape = shape.shapeType.ToString(),
            shapeScale = Vector(shape.scale),
        });
    }

    private static void ExportPrefab(string label, string path)
    {
        var root = AssetDatabase.LoadAssetAtPath<GameObject>(path);
        if (!root)
        {
            Issue("missing_prefab", path, label, true);
            return;
        }
        manifest.prefabs.Add(new ScenePrefab { name = label, path = path, parts = ExportParts(root, path) });
    }

    private static PrototypePart[] ExportParts(GameObject root, string source)
    {
        var parts = new List<PrototypePart>();
        var lodSkip = new HashSet<Renderer>();
        foreach (var group in root.GetComponentsInChildren<LODGroup>(true).Where(group => group.enabled))
        {
            var lods = group.GetLODs();
            if (lods.Length == 0)
                continue;
            var primary = new HashSet<Renderer>(lods[0].renderers);
            foreach (var lod in lods.Skip(1))
                foreach (var renderer in lod.renderers)
                    if (renderer && !primary.Contains(renderer))
                        lodSkip.Add(renderer);
        }
        var prefabToLocal = root.transform.worldToLocalMatrix;
        foreach (var renderer in root.GetComponentsInChildren<Renderer>(true))
        {
            if (!renderer.gameObject.activeSelf || !renderer.enabled || renderer.forceRenderingOff || lodSkip.Contains(renderer))
                continue;
            var mesh = renderer is SkinnedMeshRenderer skinned ? skinned.sharedMesh
                : renderer.TryGetComponent<MeshFilter>(out var filter) ? filter.sharedMesh : null;
            if (!mesh)
                continue;
            parts.Add(new PrototypePart
            {
                name = renderer.name,
                mesh = ExportMesh(mesh, source),
                materials = MaterialIds(renderer),
                matrix = Matrix(prefabToLocal * renderer.transform.localToWorldMatrix),
                shadowCasting = renderer.shadowCastingMode.ToString(),
            });
        }
        return parts.ToArray();
    }

    private static string[] MaterialIds(Renderer renderer) => renderer.sharedMaterials.Select(PereulkiMaterialExport.Register).ToArray();

    private static string Argument(string[] args, string name)
    {
        int index = Array.IndexOf(args, name);
        return index >= 0 && index + 1 < args.Length ? args[index + 1] : null;
    }

    private static bool InsideProject(string path)
    {
        var project = Path.GetDirectoryName(Application.dataPath).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
        return String.Equals(project, path.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar), StringComparison.OrdinalIgnoreCase)
            || path.StartsWith(project + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase);
    }

    private static string ObjectPath(Transform transform) => transform.parent ? ObjectPath(transform.parent) + "/" + transform.name : transform.name;

    private static string UniquePath(Transform transform) => transform.parent
        ? UniquePath(transform.parent) + "/" + transform.GetSiblingIndex().ToString(CultureInfo.InvariantCulture) + ":" + transform.name
        : transform.GetSiblingIndex().ToString(CultureInfo.InvariantCulture) + ":" + transform.name;

    private static string ObjectId(GameObject gameObject)
    {
        if (!objectIds.TryGetValue(gameObject, out var id))
        {
            id = Id(gameObject, "object/" + UniquePath(gameObject.transform));
            objectIds.Add(gameObject, id);
        }
        return id;
    }

    private static string Id(Object value, string fallback)
    {
        var id = GlobalObjectId.GetGlobalObjectIdSlow(value);
        if (id.identifierType != 0 && id.targetObjectId != 0)
            return id.ToString();
        return "local_" + Hash(manifest.scene + "/" + fallback);
    }

    internal static string Hash(string text) => Digest(Utf8.GetBytes(text));

    private static string Digest(byte[] bytes)
    {
        using var hash = SHA256.Create();
        return Hex(hash.ComputeHash(bytes));
    }

    private static string Sha256File(string path)
    {
        using var stream = File.OpenRead(path);
        using var hash = SHA256.Create();
        return Hex(hash.ComputeHash(stream));
    }

    private static string Hex(byte[] bytes) => BitConverter.ToString(bytes).Replace("-", "").ToLowerInvariant();

    private static float[] Matrix(Matrix4x4 matrix) => new[]
    {
        matrix.m00, matrix.m01, matrix.m02, matrix.m03,
        matrix.m10, matrix.m11, matrix.m12, matrix.m13,
        matrix.m20, matrix.m21, matrix.m22, matrix.m23,
        matrix.m30, matrix.m31, matrix.m32, matrix.m33,
    };

    private static float[] Vector(Vector3 value) => new[] { value.x, value.y, value.z };
    private static float[] Vector(Vector2 value) => new[] { value.x, value.y };
    private static float[] Rotation(Quaternion value) => new[] { value.x, value.y, value.z, value.w };
    private static float[] ColorValues(Color value) => new[] { value.r, value.g, value.b, value.a };

    private static void Issue(string code, string path, string message, bool active) =>
        manifest.issues.Add(new ExportIssue { code = code, path = path, message = message, active = active });

    [Serializable]
    private sealed class Manifest
    {
        public int version = 1;
        public string scene, sourceSceneSha256, unityVersion;
        public string[] unityBuildScenes, unityPlayerBuildScenes;
        public List<MeshRecord> meshes = new();
        public List<RenderInstance> instances = new();
        public List<CollisionInstance> colliders = new();
        public List<SceneLight> lights = new();
        public List<SceneObject> objects = new();
        public List<LodGroup> lodGroups = new();
        public List<FoliageBatch> foliage = new();
        public List<SceneDecal> decals = new();
        public List<SceneCamera> cameras = new();
        public List<SceneParticles> particles = new();
        public List<ScenePrefab> prefabs = new();
        public List<ExportIssue> issues = new();
        public DayNightEvidence dayNight;
        public CleanupEvidence cleanup;
    }

    [Serializable] private sealed class SceneObject
    {
        public string id, parent, name, path, tag, sourcePrefab;
        public bool active, activeSelf;
        public int layer, staticEditorFlags;
        public float[] matrix, localMatrix;
        public string[] componentTypes;
    }

    [Serializable] private sealed class RenderInstance
    {
        public string id, objectId, path, name, mesh, shadowCasting, lodGroup;
        public string[] materials;
        public bool active, enabled, forceRenderingOff, receiveShadows;
        public int lodLevel = -1;
        public float[] matrix, position, rotation, scale, boundsCenter, boundsSize;
    }

    [Serializable] private sealed class CollisionInstance
    {
        public string id, objectId, path, name, type, mesh;
        public bool active, enabled, trigger, convex;
        public int direction, layer;
        public float radius, height, stepOffset, slopeLimit, skinWidth, minMoveDistance;
        public float[] matrix, center, size, boundsCenter, boundsSize;
    }

    [Serializable] private sealed class SceneLight
    {
        public string id, objectId, name, path, type, bakeType, unit, shadowType;
        public bool active, enabled, useColorTemperature, affectsVolumetrics;
        public float intensity, lightDimmer, volumetricDimmer, colorTemperature, range, spotAngle, innerSpotAngle;
        public float[] matrix, color, areaSize;
    }

    [Serializable] private sealed class SceneDecal
    {
        public string id, objectId, name, path, material, scaleMode;
        public bool active, enabled;
        public float drawDistance, fadeScale, fadeFactor, startAngleFade, endAngleFade;
        public float[] matrix, size, pivot, uvScale, uvBias;
    }

    [Serializable] private sealed class SceneCamera
    {
        public string id, objectId, name, path;
        public bool active, enabled;
        public float fieldOfView, near, far;
        public float[] matrix, localPosition, localRotation;
    }

    [Serializable] private sealed class SceneParticles
    {
        public string id, objectId, name, path, mesh, shape;
        public string[] materials;
        public bool active, rendererEnabled, loop, emissionEnabled;
        public int maxParticles;
        public float duration, emissionRateMin, emissionRateMax, lifetimeMin, lifetimeMax, sizeMin, sizeMax;
        public float[] matrix, shapeScale;
    }

    [Serializable] private sealed class LodGroup
    {
        public string id, objectId, path, fadeMode;
        public bool enabled, active, animateCrossFading;
        public float size;
        public float[] localReferencePoint;
        public LodLevel[] levels;
    }

    [Serializable] private sealed class LodLevel
    {
        public float transitionHeight, fadeWidth;
        public string[] renderers;
    }

    private sealed class LodMembership
    {
        public string id;
        public int level;
    }

    [Serializable] private sealed class ScenePrefab
    {
        public string name, path;
        public PrototypePart[] parts;
    }

    [Serializable] private sealed class PrototypePart
    {
        public string name, mesh, shadowCasting;
        public string[] materials;
        public float[] matrix;
    }

    [Serializable] private sealed class ExportIssue
    {
        public string code, path, message;
        public bool active;
    }
}
