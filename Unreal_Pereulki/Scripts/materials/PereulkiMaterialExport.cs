using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using UnityEditor;
using UnityEngine;
using UnityEngine.Rendering;

// Copy into Assets/Editor of the isolated extraction project alongside the scene exporter.
internal static class PereulkiMaterialExport
{
    private static readonly Dictionary<string, Material> Materials = new Dictionary<string, Material>();
    private static readonly Dictionary<string, TextureEntry> ExportedTextures = new Dictionary<string, TextureEntry>();
    private static readonly HashSet<string> SourceImages = new HashSet<string>(StringComparer.OrdinalIgnoreCase)
    {
        ".bmp", ".dds", ".exr", ".hdr", ".jpeg", ".jpg", ".png", ".psd", ".tga", ".tif", ".tiff"
    };

    internal static void Reset()
    {
        Materials.Clear();
        ExportedTextures.Clear();
    }

    internal static string Register(Material material)
    {
        if (!material) return "";
        var id = AssetId(material);
        Materials[id] = material;
        return id;
    }

    internal static void Write(string transferRoot)
    {
        ExportedTextures.Clear();
        Directory.CreateDirectory(Path.Combine(transferRoot, "Data"));
        Directory.CreateDirectory(Path.Combine(transferRoot, "Textures"));
        var manifest = new MaterialManifest
        {
            source_linear = PlayerSettings.colorSpace == ColorSpace.Linear,
            materials = Materials.OrderBy(pair => pair.Key, StringComparer.Ordinal)
                .Select(pair => ExportMaterial(pair.Key, pair.Value, transferRoot)).ToArray(),
            standalone = new[]
            {
                ExportStandalone("autumn_menu", "Assets/Art/AutumnMenu/StreetAutumnPhoto.png", transferRoot),
                ExportStandalone("employment_desk", "Assets/Resources/EmploymentDesk.png", transferRoot),
                ExportStandalone("pickup_hand", "Assets/Resources/FirstShiftHud/PickupHand.png", transferRoot),
                ExportStars("night_stars", "Assets/StreetHDRP/DayNight/Night sky with stars.asset", transferRoot),
                ExportStars("night_milky_way", "Assets/StreetHDRP/DayNight/Night sky with Milky Way.asset", transferRoot)
            }
        };
        File.WriteAllText(Path.Combine(transferRoot, "Data", "materials.json"), JsonUtility.ToJson(manifest), new UTF8Encoding(false));
        Debug.Log($"PEREULKI_MATERIAL_EXPORT materials={manifest.materials.Length} textures={ExportedTextures.Count}");
    }

    private static string AssetId(UnityEngine.Object asset)
    {
        if (AssetDatabase.TryGetGUIDAndLocalFileIdentifier(asset, out string guid, out long fileId) &&
            !string.IsNullOrEmpty(guid)) return guid + "_" + fileId.ToString(CultureInfo.InvariantCulture);
        return "builtin_" + Hash128.Compute(asset.GetType().Name + ":" + asset.name).ToString();
    }

