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
    face = graph.transform(graph.node("Constant3Vector", constant=unreal.LinearColor(0, 0, 1, 1)), "TANGENT", "WORLD")
    bank_mode = graph.scalar("BankMode", 0.0)
    packed_z = graph.scalar("PackedSnowZ", 0.0)
    contact = graph.custom("Переход к утоптанному снегу", 1, """
        return lerp(Rise, smoothstep(0.0, 15.0, Position.z - Ground), UseBank);
    """, Rise=(graph.node("VertexColor"), "R"), Position=world,
        Ground=packed_z, UseBank=bank_mode)
    # Меняем только нижний склон наваленного снега и слегка опускаем острую макушку.
    toe = graph.custom("Пологий склон боковой кучи", 3, """
        float Height = Position.z - Ground;
        float Spread = 1.0 - smoothstep(0.0, 20.0, Height);
        float2 Edge = (Position.xy - Center.xy) * (.19 * Spread);
        float Settling = min(5.5, max(0.0, Height - 25.0) * .22);
        return UseBank * float3(Edge, -1.65 * Spread - Settling);
    """, Position=world, Ground=packed_z, UseBank=bank_mode,
        Center=graph.vector("BankCenter", (0.0, 0.0, 0.0, 1.0)))
    graph.output(toe, "WORLD_POSITION_OFFSET")
    grain_uv = graph.custom("Мелкое зерно Snow 004", 2, """
        float2 p = Position.xy + Position.z * float2(.79, -.58);
        return float2(.91*p.x+.42*p.y, -.42*p.x+.91*p.y) / 39.0;
    """, Position=world)
    grain = graph.tex("Snow004_Grain", textures["Color"], grain_uv, unreal.MaterialSamplerType.SAMPLERTYPE_COLOR)
    projections = (
        ("X", "Position.yz"),
        ("Y", "Position.xz"),
        ("Z", "Position.xy"),
    )
    roles = {"Color": "COLOR", "NormalDX": "NORMAL", "Roughness": "MASKS"}
    maps = {}
    for axis, plane in projections:
        uv = graph.custom("Snow 004 " + axis, 2, f"""
            float2 q = {plane};
            q = float2(.827*q.x-.562*q.y, .562*q.x+.827*q.y);
            q += float2(13*sin(q.y*.021), 11*cos(q.x*.026+q.y*.011));
            return q / 168.0;
        """, Position=world)
        maps[axis] = {role: graph.tex("Snow004_" + role + axis, texture, uv,
                                      getattr(unreal.MaterialSamplerType, "SAMPLERTYPE_" + roles[role]))
                      for role, texture in textures.items()}
    for role, output, channel, width in (
        ("Color", "BASE_COLOR", "RGB", 3), ("Roughness", "ROUGHNESS", "R", 1), ("NormalDX", "NORMAL", "RGB", 3),
    ):
        result = {
            "Color": """float L = dot(Blend, float3(.2126,.7152,.0722));
                        float Detail = lerp(.92, 1.05, smoothstep(.49, .85, Grain));
                        return lerp(L.xxx, Blend, .15) * Detail * lerp(.72, .9, AbovePacked);""",
            "Roughness": "return lerp(.81, .97, saturate(Blend));",
            "NormalDX": """float2 U = float2(.827, .562), V = float2(.562, -.827);
                           float3 Dx = float3(0, dot(X.xy,U), dot(X.xy,V));
                           float3 Dy = float3(dot(Y.xy,U), 0, dot(Y.xy,V));
                           float3 Dz = float3(dot(Z.xy,U), dot(Z.xy,V), 0);
                           float3 D = (Dx*w.x+Dy*w.y+Dz*w.z)/sum;
                           float3 Shaded = normalize(N + .63*(D-N*dot(D,N)));
                           return normalize(lerp(Shaded, float3(0,0,1), .23*UseBank*(1.0-AbovePacked)));""",
        }[role]
        body = """
            float3 N = normalize(Face);
            float3 w = pow(abs(N), 5.0);
            float sum = max(dot(w, float3(1,1,1)), .0001);
            auto_type Blend = (X*w.x + Y*w.y + Z*w.z)/sum;
        """.replace("auto_type", "float" if width == 1 else "float3") + result
        channels = {axis: (roles_by_axis[role], channel) for axis, roles_by_axis in maps.items()}
        if role == "Color":
            channels.update(AbovePacked=contact, Grain=(grain, "R"))
        if role == "NormalDX":
            channels.update(AbovePacked=contact, UseBank=bank_mode)
        graph.output(graph.custom(output, width, body, Face=face, **channels), output)
    graph.output(graph.node("Constant", r=.23), "SPECULAR")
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
    revision = "5:" + ":".join(manifest["maps"][role]["sha256"] for role in roles)
    material = build_material(textures, revision)
    report = {"status": "imported", "counts": {"textures": len(textures)}, "material": material.get_path_name(), "maps": {role: asset.get_path_name() for role, asset in textures.items()}}
    (project / "Saved" / "Snow004-Import.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    unreal.log("PEREULKI_SNOW004_IMPORT PASS Color NormalDX Roughness")


if __name__ == "__main__":
    main()
