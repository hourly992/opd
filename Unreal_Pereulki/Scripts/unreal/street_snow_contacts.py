"""Install and verify terrain-fitted snow on the existing Street level."""

from math import dist
import os
from pathlib import Path
import sys

import unreal

sys.path.insert(0, str(Path(__file__).resolve().parent))
from courtyard5 import emit, hash_manifest, setup, snapshot, transform_values
from courtyard5_curb_snow import STAMP
from house5_snow_join_material import FOLDER as HOUSE5_SNOW, NAMES as HOUSE5_MATERIALS
from house5_snow_join_material import build_materials as house5_snow_materials, clean_snow, original_snow, world_normal
from instanced_materials import ensure_usage
from street_snow import asset_for_tile, snow_actors, tile_label
from street_snow import FIELDS as STREET_SURFACES, inputs as survey_inputs
from street_snow_contacts_geometry import EXPORT, load_gzip
from street_snow_material import ED, Graph, TEXTURE_ROOT, build_surface, combine, node_value
from street_snow_material import material as street_snow_material
from street_snow_scans import clusters
from transfer_format import read_json


ROOT = "/Game/Pereulki/StreetSnow/Contacts"
TAG = "Pereulki.StreetSnow.ContactTile"
MATERIALS = {"curb": ("M_StreetSnow_CurbJoin", "5"), "lawn": ("M_StreetSnow_LawnPile", "5"),
             "pavement": ("M_StreetSnow_RoadBank", "5")}
SCAN_LABELS = {"lawn": "SnowPile_lawn", "pavement": "SnowEmbankment_pavement"}
ROAD_MATERIAL = STREET_SURFACES["road"]
COURTYARD_PAVING = f"{HOUSE5_SNOW}/{HOUSE5_MATERIALS['pavement']}"
OUTPUTS = ("BASE_COLOR", "ROUGHNESS", "NORMAL", "SPECULAR")


def build_material(context, kind):
    name, revision = MATERIALS[kind]
    path = f"{ROOT}/{name}"
    asset = context.assets.load_asset(path) if context.assets.does_asset_exist(path) else (
        unreal.AssetToolsHelpers.get_asset_tools().create_asset(name, ROOT, unreal.Material, unreal.MaterialFactoryNew()))
    if not asset:
        raise RuntimeError(f"Unable to create {path}.")
    if context.assets.get_metadata_tag(asset, TAG) == revision:
        return asset
    for expression in list(ED.get_material_expressions(asset)):
        ED.delete_material_expression(asset, expression)
    asset.set_editor_property("blend_mode", unreal.BlendMode.BLEND_OPAQUE)
    asset.set_editor_property("tangent_space_normal", False)
    graph = Graph(asset, defer_outputs=True)
    world = graph.node("WorldPosition",
                       world_position_shader_offset=unreal.WorldPositionIncludedOffsets.WPT_EXCLUDE_ALL_SHADER_OFFSETS)
    face = graph.transform(graph.node("Constant3Vector", constant=unreal.LinearColor(0, 0, 1, 1)), "TANGENT", "WORLD")
    vertex = graph.node("VertexColor")
    paving_weight = (vertex, "R") if kind == "curb" else node_value(graph, 1.)
    if kind == "lawn":
        ground = original_snow(context, graph, kind, world, face)
    else:
        if kind == "curb":
            lawn, paving = [build_surface(context, graph, name, world, courtyard_freshness=True)
                            for name in ("lawn", "pavement")]
            color, roughness, detail, specular = [combine(graph, lawn, paving, vertex, i, channels)
                                                  for i, channels in enumerate((3, 1, 3, 1))]
        else:
            color, roughness, detail, specular = build_surface(context, graph, "pavement", world)
        # Fade out the stamped relief on the raised snow while keeping the road
        # texture and its scale intact at the foot of the drift.
        relief = graph.custom("Less compacted snow above the road surface", 1,
                              "return smoothstep(.18,.85,Depth)*saturate(Paving);",
                              Depth=(vertex, "B"), Paving=paving_weight)
        color = graph.custom("Snow_01 contrast at the crown", 3,
                             "return lerp(Surface, .54+Surface*.28, Relief*.86);",
                             Surface=color, Relief=relief)
        strength = graph.custom("Keep tread depth on the road", 1, "return .64-.48*Relief;", Relief=relief)
        ground = color, roughness, world_normal(graph, face, detail, strength), specular
    if kind == "pavement":
        # Use the same three maps, world projection and response as the surface under the bank.
        for output, value in zip(OUTPUTS, ground):
            graph.output(value, output)
    else:
        fresh = clean_snow(context, graph, world, face)
        grain_color = graph.custom("Match snow reflectance to the supporting surface", 3, "return Scan * Gain;",
                                   Scan=fresh[0], Gain=node_value(graph, .97 if kind == "curb" else .94))
        fresh = (grain_color, *fresh[1:])
        if kind == "curb":
            fade = graph.custom("Fresh snow only on the lawn side", 1,
                                "return .52 * saturate(Depth) * (1.-saturate(Paving));",
                                Depth=(vertex, "B"), Paving=paving_weight)
        else:
            fade = graph.custom("Transition to the original surface at the physically buried perimeter", 1,
                                "return saturate(Depth) * Strength;", Depth=(vertex, "B"),
                                Strength=node_value(graph, .85))
        for output, dimension, a, b in zip(OUTPUTS, (3, 1, 3, 1), ground, fresh):
            code = "return normalize(lerp(Ground, Snow, Fade));" if output == "NORMAL" else "return lerp(Ground, Snow, Fade);"
            graph.output(graph.custom("Opaque snow contact", dimension, code, Ground=a, Snow=b, Fade=fade), output)
    graph.connect_outputs()
    ensure_usage(asset, unreal.MaterialUsage.MATUSAGE_NANITE)
    ED.recompile_material(asset)
    context.assets.set_metadata_tag(asset, TAG, revision)
    if not context.assets.save_loaded_asset(asset, False):
        raise RuntimeError(f"Unable to save {path}.")
    return asset


