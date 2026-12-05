"""Распространяет зимнюю палитру двора №5 на существующие фасады Street."""

from collections import Counter
import os
from pathlib import Path
import sys

import unreal

sys.path.insert(0, str(Path(__file__).resolve().parent))
from courtyard5 import emit, hash_manifest, material_path, setup, snapshot
from courtyard5_facades import EDITOR, source_asset_name
from house5_winter_palette import ROOT as REFERENCE, SOURCE_TAG, TEXTURE_TAG
from house5_winter_palette import bind_variant, import_color, preserved_material, scene_fingerprints, variant_path
from prepare_street_facades import PROFILES
from transfer_format import read_json
from unity_material_specs import texture_roles


ROOT = "/Game/Pereulki/StreetFacadePalette"
AUDIT = "StreetFacadePalette"
BACKGROUND = "Фоновые здания · проёмы, откосы и закрытые створки"
PILOT_HOUSE = "Дом №5 · подробная модель по фотографиям"
FINISHES = {
    "RedBrick": "RedBrick", "CreamBrick": "LightMasonry", "DarkPlinth": "Plinth",
    "TurquoisePlinth": "MutedGreenPlinth", "PhotoCourtPlinthGrey": "Plinth",
    "Court7JambStone": "JambStone", "Brick0": "RedBrick", "Brick1": "BackgroundMasonry",
    "Brick2": "BackgroundMasonry", "Foundation": "Plinth",
}


def find_slots(context, manifest):
    transfer = context.project / "Transfer"
    scene = read_json(transfer / "Data" / "street.json")
    original_meshes = {mesh["id"]: mesh for mesh in scene["meshes"]}
    original_materials = {row["id"]: row for row in read_json(transfer / "Data" / "materials.json")["materials"]}
    report = context.project / "Reports" / "StreetImport.json"
    if not report.is_file():
        report = context.project / "Saved" / "StreetImport.json"
    placements = read_json(report)["actors"]
    actors = {str(actor.get_name()): actor for actor in context.actors.get_all_level_actors()}
    slots, preserved, houses = {}, {}, {PILOT_HOUSE}
    for row in scene["instances"]:
        if not (row["active"] and row["enabled"] and not row["forceRenderingOff"] and row["lodLevel"] <= 0):
            continue
        path = row["path"].split("/")
        house = next((name for name in path if name.startswith("Building_") or name == BACKGROUND), None)
        if not house and PILOT_HOUSE not in path:
            continue
        if house:
            houses.add(house)
        for i, material_id in enumerate(row["materials"]):
            material = original_materials.get(material_id)
            finish = FINISHES.get(material["name"]) if material else None
            if not finish:
                continue
            submeshes = original_meshes[row["mesh"]]["submeshes"]
            if i >= len(submeshes) or not submeshes[i]["indexCount"]:
                continue
            original_texture = texture_roles(material).get("Base", {}).get("staged_path")
            if not original_texture or original_texture != manifest[finish]["source"]:
                raise RuntimeError(f"Исходная карта цвета не совпала для {row['path']}, слот {i}.")
            placement = placements.get(row["id"])
            actor = actors.get(placement["actor"]) if placement else None
            part = actor.get_component_by_class(unreal.StaticMeshComponent) if actor else None
            if not part or "instance" in placement or i >= part.get_num_materials():
                raise RuntimeError(f"Фасад {row['path']}, слот {i}, отсутствует в сохранённой карте.")
            current = part.get_material(i)
            if not isinstance(current, unreal.MaterialInstanceConstant):
                raise RuntimeError(f"Фасад {row['path']}, слот {i}, не использует экземпляр материала.")
            key = f"{actor.get_name()}/{part.get_name()}:{i}"
            current_path = material_path(current)
            if current_path.startswith(REFERENCE + "/Instances/"):
                preserved[key] = current_path
                continue
            source = current
            if current_path.startswith(ROOT + "/Instances/"):
                original = context.assets.get_metadata_tag(current, SOURCE_TAG)
                source = context.assets.load_asset(original) if original else None
                if not source or current_path.rsplit(".", 1)[0] != variant_path(source, root=ROOT):
                    raise RuntimeError(f"Неверное происхождение материала {current_path}.")
            leaf = source_asset_name(material)
            if material_path(source) != f"/Game/Pereulki/Materials/Unity/{leaf}.{leaf}":
                raise RuntimeError(f"Неожиданный материал на {row['path']}, слот {i}: {material_path(source)}.")
            if key in slots:
                raise RuntimeError(f"Повторное назначение фасада {key}.")
            slots[key] = (house, part, i, source, finish)
    if len(houses) < 20 or not preserved or not slots:
        raise RuntimeError("В исходной описи отсутствует часть фасадов Street.")
    return slots, preserved, houses


