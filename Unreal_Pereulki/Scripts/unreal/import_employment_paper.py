"""Fit the licensed paper OBJ to the signing desk and import its matte surface."""

import math
from pathlib import Path

import unreal


ROOT = Path(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir()))
ART = ROOT / "Art" / "EmploymentPaper"
FOLDER = "/Game/Pereulki/Gameplay"
MODEL = f"{FOLDER}/SM_EmploymentPaper"
MATERIAL = f"{FOLDER}/M_EmploymentPaper"
TEXTURE = f"{FOLDER}/T_EmploymentPaper"
ASSETS = unreal.EditorAssetLibrary
TOOLS = unreal.AssetToolsHelpers.get_asset_tools()


def load_geometry():
    positions, uv, faces = [], [], []
    for line in (ART / "paper.obj").read_text(encoding="utf-8").splitlines():
        fields = line.split()
        if not fields:
            continue
        if fields[0] == "v":
            positions.append(tuple(map(float, fields[1:4])))
        elif fields[0] == "vt":
            uv.append(tuple(map(float, fields[1:3])))
        elif fields[0] == "f":
            faces.append([tuple(int(index) - 1 for index in corner.split("/")[:2])
                          for corner in fields[1:]])

    floor = min(position[1] for position in positions)
    points, texcoords, triangles = [], [], []
    corners = {}
    for face in faces:
        indices = []
        for corner in face:
            if corner not in corners:
                pos_id, uv_id = corner
                u, v = uv[uv_id]
                # The original UVs describe the unbent sheet. Keep the 3D relief,
                # then fit its planar dimensions to A4 and lift two corner tips.
                corner_lift = .27 * ((1 - u) * (1 - v)) ** 6 + .22 * (u * v) ** 6
                height = (positions[pos_id][1] - floor) * 3.8 + corner_lift
                corners[corner] = len(points)
                points.append(((u - .5) * 21.0, (v - .5) * 29.7, height))
                texcoords.append(unreal.Vector2D(u, v))
            indices.append(corners[corner])
        a = indices[0]
        triangles.extend((a, c, b) for b, c in zip(indices[1:], indices[2:]))

    # Accumulate area-weighted upward normals across the original shared corners.
    normals = [[0.0, 0.0, 0.0] for _ in points]
    for a, b, c in triangles:
        x, y, z = (points[c][axis] - points[a][axis] for axis in range(3))
        p, q, r = (points[b][axis] - points[a][axis] for axis in range(3))
        for index in (a, b, c):
            normals[index][0] += y * r - z * q
            normals[index][1] += z * p - x * r
            normals[index][2] += x * q - y * p

    if len(points) != 121 or len(triangles) != 200 or any(n[2] <= 0 for n in normals):
        raise ValueError("The paper must have all 200 source triangles and upward-facing normals.")
    return unreal.GeometryScriptSimpleMeshBuffers(
        vertices=[unreal.Vector(*point) for point in points],
        normals=[unreal.Vector(*(value / math.hypot(*n) for value in n)) for n in normals],
        triangles=[unreal.IntVector(*triangle) for triangle in triangles], uv0=texcoords)


def import_material():
    task = unreal.AssetImportTask()
    task.set_editor_property("filename", str(ART / "Paper001_Color.jpg"))
    task.set_editor_property("destination_path", FOLDER)
    task.set_editor_property("destination_name", "T_EmploymentPaper")
    for flag in ("automated", "replace_existing", "save"):
        task.set_editor_property(flag, True)
    TOOLS.import_asset_tasks([task])
    texture = ASSETS.load_asset(TEXTURE)
    if not isinstance(texture, unreal.Texture2D) or texture.blueprint_get_size_x() != 2048:
        raise RuntimeError("The 2048 px paper surface could not be imported.")
    texture.set_editor_property("lod_group", unreal.TextureGroup.TEXTUREGROUP_UI)
    texture.set_editor_property("mip_gen_settings", unreal.TextureMipGenSettings.TMGS_NO_MIPMAPS)
    texture.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_EDITOR_ICON)
    texture.set_editor_property("never_stream", True)
    ASSETS.set_metadata_tag(texture, "Source", "ambientCG Paper 001 (CC0 1.0)")

    material = ASSETS.load_asset(MATERIAL) if ASSETS.does_asset_exist(MATERIAL) else TOOLS.create_asset(
        "M_EmploymentPaper", FOLDER, unreal.Material, unreal.MaterialFactoryNew())
    material.set_editor_property("two_sided", True)
    editor = unreal.MaterialEditingLibrary
    editor.delete_all_material_expressions(material)
    fibers = editor.create_material_expression(material, unreal.MaterialExpressionTextureSample, -380, -72)
    fibers.set_editor_property("texture", texture)
    matte = editor.create_material_expression(material, unreal.MaterialExpressionConstant, -380, 210)
    matte.set_editor_property("r", .90)
    editor.connect_material_property(fibers, "RGB", unreal.MaterialProperty.MP_BASE_COLOR)
    editor.connect_material_property(matte, "", unreal.MaterialProperty.MP_ROUGHNESS)
    editor.recompile_material(material)
    for asset in (texture, material):
        if not ASSETS.save_loaded_asset(asset, only_if_is_dirty=False):
            raise RuntimeError(f"Unable to save {asset.get_name()}")
    return material


def main():
    buffers = load_geometry()
    dynamic = unreal.new_object(unreal.DynamicMesh)
    unreal.GeometryScript_MeshEdits.append_buffers_to_mesh(dynamic, buffers)
    if dynamic.get_triangle_count() != 200:
        raise RuntimeError("Unreal did not retain all 200 paper triangles.")
    if ASSETS.does_asset_exist(MODEL):
        asset = ASSETS.load_asset(MODEL)
        options = unreal.GeometryScriptCopyMeshToAssetOptions(
            enable_recompute_normals=False, enable_recompute_tangents=True)
        _, result = unreal.GeometryScript_AssetUtils.copy_mesh_to_static_mesh(
            dynamic, asset, options, unreal.GeometryScriptMeshWriteLOD())
    else:
        options = unreal.GeometryScriptCreateNewStaticMeshAssetOptions(
            enable_recompute_normals=False, enable_recompute_tangents=True,
            enable_collision=False, enable_nanite=False)
        asset, result = unreal.GeometryScript_NewAssetUtils.create_new_static_mesh_asset_from_mesh(dynamic, MODEL, options)
    if not asset or result != unreal.GeometryScriptOutcomePins.SUCCESS:
        raise RuntimeError(f"Unable to import the paper mesh: {result}")
    asset.set_editor_property("allow_cpu_access", True)
    asset.set_material(0, import_material())
    ASSETS.set_metadata_tag(asset, "Source", "Paper by Rosanna Faulkner (CC BY 4.0); fitted to A4 for Pereulki.")
    if not ASSETS.save_loaded_asset(asset, only_if_is_dirty=False):
        raise RuntimeError("Unable to save the paper mesh.")
    unreal.log(f"PEREULKI_PAPER_IMPORT PASS: {MODEL}; 200 source triangles, 21 x 29.7 cm")


if __name__ == "__main__":
    main()
