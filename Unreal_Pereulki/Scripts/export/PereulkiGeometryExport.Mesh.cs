using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using Unity.Collections;
using UnityEditor;
using UnityEngine;
using UnityEngine.Rendering;

public static partial class PereulkiGeometryExport
{
    private static string ExportMesh(Mesh mesh, string source)
    {
        if (meshIds.TryGetValue(mesh, out var known))
            return known;
        var id = AssetDatabase.TryGetGUIDAndLocalFileIdentifier(mesh, out string guid, out long fileId) && !String.IsNullOrEmpty(guid)
            ? guid + "_" + fileId.ToString(CultureInfo.InvariantCulture)
            : "local_" + Hash(manifest.scene + "/mesh/" + source + "/" + mesh.name + "/" + meshIds.Count.ToString(CultureInfo.InvariantCulture));
        return WriteMesh(mesh, id, AssetDatabase.GetAssetPath(mesh), source);
    }

    private static string WriteMesh(Mesh mesh, string id, string assetPath, string source)
    {
        string relative = "Meshes/" + id + ".meshbin";
        string file = Path.Combine(transferRoot, relative);
        try
        {
            using var snapshot = MeshUtility.AcquireReadOnlyMeshData(mesh);
            var data = snapshot[0];
            var record = new MeshRecord
            {
                id = id,
                name = mesh.name,
                assetPath = assetPath,
                file = relative,
                vertexCount = data.vertexCount,
                submeshes = new SubmeshRecord[data.subMeshCount],
                uvDimensions = new int[8],
                hasNormals = data.HasVertexAttribute(VertexAttribute.Normal),
                hasTangents = data.HasVertexAttribute(VertexAttribute.Tangent),
                hasColors = data.HasVertexAttribute(VertexAttribute.Color),
                boundsCenter = Vector(mesh.bounds.center),
                boundsSize = Vector(mesh.bounds.size),
            };

            using (var writer = new BinaryWriter(File.Create(file), Utf8))
            {
                using var points = new NativeArray<Vector3>(data.vertexCount, Allocator.Temp, NativeArrayOptions.UninitializedMemory);
                data.GetVertices(points);
                foreach (var value in points)
                    Write(writer, value);
                if (record.hasNormals)
                {
                    data.GetNormals(points);
                    foreach (var value in points)
                        Write(writer, value);
                }
                if (record.hasTangents)
                {
                    using var tangents = new NativeArray<Vector4>(data.vertexCount, Allocator.Temp, NativeArrayOptions.UninitializedMemory);
                    data.GetTangents(tangents);
                    foreach (var value in tangents)
                    {
                        writer.Write(value.x);
                        writer.Write(value.y);
                        writer.Write(value.z);
                        writer.Write(value.w);
                    }
                }
                if (record.hasColors)
                {
                    using var colors = new NativeArray<Color32>(data.vertexCount, Allocator.Temp, NativeArrayOptions.UninitializedMemory);
                    data.GetColors(colors);
                    foreach (var value in colors)
                    {
                        writer.Write(value.r);
                        writer.Write(value.g);
                        writer.Write(value.b);
                        writer.Write(value.a);
                    }
                }
                var uvBuffer = new NativeArray<Vector4>(data.vertexCount, Allocator.Temp, NativeArrayOptions.UninitializedMemory);
                try
                {
                    for (int channel = 0; channel < record.uvDimensions.Length; channel++)
                    {
                        var attribute = (VertexAttribute)((int)VertexAttribute.TexCoord0 + channel);
                        if (!data.HasVertexAttribute(attribute))
                            continue;
                        int dimension = data.GetVertexAttributeDimension(attribute);
                        record.uvDimensions[channel] = dimension;
                        data.GetUVs(channel, uvBuffer);
                        foreach (var uv in uvBuffer)
                        {
                            writer.Write(uv.x);
                            if (dimension > 1) writer.Write(uv.y);
                            if (dimension > 2) writer.Write(uv.z);
                            if (dimension > 3) writer.Write(uv.w);
                        }
                    }
                }
                finally
                {
                    uvBuffer.Dispose();
                }
                for (int index = 0; index < data.subMeshCount; index++)
                {
                    var submesh = data.GetSubMesh(index);
                    record.submeshes[index] = new SubmeshRecord { topology = submesh.topology.ToString(), indexCount = submesh.indexCount };
                    if (submesh.topology != MeshTopology.Triangles)
                        Issue("nontriangle_mesh", source, mesh.name + ": " + submesh.topology, true);
                    using var indices = new NativeArray<int>(submesh.indexCount, Allocator.Temp, NativeArrayOptions.UninitializedMemory);
                    data.GetIndices(indices, index, true);
                    foreach (var vertex in indices)
                        writer.Write((uint)vertex);
                }
            }
            meshIds.Add(mesh, id);
            record.bytes = new FileInfo(file).Length;
            manifest.meshes.Add(record);
            return id;
        }
        catch (Exception exception)
        {
            if (File.Exists(file))
                File.Delete(file);
            meshIds.Add(mesh, "");
            Issue("mesh_export_failed", source, mesh.name + ": " + exception.Message, true);
            Debug.LogError($"PEREULKI_MESH_EXPORT_ERROR {id} {mesh.name}: {exception}");
            return "";
        }
    }

