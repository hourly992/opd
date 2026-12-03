"""Install and verify the snow joins on the saved House 5 courtyard."""

import gzip
import json
from math import dist
import os
from pathlib import Path
import sys

import unreal

sys.path.insert(0, str(Path(__file__).resolve().parent))
from courtyard5 import emit, hash_manifest, setup, snapshot, transform_values
from courtyard5_curb_profile import ORIGIN
from courtyard5_curb_snow import STAMP, find_snow
from house5_snow_details import generated
from house5_snow_join_geometry import DRIFTS, YARD, drift_bounds
from house5_snow_join_material import FIELD, FOLDER, NAMES, build_materials
from street_snow import FIELDS, asset_for_tile, snow_actors, tile_label
from street_snow_scans import clusters
from transfer_format import read_json


AUDIT = "House5SnowJoin"
TAG = "Pereulki.Courtyard5.SnowJoin"
PILE = "SnowPile_lawn"
FITTED = "Сугроб с непрерывным подножием · двор дома №5"


def static_mesh(actor):
    part = actor.get_component_by_class(unreal.StaticMeshComponent)
    if not part:
        raise RuntimeError(f"No static mesh on {actor.get_actor_label()}")
    return part


def key(actor, part, index):
    return f"{actor.get_name()}/{part.get_name()}:{index}"


def current_material(part, slot):
    value = part.get_material(slot)
    return value.get_path_name().rsplit(".", 1)[0] if value else ""


def near_courtyard(row):
    y, z, x = row["boundsCenter"]
    dy, dz, dx = (value / 2. for value in row["boundsSize"])
    if z - dz > .65:
        return False
    bounds = [(YARD, 3.2), *((drift_bounds(drift), 1.7) for drift in DRIFTS)]
    return any(x + dx > a - margin and x - dx < c + margin and y + dy > b - margin and y - dy < d + margin
               for (a, b, c, d), margin in bounds)


def supporting_surfaces(context, transfer, materials):
    placements = read_json(transfer / "Data/street.json")
    survey = read_json(transfer / "StreetSnow/Survey.json")
    file = context.project / "Reports/StreetImport.json"
    if not file.exists():
        file = context.project / "Saved/StreetImport.json"
    lookup = read_json(file)["actors"]
    nearby = {row["id"] for row in placements["instances"] if near_courtyard(row)}
    by_name = {actor.get_name(): actor for actor in context.actors.get_all_level_actors()}
    changed = {}
    for source, slot, kind, _ in survey["slots"]:
        if source not in nearby or kind == "curb":
            continue
        match = lookup[source]
        actor = by_name[match["actor"]]
        part = static_mesh(actor)
        name = "lawn" if kind == "lawn" else "pavement"
        material = materials[name]
        old = current_material(part, slot)
        if old in (FIELDS[kind], material.get_path_name().rsplit(".", 1)[0]):
            changed[key(actor, part, slot)] = part, slot, material
    if len(changed) < 8:
        raise RuntimeError("The surveyed winter material slots around House 5 are incomplete.")
    return changed


def scan_transforms(part):
    return [transform_values(part.get_instance_transform(i, world_space=True)) for i in range(part.get_instance_count())]


def stable_instances(transforms):
    return hash_manifest(sorted([tuple(round(value, 4) for axis in transform for value in axis)
                                for transform in transforms]))


def protected(context, geometry_changes, assignments):
    original, bindings, lighting = snapshot(context, omit_tag=TAG)
    return {"placements_sha256": hash_manifest({k: v for k, v in original.items() if k not in geometry_changes}),
            "materials_sha256": hash_manifest({k: v for k, v in bindings.items() if k not in assignments}),
            "lights_sha256": hash_manifest(lighting), "protected_actors": len(original) - len(geometry_changes)}


def place(part, mesh, material, shadow):
    part.modify()
    part.set_static_mesh(mesh)
    part.set_material(0, material)
    part.set_collision_profile_name("NoCollision")
    part.set_editor_property("generate_overlap_events", False)
    part.set_editor_property("can_ever_affect_navigation", False)
    part.set_editor_property("affect_distance_field_lighting", False)
    part.set_cast_shadow(shadow)


def build_mesh(context, name, data, material):
    geometry = {key: data[key] for key in ("points", "triangles", "normals", "colors")}
    digest = hash_manifest(geometry)
    return asset_for_tile(context, f"{FOLDER}/SM_{name}", geometry, digest, material), digest


def check(context, report):
    if protected(context, report["geometry_changes"], report["bindings"]) != report["protected"]:
        raise RuntimeError("A protected actor, material assignment or light changed.")
    actors = {actor.get_name(): actor for actor in context.actors.get_all_level_actors()}
    for identifier, expected in report["bindings"].items():
        actor_name, slot = identifier.rsplit("/", 1)[0], int(identifier.rsplit(":", 1)[1])
        part = static_mesh(actors[actor_name])
        if current_material(part, slot) != expected:
            raise RuntimeError(f"Missing unified snow on {identifier}")
    for label, item in report["meshes"].items():
        actor = actors[item["actor"]]
        part = static_mesh(actor)
        mesh = part.get_editor_property("static_mesh")
        if (mesh.get_path_name() != item["asset"] or context.assets.get_metadata_tag(mesh, STAMP) != item["sha256"]
                or part.get_collision_enabled() != unreal.CollisionEnabled.NO_COLLISION
                or transform_values(actor.get_actor_transform()) != item["transform"]):
            raise RuntimeError(f"Invalid visual mesh or collision at {label}")
    part = static_mesh(clusters(context)[PILE])
    if stable_instances(scan_transforms(part)) != report["other_lawn_piles_sha256"]:
        raise RuntimeError("A lawn pile elsewhere on the map was moved.")
    if not context.assets.does_asset_exist(FIELD):
        raise RuntimeError("The House 5 coverage texture was not saved.")
    for name in NAMES.values():
        material = context.assets.load_asset(f"{FOLDER}/{name}")
        if material.get_editor_property("blend_mode") != unreal.BlendMode.BLEND_OPAQUE:
            raise RuntimeError(f"Snow must use opaque geometry: {name}")


