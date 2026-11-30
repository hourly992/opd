"""Import the original menu audio and authored trash-bag shapes, plus the pickup outline."""

import json
import os
from pathlib import Path
import shutil
import struct
import sys

import unreal

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "materials"))

from import_materials import Graph, MaterialImporter


DESTINATION = "/Game/Pereulki/Gameplay"
ASSETS = unreal.EditorAssetLibrary
FACTORY = unreal.AssetToolsHelpers.get_asset_tools()
EDITOR = unreal.MaterialEditingLibrary
AUDIO = ("Pickup", "BagRustle", "Music", "Hover", "Enter", "Click", "HouseSparrow", "GreatTit", "TreeLeaves")


def import_audio(evidence):
    tasks = []
    for name in AUDIO:
        path = evidence / f"{name}.wav"
        if not path.is_file():
            raise FileNotFoundError(path)
        if ASSETS.does_asset_exist(f"{DESTINATION}/{name}"):
            continue
        task = unreal.AssetImportTask()
        task.set_editor_property("filename", str(path))
        task.set_editor_property("destination_path", DESTINATION)
        task.set_editor_property("automated", True)
        task.set_editor_property("save", True)
        tasks.append(task)
    if tasks:
        FACTORY.import_asset_tasks(tasks)
        for task in tasks:
            if not task.get_objects():
                raise RuntimeError(f"Failed to import {task.get_editor_property('filename')}")
    music = ASSETS.load_asset(f"{DESTINATION}/Music")
    if music and not music.get_editor_property("looping"):
        music.set_editor_property("looping", True)
        ASSETS.save_loaded_asset(music)


def read_bag_shapes(path):
    data = path.read_bytes()
    magic, vertices_count, index_count = struct.unpack_from("<III", data)
    if magic != 0x31474142 or index_count % 3 or vertices_count > 65536:
        raise ValueError(f"Invalid Unity Trashbag payload header in {path}")
    offset = 12

    def unpack(code, count):
        nonlocal offset
        fmt = f"<{count}{code}"
        values = struct.unpack_from(fmt, data, offset)
        offset += struct.calcsize(fmt)
        return values

    def points(dimensions):
        flat = unpack("f", vertices_count * dimensions)
        return list(zip(*(flat[i::dimensions] for i in range(dimensions))))

    vertices = points(3)
    normals = points(3)
    uv = points(2)
    indices = unpack("H", index_count)
    faces = list(zip(indices[::3], indices[1::3], indices[2::3]))
    full = ("Full", vertices, normals)
    shapes = [full]
    for name in ("Half", "Empty"):
        position_delta = points(3)
        normal_delta = points(3)
        positions = [tuple(a + b for a, b in zip(point, change)) for point, change in zip(vertices, position_delta)]
        shading = [tuple(a + b for a, b in zip(point, change)) for point, change in zip(normals, normal_delta)]
        shapes.append((name, positions, shading))
    if offset != len(data) or max(indices, default=vertices_count) >= vertices_count:
        raise ValueError(f"Trashbag data length or index bounds are invalid in {path}")
    return shapes, uv, faces


def make_bag_mesh(folder, bag_material):
    shapes, uvs, faces = read_bag_shapes(folder / "Trashbag_Geometry.bytes")
    normals_uv = [unreal.Vector2D(u, 1.0 - v) for u, v in uvs]
    # The Unity data's winding follows its authored normals. UE MeshDescription
    # expects the opposite raster/collision facing after the cyclic axis mapping.
    triangles = [unreal.IntVector(a, c, b) for a, b, c in faces if len({a, b, c}) == 3]
    for shape, points, normals in shapes:
        path = f"{DESTINATION}/SM_Trashbag{shape}"
        if ASSETS.does_asset_exist(path):
            continue
        mesh = unreal.new_object(unreal.DynamicMesh)
        buffer = unreal.GeometryScriptSimpleMeshBuffers()
        buffer.set_editor_property("vertices", [unreal.Vector(z * 100, x * 100, y * 100) for x, y, z in points])
        buffer.set_editor_property("normals", [unreal.Vector(z, x, y) for x, y, z in normals])
        buffer.set_editor_property("uv0", normals_uv)
        buffer.set_editor_property("triangles", triangles)
        unreal.GeometryScript_MeshEdits.append_buffers_to_mesh(mesh, buffer)
        options = unreal.GeometryScriptCreateNewStaticMeshAssetOptions()
        options.set_editor_property("enable_recompute_normals", False)
        options.set_editor_property("enable_recompute_tangents", True)
        options.set_editor_property("enable_collision", False)
        out, result = unreal.GeometryScript_NewAssetUtils.create_new_static_mesh_asset_from_mesh(mesh, path, options)
        if out is None:
            raise RuntimeError(f"Unable to create the original bag mesh {path}: {result}")
        if bag_material is not None:
            out.set_material(0, bag_material)
        ASSETS.set_metadata_tag(out, "PereulkiUnityWinding", "UE58")
        if not ASSETS.save_loaded_asset(out):
            raise RuntimeError(f"Unable to save the original bag mesh {path}")


