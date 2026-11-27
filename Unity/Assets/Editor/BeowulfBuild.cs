using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEngine;

public static class BeowulfBuild
{
    [Serializable]
    private sealed class Geometry
    {
        public float[] vertices,
            normals,
            uvs;
        public Surface[] surfaces;
    }

    [Serializable]
    private sealed class Surface
    {
        public string material;
        public int[] indices;
    }

    public static void Run()
    {
        const string input = "Assets/Input/";
        const string output = "Assets/Generated/";
        Directory.CreateDirectory(output);
        AssetDatabase.Refresh();
        var paths = new List<string>();
        var materials = new HashSet<string>();
        foreach (
            var key in new[]
            {
                "upper",
                "barrel",
                "gas_block",
                "magazine",
                "bolt",
                "lower",
                "trigger",
                "selector",
                "release",
                "bolt_catch",
            }
        )
        {
            var data = JsonUtility.FromJson<Geometry>(File.ReadAllText(input + key + ".json"));
            var mesh = new Mesh
            {
                name = key,
                indexFormat = UnityEngine.Rendering.IndexFormat.UInt32,
            };
            mesh.vertices = Enumerable
                .Range(0, data.vertices.Length / 3)
                .Select(i => new Vector3(
                    data.vertices[3 * i],
                    data.vertices[3 * i + 1],
                    data.vertices[3 * i + 2]
                ))
                .ToArray();
            mesh.normals = Enumerable
                .Range(0, data.normals.Length / 3)
                .Select(i => new Vector3(
                    data.normals[3 * i],
                    data.normals[3 * i + 1],
                    data.normals[3 * i + 2]
                ))
                .ToArray();
            mesh.uv = Enumerable
                .Range(0, data.uvs.Length / 2)
                .Select(i => new Vector2(data.uvs[2 * i], data.uvs[2 * i + 1]))
                .ToArray();
            mesh.subMeshCount = data.surfaces.Length;
            for (int i = 0; i < data.surfaces.Length; i++)
            {
                var surface = data.surfaces[i];
                mesh.SetTriangles(surface.indices, i);
                materials.Add(surface.material);
            }
            mesh.RecalculateBounds();
            mesh.RecalculateTangents();
            var path = output + key + ".asset";
            AssetDatabase.DeleteAsset(path);
            AssetDatabase.CreateAsset(mesh, path);
            paths.Add(path);
            File.WriteAllLines(
                Path.Combine("../Staging", key + "-materials.txt"),
                data.surfaces.Select(s => s.material)
            );
        }
        foreach (var key in materials)
        {
            var albedo = AssetDatabase.LoadAssetAtPath<Texture2D>(input + key + "_BaseColor.png")
                ?? AssetDatabase.LoadAssetAtPath<Texture2D>(input + key + "_BaseColor_black.png");
            var normalPath = input + key + "_Normal_OpenGL.png";
            var importer = AssetImporter.GetAtPath(normalPath) as TextureImporter;
            if (albedo == null || importer == null)
                throw new InvalidOperationException("Missing PBR textures for " + key);
            importer.textureType = TextureImporterType.NormalMap;
            importer.maxTextureSize = 2048;
            importer.SaveAndReimport();
            var mat = new Material(Shader.Find("Standard")) { name = key, mainTexture = albedo };
            mat.SetTexture("_BumpMap", AssetDatabase.LoadAssetAtPath<Texture2D>(normalPath));
            mat.EnableKeyword("_NORMALMAP");
            mat.SetFloat("_Metallic", key.Contains("pmag") ? 0.05f : 0.45f);
            mat.SetFloat("_Glossiness", 0.42f);
            var path = output + key + ".mat";
            AssetDatabase.DeleteAsset(path);
            AssetDatabase.CreateAsset(mat, path);
            paths.Add(path);
        }
        AssetDatabase.SaveAssets();
        string target = Path.GetFullPath("../Staging/bundles");
        var bundle = BuildPipeline.BuildAssetBundles(
            target,
            new[]
            {
                new AssetBundleBuild
                {
                    assetBundleName = "hawks_beowulf_meshes.bundle",
                    assetNames = paths.ToArray(),
                },
            },
            BuildAssetBundleOptions.ChunkBasedCompression
                | BuildAssetBundleOptions.ForceRebuildAssetBundle,
            BuildTarget.StandaloneWindows64
        );
        if (bundle == null)
            throw new InvalidOperationException("Beowulf geometry bundle build failed.");
    }
}