def palette(context):
    transfer = context.project / "Transfer"
    approved = transfer / "Courtyard5" / "WinterPalette"
    extra = transfer / AUDIT
    manifest = read_json(approved / "Textures.json")
    new_maps = read_json(extra / "Textures.json")
    if set(new_maps) != set(PROFILES):
        raise RuntimeError("Неполный комплект карт цвета для уличных фасадов.")
    textures = {}
    for family, item in manifest.items():
        path = f"{REFERENCE}/Textures/{Path(item['file']).stem}"
        texture = context.assets.load_asset(path)
        if not isinstance(texture, unreal.Texture2D) or context.assets.get_metadata_tag(texture, TEXTURE_TAG) != item["sha256"]:
            raise RuntimeError(f"Нет проверенной карты цвета двора №5 для {family}.")
        textures[family] = texture
    for family, item in new_maps.items():
        textures[family] = import_color(context, extra / item["file"], item["sha256"], root=ROOT)
    return manifest | new_maps, textures


def verify(context, report):
    actors, bindings, lighting = snapshot(context)
    slots = report["wall_slots"]
    if scene_fingerprints(actors, bindings, lighting, slots) != report["protected"]:
        raise RuntimeError("Изменились геометрия, освещение или материалы вне выбранных фасадов.")
    if any(bindings.get(key) != path for key, path in report["reference_slots"].items()):
        raise RuntimeError("Изменилась эталонная палитра двора №5.")
    assets = {}
    for key, info in slots.items():
        path = info["asset"]
        if bindings.get(key) != path:
            raise RuntimeError(f"Палитра фасада не сохранилась на {key}.")
        if path not in assets:
            instance = context.assets.load_asset(path)
            base = EDITOR.get_material_instance_texture_parameter_value(instance, "Base")
            assets[path] = (material_path(base), hash_manifest(preserved_material(instance)))
        base, fingerprint = assets[path]
        if base != report["textures"][info["finish"]]["asset"] or fingerprint != info["other_channels"]:
            raise RuntimeError(f"На {path} изменились физические параметры или назначена неверная карта цвета.")


def apply(context):
    manifest, textures = palette(context)
    slots, preserved, houses = find_slots(context, manifest)
    actors, bindings, lights = snapshot(context)
    context.assets.make_directory(ROOT + "/Instances")
    report = {"protected": scene_fingerprints(actors, bindings, lights, slots), "houses": sorted(houses),
              "reference_slots": preserved, "counts": dict(Counter(slot[0] for slot in slots.values())),
              "textures": {name: {"asset": material_path(texture), "generated": name in PROFILES}
                           for name, texture in textures.items()}, "wall_slots": {}}
    variants = {}
    for key, (house, part, number, source, finish) in slots.items():
        source_path = material_path(source)
        if source_path not in variants:
            variants[source_path] = bind_variant(context, source, textures[finish], finish, manifest[finish]["chroma"],
                                                 root=ROOT)
        instance = variants[source_path]
        if part.get_material(number) != instance:
            part.modify()
            part.set_material(number, instance)
        report["wall_slots"][key] = {"house": house, "source": source_path, "asset": material_path(instance),
                                     "finish": finish, "other_channels": hash_manifest(preserved_material(source))}
    verify(context, report)
    if not context.levels.save_current_level():
        raise RuntimeError("Не удалось сохранить материалы фасадов карты Street.")
    return report


def main():
    context = setup()
    folder = context.project / "Saved" / AUDIT
    folder.mkdir(exist_ok=True)
    applied = folder / "Applied.json"
    if os.environ.get("PEREULKI_STREET_FACADE_VERIFY") == "1":
        report = read_json(applied)
        verify(context, report)
        report["status"] = "verified"
        emit(folder / "Verified.json", report)
    else:
        report = apply(context)
        report["status"] = "applied"
        emit(applied, report)
    unreal.log(f"PEREULKI_STREET_FACADES PASS groups={len(report['houses'])} "
               f"updated={len(report['wall_slots'])} reference={len(report['reference_slots'])}")


if __name__ == "__main__":
    main()