    private static string ExportTerrainHeightmap(TerrainData data, string source)
    {
        var id = "terrain_" + Hash(AssetDatabase.GetAssetPath(data));
        if (manifest.meshes.Exists(item => item.id == id))
            return id;
        int resolution = data.heightmapResolution;
        var heights = data.GetHeights(0, 0, resolution, resolution);
        int holeResolution = data.holesResolution;
        var holes = holeResolution > 0 ? data.GetHoles(0, 0, holeResolution, holeResolution) : null;
        var vertices = new Vector3[resolution * resolution];
        var uv = new Vector2[vertices.Length];
        var triangles = new List<int>((resolution - 1) * (resolution - 1) * 6);
        Vector3 size = data.size;
        for (int z = 0; z < resolution; z++)
        for (int x = 0; x < resolution; x++)
        {
            int i = z * resolution + x;
            float u = x / (float)(resolution - 1);
            float v = z / (float)(resolution - 1);
            uv[i] = new Vector2(u, v);
            vertices[i] = new Vector3(u * size.x, heights[z, x] * size.y, v * size.z);
            if (x == resolution - 1 || z == resolution - 1 || (holes != null && !holes[z, x]))
                continue;
            triangles.Add(i);
            triangles.Add(i + resolution);
            triangles.Add(i + 1);
            triangles.Add(i + 1);
            triangles.Add(i + resolution);
            triangles.Add(i + resolution + 1);
        }
        var generated = new Mesh { name = data.name, indexFormat = IndexFormat.UInt32, vertices = vertices, uv = uv };
        generated.SetTriangles(triangles, 0);
        generated.RecalculateNormals();
        generated.RecalculateBounds();
        try
        {
            return WriteMesh(generated, id, AssetDatabase.GetAssetPath(data), source);
        }
        finally
        {
            meshIds.Remove(generated);
            UnityEngine.Object.DestroyImmediate(generated);
        }
    }

    private static void Write(BinaryWriter writer, Vector3 value)
    {
        writer.Write(value.x);
        writer.Write(value.y);
        writer.Write(value.z);
    }

    [Serializable] private sealed class MeshRecord
    {
        public string id, name, assetPath, file;
        public int vertexCount;
        public long bytes;
        public SubmeshRecord[] submeshes;
        public int[] uvDimensions;
        public bool hasNormals, hasTangents, hasColors;
        public float[] boundsCenter, boundsSize;
    }

    [Serializable] private sealed class SubmeshRecord
    {
        public string topology;
        public int indexCount;
    }
}
