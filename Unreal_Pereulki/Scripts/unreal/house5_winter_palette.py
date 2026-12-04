"""Bind the winter albedo variants to the surveyed walls of the House 5 courtyard."""

from collections import Counter
from dataclasses import dataclass
import os
from pathlib import Path
import sys

import unreal

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "export"))
from courtyard5 import emit, hash_manifest, material_path, setup, snapshot
from courtyard5_facades import EDITOR, ROOT as FACADES_ROOT, source_asset_name
from courtyard5_winter_facades import winter_path
from prepare_house5_winter_palette import MATERIAL_FAMILIES, PROFILES, digest, keep_chroma
from transfer_format import read_json
from unity_material_specs import texture_roles


ROOT = "/Game/Pereulki/Courtyard5/FacadePalette"
SOURCE_TAG = "PereulkiFacadePaletteSource"
TEXTURE_TAG = "PereulkiFacadePaletteTexture"
HOUSES = {
    "Дом №5 · подробная модель по фотографиям": "House5",
    "Building_114788164": "CourtWing164",
    "Building_114788172": "CourtWing172",
    "Building_114788185": "NorthWing185",
}
ENTRY_RETURNS = "1443161200"


@dataclass(frozen=True)
class Wall:
    key: str
    component: unreal.StaticMeshComponent
    slot: int
    house: str
    source: unreal.MaterialInstanceConstant
    profile: str


def variant_path(source, *, root=ROOT):
    return f"{root}/Instances/MI_Cool_{source.get_name()[3:]}"


def find_walls(context, manifest):
    transfer = context.project / "Transfer"
    materials = {row["id"]: row for row in read_json(transfer / "Data" / "materials.json")["materials"]}
    scene = read_json(transfer / "Data" / "street.json")
    import_report = context.project / "Reports" / "StreetImport.json"
    if not import_report.is_file():
        import_report = context.project / "Saved" / "StreetImport.json"
    placements = read_json(import_report)["actors"]
    actors = {str(actor.get_name()): actor for actor in context.actors.get_all_level_actors()}
    walls = []
    for row in scene["instances"]:
        hierarchy = row["path"].split("/")
        house = HOUSES.get(hierarchy[-2]) if len(hierarchy) > 1 else None
        if (not house or not row["active"] or not row["enabled"] or row["forceRenderingOff"]
                or row["lodLevel"] > 0 or row["id"].split("-")[-2] == ENTRY_RETURNS):
            continue
        for slot, material_id in enumerate(row["materials"]):
            record = materials.get(material_id)
            profile = MATERIAL_FAMILIES.get(record["name"]) if record else None
            if not profile:
                continue
            if texture_roles(record)["Base"]["staged_path"] != manifest[profile]["source"]:
                raise RuntimeError(f"Different source texture on {row['path']} slot {slot}")
            placement = placements.get(row["id"])
            actor = actors.get(placement["actor"]) if placement else None
            component = actor.get_component_by_class(unreal.StaticMeshComponent) if actor else None
            current = component.get_material(slot) if component else None
            if not isinstance(current, unreal.MaterialInstanceConstant):
                raise RuntimeError(f"Missing original wall material on {row['path']} slot {slot}")
            leaf = source_asset_name(record)
            authored = f"/Game/Pereulki/Materials/Unity/{leaf}"
            facade_house = "NorthWing5" if house == "NorthWing185" else house
            facade = f"MI_{facade_house}_{leaf[3:]}"
            winter = winter_path(f"{FACADES_ROOT}/Instances/{facade}.{facade}")
            path = material_path(current)
            source = current
            if path.startswith(ROOT + "/Instances/"):
                original = context.assets.get_metadata_tag(current, SOURCE_TAG)
                source = context.assets.load_asset(original) if original else None
                if not source or path.rsplit(".", 1)[0] != variant_path(source):
                    raise RuntimeError(f"Invalid origin on local winter palette instance {path}")
            if material_path(source).rsplit(".", 1)[0] not in {authored, winter}:
                raise RuntimeError(f"Unexpected material on {row['path']} slot {slot}: {path}")
            key = f"{actor.get_name()}/{component.get_name()}:{slot}"
            walls.append(Wall(key, component, slot, house, source, profile))
    counts = Counter(wall.house for wall in walls)
    if counts != {"House5": 5, "CourtWing164": 3, "CourtWing172": 3, "NorthWing185": 3}:
        raise RuntimeError(f"The surveyed courtyard walls no longer match the original Street renderers: {counts}")
    if len({wall.key for wall in walls}) != len(walls):
        raise RuntimeError("Multiple palette assignments target the same material slot")
    return walls