    private static MaterialEntry ExportMaterial(string id, Material material, string transferRoot)
    {
        var shader = material.shader;
        var entry = new MaterialEntry
        {
            id = id,
            name = material.name,
            path = AssetDatabase.GetAssetPath(material),
            shader_name = shader ? shader.name : "",
            shader_keywords = material.shaderKeywords,
            render_queue = material.renderQueue,
            double_sided = material.doubleSidedGI
        };
        if (!shader) return entry;
        for (int index = 0; index < shader.GetPropertyCount(); index++)
        {
            string name = shader.GetPropertyName(index);
            if (name.StartsWith("unity_", StringComparison.Ordinal)) continue;
            switch (shader.GetPropertyType(index))
            {
                case ShaderPropertyType.Texture:
                    var texture = material.GetTexture(name);
                    if (!texture) continue;
                    var asset = ExportTexture(texture, transferRoot);
                    entry.textures.Add(new MaterialTexture
                    {
                        key = name,
                        id = asset.id,
                        path = asset.path,
                        staged_path = asset.staged_path,
                        error = asset.error,
                        srgb = asset.srgb,
                        normal_map = asset.normal_map,
                        flip_green = asset.flip_green,
                        wrap_u = asset.wrap_u,
                        wrap_v = asset.wrap_v,
                        scale = material.GetTextureScale(name),
                        offset = material.GetTextureOffset(name)
                    });
                    break;
                case ShaderPropertyType.Color:
                    var color = material.GetColor(name);
                    entry.colors.Add(new ColorEntry { key = name, value = color });
                    break;
                case ShaderPropertyType.Vector:
                    var vector = material.GetVector(name);
                    entry.colors.Add(new ColorEntry { key = name, value = new Color(vector.x, vector.y, vector.z, vector.w) });
                    break;
                case ShaderPropertyType.Float:
                case ShaderPropertyType.Range:
                    entry.floats.Add(new FloatEntry { key = name, value = material.GetFloat(name) });
                    break;
                case ShaderPropertyType.Int:
                    entry.floats.Add(new FloatEntry { key = name, value = material.GetInteger(name) });
                    break;
            }
        }
        return entry;
    }

    private static TextureEntry ExportStandalone(string key, string path, string transferRoot)
    {
        var source = AssetDatabase.LoadAssetAtPath<Texture2D>(path);
        return source ? ExportTexture(source, transferRoot, key) : new TextureEntry { id = key, path = path, error = "Source texture was not found" };
    }

    private static TextureEntry ExportStars(string key, string path, string transferRoot)
    {
        var entry = new TextureEntry { id = key, path = path, srgb = false, wrap_u = "Repeat", wrap_v = "Clamp" };
        var cubemap = AssetDatabase.LoadAssetAtPath<Cubemap>(path);
        Texture2D panorama = null;
        try
        {
            if (!cubemap || !cubemap.isReadable) throw new InvalidOperationException("Source cubemap CPU data is unavailable");
            int faceSize = cubemap.width;
            int width = faceSize * 4;
            int height = faceSize * 2;
            var faces = Enumerable.Range(0, 6).Select(face => cubemap.GetPixels((CubemapFace)face)).ToArray();
            var pixels = new Color[width * height];
            var longitude = Enumerable.Range(0, width).Select(x => ((x + .5f) / width * 2f - 1f) * Mathf.PI).ToArray();
            var sinLongitude = longitude.Select(Mathf.Sin).ToArray();
            var cosLongitude = longitude.Select(Mathf.Cos).ToArray();
            for (int row = 0; row < height; row++)
            {
                float latitude = ((row + .5f) / height - .5f) * Mathf.PI;
                float y = Mathf.Sin(latitude);
                float radius = Mathf.Cos(latitude);
                for (int column = 0; column < width; column++)
                {
                    float x = cosLongitude[column] * radius;
                    float z = sinLongitude[column] * radius;
                    float ax = Mathf.Abs(x), ay = Mathf.Abs(y), az = Mathf.Abs(z);
                    int face;
                    float u, v, depth;
                    if (ax >= ay && ax >= az) { face = x >= 0 ? 0 : 1; depth = ax; u = x >= 0 ? -z : z; v = y; }
                    else if (ay >= az) { face = y >= 0 ? 2 : 3; depth = ay; u = x; v = y >= 0 ? -z : z; }
                    else { face = z >= 0 ? 4 : 5; depth = az; u = z >= 0 ? x : -x; v = y; }
                    float faceX = Mathf.Clamp((u / depth * .5f + .5f) * faceSize - .5f, 0, faceSize - 1);
                    float faceY = Mathf.Clamp((v / depth * .5f + .5f) * faceSize - .5f, 0, faceSize - 1);
                    int x0 = (int)faceX, y0 = (int)faceY;
                    int x1 = Mathf.Min(faceSize - 1, x0 + 1), y1 = Mathf.Min(faceSize - 1, y0 + 1);
                    var data = faces[face];
                    var near = Color.LerpUnclamped(data[y0 * faceSize + x0], data[y0 * faceSize + x1], faceX - x0);
                    var far = Color.LerpUnclamped(data[y1 * faceSize + x0], data[y1 * faceSize + x1], faceX - x0);
                    pixels[row * width + column] = Color.LerpUnclamped(near, far, faceY - y0);
                }
            }
            panorama = new Texture2D(width, height, TextureFormat.RGBAHalf, false, true);
            panorama.SetPixels(pixels);
            panorama.Apply(false);
            entry.staged_path = "Textures/" + key + ".exr";
            File.WriteAllBytes(Path.Combine(transferRoot, entry.staged_path), panorama.EncodeToEXR(Texture2D.EXRFlags.CompressZIP));
            ExportedTextures.Add(key, entry);
        }
        catch (Exception exception)
        {
            entry.staged_path = "";
            entry.error = exception.Message;
        }
        finally
        {
            if (panorama) UnityEngine.Object.DestroyImmediate(panorama);
        }
        return entry;
    }