def component(actor):
    part = actor.get_component_by_class(unreal.StaticMeshComponent)
    if not part:
        raise RuntimeError(f"No snow component on {actor.get_actor_label()}.")
    return part


def protected_state(context, edited, road_slots):
    actors, bindings, lights = snapshot(context, omit_tag=TAG)
    return {"layout": hash_manifest({k: v for k, v in actors.items() if k not in edited}),
            "bindings": hash_manifest({k: v for k, v in bindings.items()
                                       if k not in road_slots and k.split("/", 1)[0] not in edited}),
            "lighting": hash_manifest(lights), "actor_count": len(actors) - len(edited)}


def road_material_slots(context):
    _, _, surveyed = survey_inputs(context)
    roads = {key: (part, slot) for key, (part, slot, kind) in surveyed.items() if kind == "road"}
    if not roads:
        raise RuntimeError("The Street road material survey is missing.")
    return roads


def use_original_road_snow(context, slots):
    pavement = context.assets.load_asset(ROAD_MATERIAL)
    if not pavement:
        raise RuntimeError("Street is missing the snow_01 road material.")
    replaced = 0
    for key, (part, slot) in slots.items():
        path = part.get_material(slot).get_path_name().rsplit(".", 1)[0]
        if path == ROAD_MATERIAL:
            continue
        if path != COURTYARD_PAVING:
            raise RuntimeError(f"Unexpected road material {path} on {key}.")
        part.modify()
        part.set_material(slot, pavement)
        replaced += 1
    return replaced


def verify_road_snow(context, slots):
    snow_01 = {f"{TEXTURE_ROOT}/Textures/T_snow_01_{name}" for name in ("Color", "NormalDX", "Roughness")}
    paths = (ROAD_MATERIAL, f"{ROOT}/{MATERIALS['pavement'][0]}")
    for path in paths:
        asset = context.assets.load_asset(path)
        if not asset:
            raise RuntimeError(f"Missing snow_01 material {path}.")
        textures = {node.get_editor_property("texture").get_path_name().rsplit(".", 1)[0]
                    for node in ED.get_material_expressions(asset)
                    if isinstance(node, unreal.MaterialExpressionTextureSampleParameter2D)}
        if textures != snow_01:
            raise RuntimeError(f"Unexpected road snow textures on {path}: {sorted(textures)}.")
    for key, (part, slot) in slots.items():
        if part.get_material(slot).get_path_name().rsplit(".", 1)[0] != ROAD_MATERIAL:
            raise RuntimeError(f"Missing snow_01 on the road slot {key}.")
    return {"road_slots": sorted(slots), "materials": list(paths), "textures": sorted(snow_01)}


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
    road_slots = road_material_slots(context)
    protected = protected_state(context, edited, road_slots)
    street_snow_material(context, STREET_SURFACES["lawn"], "lawn")
    street_snow_material(context, ROAD_MATERIAL, "pavement")
    house5_snow_materials(context, transfer / "House5SnowJoin" / "House5SnowJoin.png")
    mats = {kind: build_material(context, kind) for kind in ("curb", *SCAN_LABELS)}
    replaced = use_original_road_snow(context, road_slots)
    report = {"protected": protected, "edited": edited, "meshes": {},
              "original_scans": {kind: hash_manifest(data) for kind, data in instances.items()},
              "legacy_unmatched_tiles": sorted(prior.keys() - known), "counts": evidence["metrics"],
              "road_snow": verify_road_snow(context, road_slots), "replaced_road_slots": replaced}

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
    verify(context, report, road_slots)
    if not context.levels.save_current_level():
        raise RuntimeError("Unable to save the fitted snow on Street.")
    return report


def verify(context, report, road_slots=None):
    if road_slots is None:
        road_slots = road_material_slots(context)
    if protected_state(context, report["edited"], road_slots) != report["protected"]:
        raise RuntimeError("Original Street geometry, material bindings or lighting changed.")
    if verify_road_snow(context, road_slots) != report["road_snow"]:
        raise RuntimeError("The verified Street road bindings changed.")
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
    unreal.log(f"PEREULKI_SNOW_CONTACTS PASS road_slots={len(state['road_snow']['road_slots'])} "
               f"replaced_road_slots={state['replaced_road_slots']} {state['counts']}")


if __name__ == "__main__":
    main()