def import_color(context, path, checksum, *, root=ROOT):
    folder = root + "/Textures"
    asset_path = f"{folder}/{path.stem}"
    if digest(path) != checksum:
        raise RuntimeError(f"Invalid palette texture file {path}")
    asset = context.assets.load_asset(asset_path) if context.assets.does_asset_exist(asset_path) else None
    if not asset or context.assets.get_metadata_tag(asset, TEXTURE_TAG) != checksum:
        task = unreal.AssetImportTask()
        task.set_editor_property("filename", str(path))
        task.set_editor_property("destination_path", folder)
        task.set_editor_property("destination_name", path.stem)
        task.set_editor_property("factory", unreal.TextureFactory())
        task.set_editor_property("automated", True)
        task.set_editor_property("replace_existing", True)
        task.set_editor_property("save", False)
        unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
        asset = next((texture for texture in task.get_objects() if isinstance(texture, unreal.Texture2D)), None)
        if not asset or material_path(asset).rsplit(".", 1)[0] != asset_path:
            raise RuntimeError(f"Cannot import local facade color map {asset_path}")
        asset.set_editor_property("srgb", True)
        context.assets.set_metadata_tag(asset, TEXTURE_TAG, checksum)
        if not context.assets.save_loaded_asset(asset, False):
            raise RuntimeError(f"Could not save local facade texture {asset_path}")
    return asset


def vector_parameter(instance, name):
    value = EDITOR.get_material_instance_vector_parameter_value(instance, name)
    return value.r, value.g, value.b, value.a


def finish(source, name, chroma):
    r, g, b, alpha = vector_parameter(source, name)
    return unreal.LinearColor(*keep_chroma((r, g, b), chroma), alpha)


def bind_variant(context, source, texture, profile, chroma, *, root=ROOT):
    target = variant_path(source, root=root)
    instance = (context.assets.load_asset(target) if context.assets.does_asset_exist(target)
                else context.assets.duplicate_asset(material_path(source), target))
    if not isinstance(instance, unreal.MaterialInstanceConstant):
        raise RuntimeError(f"Cannot create local wall finish {target}")
    if material_path(instance.get_editor_property("parent")) != material_path(source.get_editor_property("parent")):
        raise RuntimeError(f"The wall finish inherits from a different master at {target}")
    EDITOR.set_material_instance_texture_parameter_value(instance, "Base", texture)
    colors = {"AlbedoMean": finish(source, "AlbedoMean", chroma)}
    if profile != "RedBrick":
        colors["Tint"] = finish(source, "Tint", .54)
    for name, value in colors.items():
        EDITOR.set_material_instance_vector_parameter_value(instance, name, value)
    EDITOR.update_material_instance(instance)
    for name, value in colors.items():
        expected = value.r, value.g, value.b, value.a
        if vector_parameter(instance, name) != expected:
            raise RuntimeError(f"The wall albedo parameter {name} was not saved on {target}")
    context.assets.set_metadata_tag(instance, SOURCE_TAG, material_path(source))
    if not context.assets.save_loaded_asset(instance, False):
        raise RuntimeError(f"Could not save local wall finish {target}")
    return instance


def preserved_material(instance):
    parent = instance.get_editor_property("parent")
    textures = EDITOR.get_texture_parameter_names(parent)
    scalars = EDITOR.get_scalar_parameter_names(parent)
    vectors = EDITOR.get_vector_parameter_names(parent)
    return {
        "parent": material_path(parent),
        "textures": {str(name): material_path(EDITOR.get_material_instance_texture_parameter_value(instance, name))
                     for name in textures if str(name) != "Base"},
        "scalars": {str(name): EDITOR.get_material_instance_scalar_parameter_value(instance, name)
                    for name in scalars},
        "vectors": {str(name): vector_parameter(instance, name)
                    for name in vectors if str(name) not in {"AlbedoMean", "Tint"}},
    }


