using System;
using System.IO;
using System.Linq;
using System.Text;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

/// <summary>Captures the legacy generated TextMesh objects that do not have saved MeshFilters.</summary>
public static class PereulkiSourceLabels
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
        var labels = scene.GetRootGameObjects().SelectMany(root => root.GetComponentsInChildren<TextMesh>(true));
        var records = new Report
        {
            labels = labels.Select(label =>
            {
                var renderer = label.GetComponent<Renderer>();
                var fontPath = AssetDatabase.GetAssetPath(label.font);
                var basename = Path.GetFileName(fontPath);
                if (File.Exists(fontPath))
                    File.Copy(fontPath, Path.Combine(directory, basename), true);
                var fontLicense = Path.Combine(Path.GetDirectoryName(fontPath) ?? string.Empty, "OFL.txt");
                if (File.Exists(fontLicense))
                    File.Copy(fontLicense, Path.Combine(directory, Path.GetFileNameWithoutExtension(basename) + "-OFL.txt"), true);
                var id = GlobalObjectId.GetGlobalObjectIdSlow(label.gameObject);
                var materials = renderer ? renderer.sharedMaterials : Array.Empty<Material>();
                return new Label
                {
                    objectId = id.ToString(),
                    objectName = label.name,
                    active = label.gameObject.activeInHierarchy && renderer && renderer.enabled,
                    filename = "label_" + id.targetObjectId,
                    text = label.text,
                    color = label.color,
                    fontPath = fontPath,
                    transferredFont = "SourceEvidence/" + basename,
                    fontSize = label.fontSize,
                    fontStyle = label.fontStyle.ToString(),
                    characterSize = label.characterSize,
                    lineSpacing = label.lineSpacing,
                    offsetZ = label.offsetZ,
                    anchor = label.anchor.ToString(),
                    alignment = label.alignment.ToString(),
                    materialNames = materials.Select(material => material ? material.name : "").ToArray(),
                    materialPaths = materials.Select(material => material ? AssetDatabase.GetAssetPath(material) : "").ToArray(),
                    shaderNames = materials.Select(material => material && material.shader ? material.shader.name : "").ToArray(),
                    matrix = Matrix(label.transform.localToWorldMatrix),
                    boundsMin = renderer ? renderer.localBounds.min : Vector3.zero,
                    boundsMax = renderer ? renderer.localBounds.max : Vector3.zero,
                };
            }).ToArray(),
        };
        File.WriteAllText(Path.Combine(directory, "StreetLabels.json"), JsonUtility.ToJson(records, true), new UTF8Encoding(false));
        Debug.Log($"PEREULKI_SOURCE_LABELS labels={records.labels.Length} active={records.labels.Count(label => label.active)}");
    }

    private static float[] Matrix(Matrix4x4 matrix) => new[]
    {
        matrix.m00, matrix.m01, matrix.m02, matrix.m03,
        matrix.m10, matrix.m11, matrix.m12, matrix.m13,
        matrix.m20, matrix.m21, matrix.m22, matrix.m23,
        matrix.m30, matrix.m31, matrix.m32, matrix.m33,
    };

    [Serializable] private sealed class Report
    {
        public string source = "Assets/Scenes/Street.unity";
        public Label[] labels;
    }

    [Serializable] private sealed class Label
    {
        public string objectId, objectName, text, filename, fontPath, transferredFont, fontStyle, anchor, alignment;
        public bool active;
        public Color color;
        public int fontSize;
        public float characterSize, lineSpacing, offsetZ;
        public string[] materialNames, materialPaths, shaderNames;
        public float[] matrix;
        public Vector3 boundsMin, boundsMax;
    }
}
