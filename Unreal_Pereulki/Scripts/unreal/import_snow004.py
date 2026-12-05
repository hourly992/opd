"""Подключает Snow 004 только к отдельному материалу рыхлого снега и двух куч пробы."""

import hashlib
import json
from pathlib import Path
import sys

import unreal

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "materials"))
from import_materials import Graph


FOLDER = "/Game/Pereulki/Gameplay/SnowTrial"
MATERIAL = "M_Snow004_Loose"
ED = unreal.MaterialEditingLibrary
ASSETS = unreal.get_editor_subsystem(unreal.EditorAssetSubsystem)


def save(asset):
    if not ASSETS.save_loaded_asset(asset, False):
        raise RuntimeError(f"Не удалось сохранить {asset.get_path_name()}.")


def import_map(source, spec, role):
    name = f"T_Snow004_{role}"
    filename = source / f"{name}.png"
    if spec["filename"] != filename.name or spec["entry"] != f"Snow004_8K-JPG_{role}.jpg":
        raise RuntimeError(f"Ожидалась исходная карта Snow 004 для {role}.")
    with filename.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    if checksum != spec["sha256"]:
        raise RuntimeError(f"Проверка контрольной суммы {filename.name} не прошла.")
    path = f"{FOLDER}/{name}"
    texture = ASSETS.load_asset(path) if ASSETS.does_asset_exist(path) else None
    if texture and ASSETS.get_metadata_tag(texture, "Snow004Source") == checksum:
        return texture
    task = unreal.AssetImportTask()
    for key, value in {"filename": str(filename), "destination_name": name,
                       "destination_path": FOLDER, "automated": True,
                       "replace_existing": True}.items():
        task.set_editor_property(key, value)
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
    texture = next((asset for asset in task.get_objects() if isinstance(asset, unreal.Texture2D)), None)
    if not texture or texture.blueprint_get_size_x() != 2048 or texture.blueprint_get_size_y() != 2048:
        raise RuntimeError(f"Не найдена карта 2048×2048 для {role}.")
    texture.set_editor_property("srgb", role == "Color")
    mode = {"Color": "TC_DEFAULT", "NormalDX": "TC_NORMALMAP", "Roughness": "TC_MASKS"}[role]
    texture.set_editor_property("compression_settings", getattr(unreal.TextureCompressionSettings, mode))
    if role == "NormalDX":
        texture.set_editor_property("flip_green_channel", False)
    ASSETS.set_metadata_tag(texture, "Snow004Source", checksum)
    save(texture)
    return texture


def build_material(textures, revision):
    path = f"{FOLDER}/{MATERIAL}"
    material = ASSETS.load_asset(path) if ASSETS.does_asset_exist(path) else None
    if not material:
        material = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
            MATERIAL, FOLDER, unreal.Material, unreal.MaterialFactoryNew())
    if not material:
        raise RuntimeError(f"Не удалось создать {path}.")
    if ASSETS.get_metadata_tag(material, "PereulkiSnow004") == revision:
        return material
    ED.delete_all_material_expressions(material)
    material.set_editor_property("blend_mode", unreal.BlendMode.BLEND_OPAQUE)
    material.set_editor_property("tangent_space_normal", False)
    graph = Graph(material, defer_outputs=True)
    world = graph.node("WorldPosition",
                       world_position_shader_offset=unreal.WorldPositionIncludedOffsets.WPT_EXCLUDE_ALL_SHADER_OFFSETS)
    uv = graph.custom("Единый масштаб снега на дорожке и кучах", 2, "return Position.xy / 104.0;", Position=world)
    face = graph.transform(graph.node("Constant3Vector", constant=unreal.LinearColor(0, 0, 1, 1)), "TANGENT", "WORLD")
    roles = {"Color": "COLOR", "NormalDX": "NORMAL", "Roughness": "MASKS"}
    maps = {role: graph.tex("Snow004_" + role, texture, uv,
                            getattr(unreal.MaterialSamplerType, "SAMPLERTYPE_" + roles[role]))
            for role, texture in textures.items()}
    normal = graph.custom("Микрорельеф Snow 004 в координатах двора", 3, """
        float3 n = normalize(Face);
        float3 u = normalize(abs(n.x) < .95 ? float3(1,0,0)-n*n.x : float3(0,1,0)-n*n.y);
        float3 v = cross(n,u);
        return normalize(n*Snow.z + (Snow.x*u + Snow.y*v)*.57);
    """, Face=face, Snow=(maps["NormalDX"], "RGB"))
    color = graph.custom("Нейтральный цвет свежего Snow 004", 3, """
        float Value = dot(Snow, float3(.2126,.7152,.0722));
        return lerp(Value.xxx, Snow, .18);
    """, Snow=(maps["Color"], "RGB"))
    graph.output(color, "BASE_COLOR")
    graph.output(normal, "NORMAL")
    graph.output((maps["Roughness"], "R"), "ROUGHNESS")
    graph.output(graph.node("Constant", r=.27), "SPECULAR")
    graph.connect_outputs()
    ED.recompile_material(material)
    ASSETS.set_metadata_tag(material, "PereulkiSnow004", revision)
    save(material)
    return material


def main():
    project = Path(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir()))
    source = project / "Transfer" / "SnowTrial" / "Snow004"
    manifest = json.loads((source / "Source.json").read_text(encoding="utf-8"))
    roles = ("Color", "NormalDX", "Roughness")
    if manifest["asset"] != "Snow004" or manifest["size"] != 2048 or set(manifest["maps"]) != set(roles):
        raise RuntimeError("Нужны три карты одного материала ambientCG Snow 004.")
    ASSETS.make_directory(FOLDER)
    textures = {role: import_map(source, manifest["maps"][role], role) for role in roles}
    revision = "2:" + ":".join(manifest["maps"][role]["sha256"] for role in roles)
    material = build_material(textures, revision)
    report = {"status": "imported", "counts": {"textures": len(textures)}, "material": material.get_path_name(), "maps": {role: asset.get_path_name() for role, asset in textures.items()}}
    (project / "Saved" / "Snow004-Import.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    unreal.log("PEREULKI_SNOW004_IMPORT PASS Color NormalDX Roughness")


if __name__ == "__main__":
    main()
