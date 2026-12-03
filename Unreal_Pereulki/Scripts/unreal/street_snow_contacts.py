"""Install and verify terrain-fitted snow on the existing Street level."""

from math import dist
import os
from pathlib import Path
import sys

import unreal

sys.path.insert(0, str(Path(__file__).resolve().parent))
from courtyard5 import emit, hash_manifest, setup, snapshot, transform_values
from courtyard5_curb_snow import STAMP
from house5_snow_join_material import clean_snow, original_snow, world_normal
from instanced_materials import ensure_usage
from street_snow import asset_for_tile, snow_actors, tile_label
from street_snow_contacts_geometry import EXPORT, load_gzip
from street_snow_material import ED, Graph, build_surface, combine, node_value
from street_snow_scans import clusters
from transfer_format import read_json


ROOT = "/Game/Pereulki/StreetSnow/Contacts"
TAG = "Pereulki.StreetSnow.ContactTile"
REVISION = "1"
SCAN_LABELS = {"lawn": "SnowPile_lawn", "pavement": "SnowEmbankment_pavement"}


def build_material(context, kind):
    name = {"curb": "M_StreetSnow_CurbJoin", "lawn": "M_StreetSnow_LawnPile",
            "pavement": "M_StreetSnow_RoadBank"}[kind]
    path = f"{ROOT}/{name}"
    asset = context.assets.load_asset(path) if context.assets.does_asset_exist(path) else (
        unreal.AssetToolsHelpers.get_asset_tools().create_asset(name, ROOT, unreal.Material, unreal.MaterialFactoryNew()))
    if not asset:
        raise RuntimeError(f"Unable to create {path}.")
    if context.assets.get_metadata_tag(asset, TAG) == REVISION:
        return asset
    ED.delete_all_material_expressions(asset)
    asset.set_editor_property("blend_mode", unreal.BlendMode.BLEND_OPAQUE)
    asset.set_editor_property("tangent_space_normal", False)
    graph = Graph(asset, defer_outputs=True)
    world = graph.node("WorldPosition",
                       world_position_shader_offset=unreal.WorldPositionIncludedOffsets.WPT_EXCLUDE_ALL_SHADER_OFFSETS)
    vertex = graph.node("VertexColor")
    face = graph.transform(graph.node("Constant3Vector", constant=unreal.LinearColor(0, 0, 1, 1)), "TANGENT", "WORLD")
    if kind == "curb":
        lawn, paving = [build_surface(context, graph, name, world, courtyard_freshness=True)
                        for name in ("lawn", "pavement")]
        color, roughness, detail, specular = [combine(graph, lawn, paving, vertex, i, channels)
                                              for i, channels in enumerate((3, 1, 3, 1))]
        ground = color, roughness, world_normal(graph, face, detail, node_value(graph, .64)), specular
    else:
        ground = original_snow(context, graph, kind, world, face)
    fresh = clean_snow(context, graph, world, face)
    grain_color = graph.custom("Match snow reflectance to the supporting surface", 3, "return Scan * Gain;",
                               Scan=fresh[0], Gain=node_value(graph, {"curb": .97, "lawn": .94, "pavement": .74}[kind]))
    fresh = (grain_color, *fresh[1:])
    fade = graph.custom("Transition to the original surface at the physically buried perimeter", 1,
                        "return saturate(Depth) * Strength;", Depth=(vertex, "B"),
                        Strength=node_value(graph, .52 if kind == "curb" else .85))
    for output, dimension, a, b in zip(("BASE_COLOR", "ROUGHNESS", "NORMAL", "SPECULAR"),
                                       (3, 1, 3, 1), ground, fresh):
        code = "return normalize(lerp(Ground, Snow, Fade));" if output == "NORMAL" else "return lerp(Ground, Snow, Fade);"
        graph.output(graph.custom("Opaque snow contact", dimension, code, Ground=a, Snow=b, Fade=fade), output)
    graph.connect_outputs()
    ensure_usage(asset, unreal.MaterialUsage.MATUSAGE_NANITE)
    ED.recompile_material(asset)
    context.assets.set_metadata_tag(asset, TAG, REVISION)
    if not context.assets.save_loaded_asset(asset, False):
        raise RuntimeError(f"Unable to save {path}.")
    return asset


def component(actor):
    part = actor.get_component_by_class(unreal.StaticMeshComponent)
    if not part:
        raise RuntimeError(f"No snow component on {actor.get_actor_label()}.")
    return part