    private static TextureEntry ExportTexture(Texture texture, string transferRoot, string explicitId = null)
    {
        var id = explicitId ?? AssetId(texture);
        if (ExportedTextures.TryGetValue(id, out TextureEntry existing)) return existing;

        var sourcePath = AssetDatabase.GetAssetPath(texture);
        var importer = string.IsNullOrEmpty(sourcePath) ? null : AssetImporter.GetAtPath(sourcePath) as TextureImporter;
        var entry = new TextureEntry
        {
            id = id,
            path = sourcePath,
            srgb = importer?.sRGBTexture ?? true,
            normal_map = importer?.textureType == TextureImporterType.NormalMap,
            flip_green = importer?.flipGreenChannel ?? false,
            wrap_u = texture.wrapModeU.ToString(),
            wrap_v = texture.wrapModeV.ToString()
        };
        ExportedTextures.Add(id, entry);

        try
        {
            var extension = Path.GetExtension(sourcePath);
            var original = Path.GetFullPath(sourcePath);
            if (texture is Texture2D && SourceImages.Contains(extension) && File.Exists(original))
            {
                entry.staged_path = "Textures/" + id + extension.ToLowerInvariant();
                File.Copy(original, Path.Combine(transferRoot, entry.staged_path), true);
            }
            else if (texture is Texture2D readable && readable.isReadable)
            {
                entry.staged_path = "Textures/" + id + ".png";
                var pixels = readable.EncodeToPNG();
                if (pixels == null || pixels.Length == 0) throw new InvalidOperationException("Texture encoder returned no data");
                File.WriteAllBytes(Path.Combine(transferRoot, entry.staged_path), pixels);
            }
            else
            {
                entry.error = "Source texture has no directly importable image and cannot be read in batch: " + texture.GetType().Name;
            }
        }
        catch (Exception exception)
        {
            entry.staged_path = "";
            entry.error = exception.Message;
        }
        return entry;
    }

    [Serializable]
    private sealed class MaterialManifest
    {
        public bool source_linear;
        public MaterialEntry[] materials;
        public TextureEntry[] standalone;
    }

    [Serializable]
    private sealed class MaterialEntry
    {
        public string id, name, path, shader_name;
        public string[] shader_keywords;
        public int render_queue;
        public bool double_sided;
        public List<MaterialTexture> textures = new List<MaterialTexture>();
        public List<FloatEntry> floats = new List<FloatEntry>();
        public List<ColorEntry> colors = new List<ColorEntry>();
    }

    [Serializable]
    private class TextureEntry
    {
        public string id, path, staged_path, error, wrap_u, wrap_v;
        public bool srgb, normal_map, flip_green;
    }

    [Serializable]
    private sealed class MaterialTexture : TextureEntry
    {
        public string key;
        public Vector2 scale;
        public Vector2 offset;
    }

    [Serializable]
    private sealed class FloatEntry
    {
        public string key;
        public float value;
    }

    [Serializable]
    private sealed class ColorEntry
    {
        public string key;
        public Color value;
    }
}