def make_outline():
    name = "M_PickupOutline"
    path = f"{DESTINATION}/{name}"
    if ASSETS.does_asset_exist(path):
        return ASSETS.load_asset(path)
    material = FACTORY.create_asset(name, DESTINATION, unreal.Material, unreal.MaterialFactoryNew())
    material.set_editor_property("material_domain", unreal.MaterialDomain.MD_POST_PROCESS)
    material.set_editor_property("blendable_location", unreal.BlendableLocation.BL_SCENE_COLOR_AFTER_TONEMAPPING)
    graph = Graph(material)
    scene = graph.node("SceneTexture", scene_texture_id=unreal.SceneTextureId.PPI_POST_PROCESS_INPUT0)
    stencil = graph.node("SceneTexture", scene_texture_id=unreal.SceneTextureId.PPI_CUSTOM_STENCIL)
    scene_depth = graph.node("SceneTexture", scene_texture_id=unreal.SceneTextureId.PPI_SCENE_DEPTH)
    custom_depth = graph.node("SceneTexture", scene_texture_id=unreal.SceneTextureId.PPI_CUSTOM_DEPTH)
    effect = graph.custom("Visible outline of cleanup objects", 3, """
        float2 stencilUV = GetDefaultSceneTextureUV(Parameters, 25);
        float2 worldUV = GetDefaultSceneTextureUV(Parameters, 1);
        float2 targetUV = GetDefaultSceneTextureUV(Parameters, 13);
        float2 stepUV = PixelSize.xy * 1.45;
        const float2 offsets[8] = {
            float2(-1, 0), float2(1, 0), float2(0, -1), float2(0, 1),
            float2(-1, -1), float2(1, -1), float2(-1, 1), float2(1, 1)
        };
        if (abs(CenterStencil.r - 252.0) < 0.5 && CenterTarget.r <= CenterWorld.r + 2.5)
            return BaseColor.rgb;
        float edge = 0.0;
        [unroll] for (int i = 0; i < 8; ++i) {
            float2 delta = offsets[i] * stepUV;
            float value = SceneTextureLookup(Parameters, ClampSceneTextureUV(stencilUV + delta, 25), 25, false).r;
            if (abs(value - 252.0) < 0.5) {
                float target = SceneTextureLookup(Parameters, ClampSceneTextureUV(targetUV + delta, 13), 13, false).r;
                float world = SceneTextureLookup(Parameters, ClampSceneTextureUV(worldUV + delta, 1), 1, false).r;
                edge = max(edge, target <= world + 2.5 ? 1.0 : 0.0);
            }
        }
        return lerp(BaseColor.rgb, float3(0.033, 0.35, 0.94), edge * 0.92);
    """, BaseColor=(scene, "Color"), PixelSize=(stencil, "InvSize"),
        CenterStencil=(stencil, "Color"), CenterWorld=(scene_depth, "Color"),
        CenterTarget=(custom_depth, "Color"))
    graph.output(effect, "EMISSIVE_COLOR")
    EDITOR.layout_material_expressions(material)
    EDITOR.recompile_material(material)
    if not ASSETS.save_loaded_asset(material):
        raise RuntimeError(f"Unable to save pickup outline material {path}")
    return material


def make_bird_material():
    name = "M_DistrictBird"
    path = f"{DESTINATION}/{name}"
    if ASSETS.does_asset_exist(path):
        return ASSETS.load_asset(path)

    material = FACTORY.create_asset(name, DESTINATION, unreal.Material, unreal.MaterialFactoryNew())
    if material is None:
        raise RuntimeError(f"Unable to create the original bird silhouette material {path}")
    material.set_editor_property("two_sided", True)
    material.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
    graph = Graph(material, defer_outputs=True)
    color = graph.node("Constant3Vector", constant=unreal.LinearColor(0.049, 0.045, 0.040, 1))
    exposure = graph.node("EyeAdaptationInverse")
    graph.link(color, exposure, "")
    graph.output(exposure, "EMISSIVE_COLOR")
    graph.connect_outputs()
    EDITOR.layout_material_expressions(material)
    EDITOR.recompile_material(material)
    if not ASSETS.save_loaded_asset(material):
        raise RuntimeError(f"Unable to save original bird material {path}")
    return material


def import_gameplay(source, transfer, materials, issue):
    evidence = Path(transfer) / "SourceEvidence"
    ASSETS.make_directory(DESTINATION)
    prefabs = [prefab for prefab in source["prefabs"] if prefab["name"] == "CarriedBag"]
    if len(prefabs) != 1 or len(prefabs[0]["parts"]) != 1:
        raise RuntimeError("Missing a unique CarriedBag prefab in the Street manifest")
    window_emitters = evidence / "WindowEmitters.json"
    if window_emitters.is_file():
        target_directory = Path(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_content_dir())) / "Pereulki" / "Data"
        target_directory.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(window_emitters, target_directory / window_emitters.name)
    operations = {
        "audio": lambda: import_audio(evidence),
        "bag": lambda: make_bag_mesh(evidence, materials.resolve(prefabs[0]["parts"][0]["materials"][0])),
        "outline": make_outline,
        "bird": make_bird_material,
    }
    done = []
    for kind, action in operations.items():
        try:
            action()
            done.append(kind)
        except Exception as error:
            issue("error", f"gameplay_{kind}", error)
    return done


def main():
    project = Path(os.environ.get("PEREULKI_ROOT", Path(__file__).resolve().parents[2]))
    transfer = Path(os.environ.get("PEREULKI_TRANSFER", project / "Transfer"))
    assets = MaterialImporter(os.environ.get("PEREULKI_UNITY_SOURCE", ""), transfer_root=transfer)
    with (transfer / "Data" / "street.json").open(encoding="utf-8-sig") as file:
        source = json.load(file)
    done = import_gameplay(source, transfer, assets, lambda level, code, message: unreal.log_error(f"{code}: {message}"))
    unreal.log(f"GAMEPLAY_ASSET_GROUPS_IMPORTED {done}")
    if len(done) != 4:
        raise RuntimeError(f"Gameplay asset groups imported: {done}")


if __name__ == "__main__":
    main()