def protected_state(context, edited):
    actors, bindings, lights = snapshot(context, omit_tag=TAG)
    return {"layout": hash_manifest({k: v for k, v in actors.items() if k not in edited}),
            "bindings": hash_manifest({k: v for k, v in bindings.items() if k.split("/", 1)[0] not in edited}),
            "lighting": hash_manifest(lights), "actor_count": len(actors) - len(edited)}


def original_scans(context):
    current = clusters(context)
    return {kind: component(current[label]) for kind, label in SCAN_LABELS.items()}


def placements(part):
    return [transform_values(part.get_instance_transform(i, world_space=True)) for i in range(part.get_instance_count())]


def same_positions(actual, expected):
    remaining = set(range(len(expected)))
    for point in actual:
        match = next((index for index in remaining if dist(point, expected[index]) < .02), None)
        if match is None:
            return False
        remaining.remove(match)
    return not remaining


def install_mesh(context, existing, label, material, directory, entry, path, shadow):
    data = load_gzip(directory / entry["file"])
    geometry = {key: data[key] for key in ("points", "triangles", "normals", "colors")}
    digest = hash_manifest(geometry)
    mesh = asset_for_tile(context, path, geometry, digest, material)
    xyz = [value * 100. for value in entry["origin"]]
    actor = existing.get(label)
    if not actor:
        actor = context.actors.spawn_actor_from_class(unreal.StaticMeshActor, unreal.Vector(*xyz), unreal.Rotator())
        actor.set_actor_label(label)
        actor.set_editor_property("tags", [TAG])
        actor.set_folder_path("Зима/Снежные стыки")
    position = transform_values(actor.get_actor_transform())
    if any(abs(a - b) > .04 for a, b in zip(position[0], xyz)):
        raise RuntimeError(f"The Street snow tile moved: {label}.")
    part = component(actor)
    part.modify()
    part.set_static_mesh(mesh)
    part.set_material(0, material)
    part.set_collision_profile_name("NoCollision")
    part.set_editor_property("generate_overlap_events", False)
    part.set_editor_property("can_ever_affect_navigation", False)
    part.set_editor_property("affect_distance_field_lighting", False)
    part.set_cast_shadow(shadow)
    return {"asset": mesh.get_path_name(), "material": material.get_path_name(),
            "stamp": digest, "triangles": len(geometry["triangles"]), "transform": position}


