"""Fit and save House 5 snow additions on the existing Street map."""

from collections import Counter
from math import dist
import os
from pathlib import Path
import sys

import unreal

sys.path.insert(0, str(Path(__file__).resolve().parent))
from courtyard5 import STREET_SNOW_SCANS_TAG, emit, hash_manifest, setup, snapshot, vector
from courtyard5_curb_snow import MATERIAL, STAMP
from house5_snow_material import TEXTURES as DEPOSIT_TEXTURES, make as make_deposit, used_snow_textures
from house5_snow_transitions import apron_transition
from street_snow import FIELDS, asset_for_tile
from street_snow_material import REVISION_KEY, material as street_snow_material
from transfer_format import read_json


FOLDER = "/Game/Pereulki/Courtyard5/SnowDetails"
TAG = "Pereulki.Courtyard5.SnowDetails"
AUDIT = "House5SnowDetails"


def protected(context):
    actors, bindings, lighting = snapshot(context, omit_tags=(TAG, STREET_SNOW_SCANS_TAG))
    return {"actors": len(actors), "layout": hash_manifest(actors),
            "bindings": hash_manifest(bindings), "lights": hash_manifest(lighting)}


def generated(context):
    result = {}
    for actor in context.actors.get_all_level_actors():
        if actor.actor_has_tag(TAG):
            label = actor.get_actor_label()
            if label in result:
                raise RuntimeError(f"Duplicate snow actor {label}")
            result[label] = actor
    return result


def fit_all(context):
    from house5_snow_banks import build as build_banks
    from house5_snow_ledges import build_ledges

    banks = build_banks(context)
    if len(banks) < 10:
        raise RuntimeError("Fewer than ten designed wall drift profiles")
    chunks, report = build_ledges(context.project / "Transfer")
    roofs_and_ledges = []
    for number, chunk in enumerate(chunks, 1):
        kind = chunk["kind"]
        data = {key: chunk[key] for key in ("points", "triangles", "normals", "colors")}
        roofs_and_ledges.append((f"BuildingSnow_{kind}_{number:02}", chunk["origin"], data,
                                 {"kind": kind, "patches": chunk["patches"]}))
    return [apron_transition(context), *banks, *roofs_and_ledges], report


def mount(context, current, label, position, mesh, snow, shadow):
    actor = current.get(label)
    if actor is None:
        actor = context.actors.spawn_actor_from_class(unreal.StaticMeshActor, position, unreal.Rotator())
        if not actor:
            raise RuntimeError(f"Cannot create {label}")
        actor.set_actor_label(label)
        actor.set_folder_path("Двор дома №5/Зима/Снег у зданий")
        actor.set_editor_property("tags", [TAG])
    elif not actor.set_actor_location(position, False, True):
        if dist(vector(actor.get_actor_location()), vector(position)) > .001:
            raise RuntimeError(f"Cannot position {label}")
    part = actor.get_component_by_class(unreal.StaticMeshComponent)
    part.modify()
    part.set_static_mesh(mesh)
    part.set_material(0, snow)
    part.set_collision_profile_name("NoCollision")
    part.set_editor_property("generate_overlap_events", False)
    part.set_editor_property("can_ever_affect_navigation", False)
    part.set_editor_property("affect_distance_field_lighting", False)
    part.set_cast_shadow(shadow)


def verify(context, result):
    if protected(context) != result["baseline"]:
        raise RuntimeError("Original Street actors, their materials, or lighting actors changed")
    for path in result["deposit_materials"]:
        asset = context.assets.load_asset(path)
        if not asset or used_snow_textures(asset) != sorted(DEPOSIT_TEXTURES.values()):
            raise RuntimeError(f"Unexpected texture source on deposited snow: {path}")
    for path, revision in result["ground_materials"].items():
        asset = context.assets.load_asset(path)
        if not asset or context.assets.get_metadata_tag(asset, REVISION_KEY) != revision:
            raise RuntimeError(f"Unexpected saved ground material revision: {path}")
    actors = generated(context)
    if actors.keys() != result["assets"].keys():
        raise RuntimeError("Saved Street has a different set of new snow actors")
    for label, item in result["assets"].items():
        actor = actors[label]
        part = actor.get_component_by_class(unreal.StaticMeshComponent)
        mesh = part.get_editor_property("static_mesh")
        if (not mesh or mesh.get_path_name() != item["mesh"]
                or context.assets.get_metadata_tag(mesh, STAMP) != item["geometry_sha256"]
                or part.get_material(0).get_path_name() != item["material"]
                or part.get_collision_enabled() != unreal.CollisionEnabled.NO_COLLISION
                or dist(vector(actor.get_actor_location()), item["location_cm"]) > .001):
            raise RuntimeError(f"Invalid saved snow actor {label}")


def apply(context):
    baseline = protected(context)
    layers, ledges = fit_all(context)
    snow = street_snow_material(context, MATERIAL, "ribbon")
    lawn = street_snow_material(context, FIELDS["lawn"], "lawn")
    context.assets.make_directory(FOLDER)
    raised = make_deposit(context, FOLDER, "raised")
    packed = make_deposit(context, FOLDER, "bank")
    current = generated(context)
    placements = {}
    for name, origin, data, details in layers:
        if not name.isascii() or not name.replace("_", "").isalnum() or name in placements:
            raise RuntimeError(f"Invalid or duplicate snow geometry name {name}")
        count = len(data["points"])
        if not count or any(len(data[key]) != count for key in ("normals", "colors")) or not data["triangles"]:
            raise RuntimeError(f"Incomplete snow geometry {name}")
        kind = details.get("kind", "bank")
        material = packed if kind == "bank" else raised if name.startswith("BuildingSnow_") else snow
        digest = hash_manifest([data, material.get_path_name()])
        mesh = asset_for_tile(context, f"{FOLDER}/SM_{name}", data, digest, material)
        location = [value * 100 for value in origin]
        mount(context, current, name, unreal.Vector(*location), mesh, material, kind != "transition")
        placements[name] = {"mesh": mesh.get_path_name(), "geometry_sha256": digest, "kind": kind,
                            "location_cm": location, "material": material.get_path_name(),
                            "triangles": len(data["triangles"]), "details": details}
    for label in current.keys() - placements.keys():
        if not context.actors.destroy_actor(current[label]):
            raise RuntimeError(f"Cannot remove obsolete generated snow actor {label}")
    report = {"baseline": baseline, "assets": placements, "ledges": ledges,
              "deposit_materials": [asset.get_path_name() for asset in (packed, raised)],
              "ground_materials": {asset.get_path_name(): context.assets.get_metadata_tag(asset, REVISION_KEY)
                                   for asset in (lawn, snow)},
              "counts": dict(Counter(item["kind"] for item in placements.values()))}
    verify(context, report)
    if not context.levels.save_current_level():
        raise RuntimeError("Could not save Street")
    return report


def main():
    context = setup()
    directory = context.project / "Saved" / AUDIT
    directory.mkdir(parents=True, exist_ok=True)
    applied = directory / "Applied.json"
    if os.environ.get("PEREULKI_HOUSE5_DETAIL_VERIFY") == "1":
        report = read_json(applied)
        verify(context, report)
        report["status"] = "verified"
        emit(directory / "Verified.json", report)
    else:
        report = apply(context)
        report["status"] = "applied"
        emit(applied, report)
    unreal.log(f"PEREULKI_HOUSE5_SNOW {report['status']}: {report['counts']}")


if __name__ == "__main__":
    main()