def scene_fingerprints(actors, bindings, lighting, excluded):
    return {
        "actors": len(actors), "geometry": hash_manifest(actors), "lighting": hash_manifest(lighting),
        "other_material_bindings": hash_manifest({key: value for key, value in bindings.items()
                                                  if key not in excluded}),
    }


def verify(context, report):
    actors, bindings, lighting = snapshot(context)
    walls = report["wall_slots"]
    if scene_fingerprints(actors, bindings, lighting, walls) != report["protected"]:
        raise RuntimeError("A Street actor, light, collider, or unrelated material binding changed")
    for profile, row in report["textures"].items():
        texture = context.assets.load_asset(row["asset"])
        if (not isinstance(texture, unreal.Texture2D) or not texture.get_editor_property("srgb")
                or context.assets.get_metadata_tag(texture, TEXTURE_TAG) != row["sha256"]
                or [texture.blueprint_get_size_x(), texture.blueprint_get_size_y()] != row["size"]):
            raise RuntimeError(f"Invalid saved sRGB albedo for {profile}")
    for key, row in walls.items():
        path = row["asset"]
        if bindings.get(key) != path:
            raise RuntimeError(f"Saved wall slot {key} has a different material")
        instance = context.assets.load_asset(path)
        base = EDITOR.get_material_instance_texture_parameter_value(instance, "Base")
        if (material_path(base) != report["textures"][row["profile"]]["asset"]
                or hash_manifest(preserved_material(instance)) != row["non_color_sha256"]):
            raise RuntimeError(f"Incorrect saved albedo or changed physical parameters on {path}")


def apply(context):
    palette = context.project / "Transfer" / "Courtyard5" / "WinterPalette"
    manifest = read_json(palette / "Textures.json")
    if manifest.keys() != PROFILES.keys():
        raise RuntimeError("Missing or unexpected facade palette textures")
    walls = find_walls(context, manifest)
    actors, bindings, lighting = snapshot(context)
    report = {
        "protected": scene_fingerprints(actors, bindings, lighting, {wall.key for wall in walls}),
        "counts": dict(Counter(wall.house for wall in walls)),
        "textures": {}, "wall_slots": {},
    }
    textures = {}
    for profile, item in manifest.items():
        texture = import_color(context, palette / item["file"], item["sha256"])
        textures[profile] = texture
        report["textures"][profile] = {**item, "asset": material_path(texture),
                                       "size": [texture.blueprint_get_size_x(), texture.blueprint_get_size_y()]}
    instances = {}
    for wall in walls:
        source = material_path(wall.source)
        item = manifest[wall.profile]
        if source not in instances:
            instances[source] = bind_variant(context, wall.source, textures[wall.profile], wall.profile, item["chroma"])
        asset = instances[source]
        report["wall_slots"][wall.key] = {"asset": material_path(asset), "source": source, "profile": wall.profile,
                                         "house": wall.house,
                                         "non_color_sha256": hash_manifest(preserved_material(wall.source))}
    for wall in walls:
        wall.component.modify()
        wall.component.set_material(wall.slot, instances[material_path(wall.source)])
    verify(context, report)
    if not context.levels.save_current_level():
        raise RuntimeError("Could not save the localized wall material assignments in Street")
    return report


def main():
    context = setup()
    directory = context.project / "Saved" / "House5WinterPalette"
    directory.mkdir(parents=True, exist_ok=True)
    applied = directory / "Applied.json"
    if os.environ.get("PEREULKI_HOUSE5_PALETTE_VERIFY") == "1":
        report = read_json(applied)
        verify(context, report)
        report["status"] = "verified"
        emit(directory / "Verified.json", report)
    else:
        report = apply(context)
        report["status"] = "applied"
        emit(applied, report)
    unreal.log(f"PEREULKI_HOUSE5_PALETTE {report['status']}: {report['counts']}")


if __name__ == "__main__":
    main()
