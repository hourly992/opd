using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using Object = UnityEngine.Object;

public static partial class PereulkiGeometryExport
{
    /// <summary>Runs the original runtime batch generator against a cloned scene in editor mode.</summary>
    public static void ExportAutumnClusters()
    {
        const string ScenePath = "Assets/Scenes/Street.unity";
        const string SourceScript = "Assets/Scripts/Environment/StreetAutumnClusters.cs";
        GameObject generator = null;
        var generatedMeshes = new List<Mesh>();
        try
        {
            var path = Argument(Environment.GetCommandLineArgs(), "-pereulkiTransfer");
            if (String.IsNullOrWhiteSpace(path))
                throw new ArgumentException("Specify -pereulkiTransfer followed by the destination directory.");
            transferRoot = Path.GetFullPath(path);
            if (InsideProject(transferRoot))
                throw new ArgumentException("The transfer directory must be outside the Unity project.");
            Directory.CreateDirectory(Path.Combine(transferRoot, "Meshes"));
            Directory.CreateDirectory(Path.Combine(transferRoot, "SourceEvidence"));

            manifest = new Manifest
            {
                scene = ScenePath,
                sourceSceneSha256 = Sha256File(ScenePath),
                unityVersion = Application.unityVersion
            };
            meshIds = new Dictionary<Mesh, string>();
            EditorSceneManager.OpenScene(ScenePath, OpenSceneMode.Single);
            var script = AssetDatabase.LoadAssetAtPath<MonoScript>(SourceScript);
            var type = script ? script.GetClass() : null;
            if (type == null || !typeof(MonoBehaviour).IsAssignableFrom(type))
                throw new InvalidOperationException("The source StreetAutumnClusters component is not available.");

            generator = new GameObject("Autumn cluster export");
            var instance = generator.AddComponent(type);
            const BindingFlags Fields = BindingFlags.Instance | BindingFlags.NonPublic;
            var start = type.GetMethod("Start", Fields);
            if (start?.Invoke(instance, null) is not IEnumerator coroutine)
                throw new InvalidOperationException("The source Start coroutine could not be opened.");
            Physics.SyncTransforms();
            while (coroutine.MoveNext())
            {
                if (coroutine.Current != null)
                    throw new InvalidOperationException("The source generator now requires a realtime yield.");
            }

            var batches = new List<AutumnCluster>();
            foreach (var renderer in generator.GetComponentsInChildren<MeshRenderer>())
            {
                var filter = renderer.GetComponent<MeshFilter>();
                var lod = renderer.GetComponent<LODGroup>();
                if (!filter || !filter.sharedMesh || !lod || !renderer.sharedMaterial)
                    throw new InvalidOperationException("An authored cluster is missing its render data or culling.");
                var mesh = filter.sharedMesh;
                generatedMeshes.Add(mesh);
                var transform = renderer.transform;
                var id = "autumn_cluster_" + Hash(mesh.name + "/" + batches.Count);
                if (String.IsNullOrEmpty(WriteMesh(mesh, id, "", ObjectPath(transform))))
                    throw new InvalidOperationException($"Failed to export runtime leaf mesh {mesh.name}.");
                var lods = lod.GetLODs();
                batches.Add(new AutumnCluster
                {
                    id = id,
                    mesh = id,
                    name = mesh.name,
                    material = PereulkiMaterialExport.Register(renderer.sharedMaterial),
                    matrix = Matrix(transform.localToWorldMatrix),
                    lodSize = lod.size,
                    screenRelativeTransitionHeight = lods.Length > 0 ? lods[0].screenRelativeTransitionHeight : 0
                });
            }

            var leafCounts = (int[])type.GetField("leavesByKind", Fields).GetValue(instance);
            var patchCounts = (int[])type.GetField("patchesByKind", Fields).GetValue(instance);
            if (batches.Count == 0 || leafCounts.Sum() * 4 != manifest.meshes.Sum(item => item.vertexCount))
                throw new InvalidOperationException("A generated leaf is missing from the exported mesh batches.");
            var evidence = new AutumnClusterEvidence
            {
                version = 1,
                scene = ScenePath,
                sourceSceneSha256 = manifest.sourceSceneSha256,
                sourceScriptSha256 = Sha256File(SourceScript),
                unityVersion = manifest.unityVersion,
                categoryOrder = new[] { "curb", "lawn", "tree" },
                leafCounts = leafCounts,
                patchCounts = patchCounts,
                meshes = manifest.meshes,
                batches = batches
            };
            File.WriteAllText(Path.Combine(transferRoot, "SourceEvidence", "StreetAutumnClusters.json"),
                JsonUtility.ToJson(evidence, true), Utf8);
            Debug.Log($"PEREULKI_SOURCE_AUTUMN_CLUSTERS leaves={leafCounts.Sum()} patches={patchCounts.Sum()} batches={batches.Count}");
        }
        catch (Exception exception)
        {
            Debug.LogException(exception);
            if (Application.isBatchMode)
                EditorApplication.Exit(1);
            else
                throw;
        }
        finally
        {
            foreach (var mesh in generatedMeshes)
                if (mesh)
                    Object.DestroyImmediate(mesh);
            if (generator)
                Object.DestroyImmediate(generator);
        }
    }

    [Serializable]
    private sealed class AutumnClusterEvidence
    {
        public int version;
        public string scene, sourceSceneSha256, sourceScriptSha256, unityVersion;
        public string[] categoryOrder;
        public int[] leafCounts, patchCounts;
        public List<MeshRecord> meshes;
        public List<AutumnCluster> batches;
    }

    [Serializable]
    private sealed class AutumnCluster
    {
        public string id, mesh, name, material;
        public float[] matrix;
        public float lodSize, screenRelativeTransitionHeight;
    }
}