def apply(context):
    transfer = context.project / "Transfer"
    directory = transfer / EXPORT
    evidence = read_json(directory / "Manifest.json")
    if evidence["source"] != read_json(transfer / "Data" / "street.json")["sourceSceneSha256"]:
        raise RuntimeError("The snow contacts were built on a different Street map.")

    prior = snow_actors(context)
    new = {actor.get_actor_label(): actor for actor in context.actors.get_all_level_actors()
           if actor.actor_has_tag(TAG)}
    legacy = original_scans(context)
    instances = {kind: placements(part) for kind, part in legacy.items()}
    for kind, items in instances.items():
        wanted = [[value * 100. for value in point] for point in evidence["deposits"][kind]["positions"]]
        if not same_positions((entry[0] for entry in items), wanted):
            raise RuntimeError(f"Cannot reconcile the fitted and existing {kind} snow placements.")
    mapping = {"curbs": {tile_label(*entry["tile"]): entry for entry in evidence["curbs"]},
               "protected": {tile_label(*entry["tile"]): entry for entry in evidence["protected"]}}
    known = {f"Снежные кромки {leaf}" for leaf in mapping["curbs"].keys() | mapping["protected"].keys()}
    edited = sorted(actor.get_name() for label, actor in prior.items() if label in known)
    context.assets.make_directory(ROOT)
    context.assets.make_directory(f"{ROOT}/Curbs")
    context.assets.make_directory(f"{ROOT}/Deposits")
    mats = {kind: build_material(context, kind) for kind in ("curb", *SCAN_LABELS)}
    report = {"protected": protected_state(context, edited), "edited": edited, "meshes": {},
              "original_scans": {kind: hash_manifest(data) for kind, data in instances.items()},
              "legacy_unmatched_tiles": sorted(prior.keys() - known), "counts": evidence["metrics"]}

    for leaf, entry in mapping["protected"].items():
        label = f"Снежные кромки {leaf}"
        asset = component(prior[label]).get_material(0)
        if "M_House5Snow_Approach" not in asset.get_path_name():
            raise RuntimeError(f"The verified House 5 boundary material is missing at {label}.")
        report["meshes"][label] = install_mesh(context, prior, label, asset, directory, entry,
                                               f"{ROOT}/Curbs/SM_House5Boundary_{leaf}", False)
    for i, (leaf, entry) in enumerate(mapping["curbs"].items(), 1):
        label = f"Снежные кромки {leaf}"
        if leaf in mapping["protected"]:
            label = f"Снежные кромки вне двора №5 {leaf}"
        existing = prior if label in prior else new
        report["meshes"][label] = install_mesh(context, existing, label, mats["curb"], directory, entry,
                                               f"{ROOT}/Curbs/SM_StreetSnowContact_{leaf}", False)
        if i % 25 == 0:
            unreal.log(f"PEREULKI_SNOW_CONTACTS curbs {i}/{len(mapping['curbs'])}")

    for kind, deposit in evidence["deposits"].items():
        family = "Lawn" if kind == "lawn" else "Road"
        for i, entry in enumerate(deposit["tiles"], 1):
            leaf = tile_label(*entry["tile"])
            label = f"Снежные основания {family} {leaf}"
            report["meshes"][label] = install_mesh(context, new, label, mats[kind], directory, entry,
                                                   f"{ROOT}/Deposits/SM_{family}SnowContact_{leaf}", True)
            if i % 25 == 0:
                unreal.log(f"PEREULKI_SNOW_CONTACTS {kind} {i}/{len(deposit['tiles'])}")
        legacy[kind].modify()
        legacy[kind].set_visibility(False)
        legacy[kind].set_hidden_in_game(True)
        report["counts"][kind + "_scans"] = len(deposit["positions"])
        report["counts"][kind + "_tiles"] = len(deposit["tiles"])
        report["counts"][kind + "_triangles"] = sum(tile["triangles"] for tile in deposit["tiles"])
        report["counts"][kind + "_peak_adjustment_m"] = deposit["largest_peak_change_m"]
    report["counts"]["curb_tiles"] = len(mapping["curbs"])
    report["counts"]["retained_courtyard_tiles"] = len(mapping["protected"])
    verify(context, report)
    if not context.levels.save_current_level():
        raise RuntimeError("Unable to save the fitted snow on Street.")
    return report


def verify(context, report):
    if protected_state(context, report["edited"]) != report["protected"]:
        raise RuntimeError("Original Street geometry, material bindings or lighting changed.")
    available = {actor.get_actor_label(): actor for actor in context.actors.get_all_level_actors()
                 if actor.actor_has_tag(TAG) or actor.get_actor_label() in report["meshes"]}
    if available.keys() != report["meshes"].keys():
        raise RuntimeError("The saved Street has an unexpected number of snow contact meshes.")
    for label, expected in report["meshes"].items():
        actor = available[label]
        part = component(actor)
        asset = part.get_editor_property("static_mesh")
        material = part.get_material(0)
        if (asset.get_path_name() != expected["asset"] or material.get_path_name() != expected["material"] or
            context.assets.get_metadata_tag(asset, STAMP) != expected["stamp"] or
            material.get_editor_property("blend_mode") != unreal.BlendMode.BLEND_OPAQUE or
            part.get_collision_enabled() != unreal.CollisionEnabled.NO_COLLISION or
            transform_values(actor.get_actor_transform()) != expected["transform"]):
            raise RuntimeError(f"A fitted snow contact did not save correctly: {label}.")
    for kind, part in original_scans(context).items():
        if (hash_manifest(placements(part)) != report["original_scans"][kind] or
            part.get_editor_property("visible") or not part.get_editor_property("hidden_in_game")):
            raise RuntimeError(f"The original {kind} snow scan placement or visibility changed.")


def main():
    context = setup()
    folder = context.project / "Saved" / EXPORT
    folder.mkdir(parents=True, exist_ok=True)
    applied = folder / "Applied.json"
    if os.environ.get("PEREULKI_SNOW_CONTACTS_VERIFY") == "1":
        state = read_json(applied)
        verify(context, state)
        emit(folder / "Verified.json", state)
    else:
        state = apply(context)
        emit(applied, state)
    unreal.log(f"PEREULKI_SNOW_CONTACTS PASS {state['counts']}")


if __name__ == "__main__":
    main()