def apply(context, folder):
    transfer = context.project / "Transfer"
    with gzip.open(transfer / AUDIT / "Geometry.json.gz", "rt", encoding="utf-8") as file:
        data = json.load(file)
    revision = read_json(transfer / "Data/street.json")["sourceSceneSha256"]
    if data["source_scene_sha256"] != revision:
        raise RuntimeError("The fitted snow was prepared for a different Street layout.")
    materials = build_materials(context, transfer / AUDIT / "House5SnowJoin.png")
    body = materials["body"]
    changes = supporting_surfaces(context, transfer, materials)
    ground_count = len(changes)
    banks = generated(context)
    for drift in DRIFTS:
        actor = banks[drift.name]
        part = static_mesh(actor)
        changes[key(actor, part, 0)] = part, 0, body
    apron = banks["PavedApron"]
    changes[key(apron, static_mesh(apron), 0)] = static_mesh(apron), 0, materials["ribbon"]

    old_pile = clusters(context)[PILE]
    original_piles = static_mesh(old_pile)
    instances = scan_transforms(original_piles)
    xyz = [value * 100 for value in data["placement"]["location"]]
    local_indices = [i for i, transform in enumerate(instances) if dist(xyz, transform[0]) < .02]
    prior = [actor for actor in context.actors.get_all_level_actors() if actor.actor_has_tag(TAG)]
    if len(prior) > 1 or len(local_indices) != (0 if prior else 1):
        raise RuntimeError("The saved Street has an unexpected number of local lawn piles.")
    kept = [transform for i, transform in enumerate(instances) if i not in local_indices]
    pilot = find_snow(context)
    if not pilot or dist(transform_values(pilot.get_actor_transform())[0], [value * 100 for value in ORIGIN]) > .01:
        raise RuntimeError("The surveyed House 5 curb placement is missing.")
    existing_tiles = snow_actors(context)
    tiles = {label: existing_tiles["Снежные кромки " + tile_label(*trim["tile"])]
             for label, trim in data["retained_tiles"].items()}
    for actor in (pilot, *tiles.values()):
        part = static_mesh(actor)
        changes[key(actor, part, 0)] = part, 0, body if actor == pilot else materials["ribbon"]
    allowed = [actor.get_name() for actor in (old_pile, pilot, *tiles.values())]
    report = {"protected": protected(context, allowed, changes), "geometry_changes": allowed,
              "other_lawn_piles": len(kept), "other_lawn_piles_sha256": stable_instances(kept),
              "ridge_runs": data["ridge_runs"], "wall_meshes_preserved": len(DRIFTS),
              "additional_curb_samples": data["additional_curb_samples"],
              "meshes": {}, "bindings": {}, "counts": {"ground_slots": ground_count,
                  "wall_piles": len(DRIFTS), "lawn_piles": 1, "curb_runs": len(data["ridge_runs"])}}

    def install(actor, name, geometry, material, shadow):
        mesh, digest = build_mesh(context, name, geometry, material)
        part = static_mesh(actor)
        place(part, mesh, material, shadow)
        report["bindings"][key(actor, part, 0)] = material.get_path_name().rsplit(".", 1)[0]
        report["meshes"][name] = {"actor": actor.get_name(), "asset": mesh.get_path_name(),
                                  "sha256": digest, "triangles": len(geometry["triangles"]),
                                  "transform": transform_values(actor.get_actor_transform())}

    if prior:
        new_pile = prior[0]
    else:
        new_pile = context.actors.spawn_actor_from_class(unreal.StaticMeshActor,
            unreal.Vector(*(value * 100 for value in data["lawn_pile"]["origin"])), unreal.Rotator())
        new_pile.set_actor_label(FITTED)
        new_pile.set_folder_path("Двор дома №5/Зима/Снежные стыки")
        new_pile.set_editor_property("tags", [TAG])
    install(new_pile, "House5LawnPile", data["lawn_pile"], body, True)
    if local_indices:
        original_piles.modify()
        if not original_piles.remove_instance(local_indices[0]):
            raise RuntimeError("Could not replace the original lawn pile instance.")
    install(pilot, "House5CurbRidge", data["ridge"], body, False)
    for label, actor in tiles.items():
        install(actor, f"RetainedCurb_{tile_label(*data['retained_tiles'][label]['tile'])}",
                data["retained_tiles"][label], materials["ribbon"], False)
    for identifier, (part, slot, material) in changes.items():
        part.modify()
        part.set_material(slot, material)
        report["bindings"][identifier] = material.get_path_name().rsplit(".", 1)[0]
    check(context, report)
    if not context.levels.save_current_level():
        raise RuntimeError("Could not save the snow joins in Street.")
    emit(folder / "Applied.json", report)
    return report


def main():
    context = setup()
    folder = context.project / "Saved" / AUDIT
    folder.mkdir(parents=True, exist_ok=True)
    if os.environ.get("PEREULKI_HOUSE5_JOIN_VERIFY") == "1":
        report = read_json(folder / "Applied.json")
        check(context, report)
        report["status"] = "verified"
        emit(folder / "Verified.json", report)
    else:
        report = apply(context, folder)
    unreal.log(f"PEREULKI_HOUSE5_JOIN PASS {report['counts']}")


if __name__ == "__main__":
    main()
