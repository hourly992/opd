"""Apply and verify map-wide curb snow on the existing Street level."""

from collections import Counter
import gzip
from hashlib import sha256
import json
from math import dist
import os
from pathlib import Path
import sys
import time

import unreal

sys.path.insert(0, str(Path(__file__).resolve().parent))
from courtyard5 import COURTYARD_SNOWFALL_TAG, emit, hash_manifest, setup, snapshot
from courtyard5_curb_profile import fit
from courtyard5_curb_snow import MATERIAL as PILOT_MATERIAL, STAMP, MESH as PILOT_MESH
from courtyard5_curb_snow import build_mesh as build_pilot_mesh, find_snow as find_pilot, mount as mount_pilot
from street_snow_material import material
from transfer_format import read_json


PATH = "/Game/Pereulki/StreetSnow"
TAG = "Pereulki.StreetSnow.Curb"
FIELDS = {kind: f"{PATH}/M_StreetSnow_{leaf}" for kind, leaf in
          (("lawn", "Lawn"), ("walk", "Pavement"), ("road", "Pavement"))}


def inputs(context):
    folder = context.project / "Transfer" / "StreetSnow"
    survey = read_json(folder / "Survey.json")
    imported = context.project / "Reports" / "StreetImport.json"
    if not imported.is_file():
        imported = context.project / "Saved" / "StreetImport.json"
    lookup = read_json(imported)["actors"]
    actors = {actor.get_name(): actor for actor in context.actors.get_all_level_actors()}
    destinations = {}
    for source, slot, kind, label in survey["slots"]:
        if kind == "curb":
            continue
        match = lookup[source]
        component = actors[match["actor"]].get_component_by_class(unreal.StaticMeshComponent)
        if (not component or "instance" in match or slot >= component.get_num_materials()
                or component.get_material(slot) is None):
            raise RuntimeError(f"Invalid street surface assignment: {label}, {slot}")
        key = f"{match['actor']}/{component.get_name()}:{slot}"
        if key in destinations and destinations[key][2] != kind:
            raise RuntimeError(f"Conflicting snow surface assignment on {key}")
        destinations[key] = component, slot, kind
    if len(destinations) < 600 or not survey["tiles"]:
        raise RuntimeError("The complete Street survey is required")
    return folder, survey, destinations


def tile_label(x, y):
    def axis(position):
        return f"{'m' if position < 0 else 'p'}{abs(position):02}"
    return f"{axis(x)}_{axis(y)}"


def snow_actors(context):
    result = {}
    for actor in context.actors.get_all_level_actors():
        if actor.actor_has_tag(TAG):
            label = actor.get_actor_label()
            if label in result:
                raise RuntimeError(f"Duplicate snow tile {label}")
            result[label] = actor
    return result


def asset_for_tile(context, path, data, stamp, ribbon_material):
    mesh = context.assets.load_asset(path) if context.assets.does_asset_exist(path) else None
    if mesh and context.assets.get_metadata_tag(mesh, STAMP) == stamp:
        return mesh
    dynamic = unreal.new_object(unreal.DynamicMesh)
    vertices = data["points"]
    triangles = data["triangles"]
    buffers = unreal.GeometryScriptSimpleMeshBuffers(
        vertices=[unreal.Vector(*(v * 100 for v in row)) for row in vertices],
        triangles=[unreal.IntVector(*triangle) for triangle in triangles],
    )
    buffers.set_editor_property("normals", [unreal.Vector(*row) for row in data["normals"]])
    buffers.set_editor_property("vertex_colors", [unreal.LinearColor(*row) for row in data["colors"]])
    uv = data.get("uv0")
    if uv is None:
        uv = [(x, y) for x, y, _ in vertices]
    buffers.set_editor_property("uv0", [unreal.Vector2D(*row) for row in uv])
    unreal.GeometryScript_MeshEdits.append_buffers_to_mesh(dynamic, buffers, defer_change_notifications=True)
    if dynamic.get_triangle_count() != len(triangles):
        raise RuntimeError(f"Missing triangles for snow mesh {path}")
    if mesh:
        options = unreal.GeometryScriptCopyMeshToAssetOptions(enable_recompute_tangents=True)
        _, outcome = unreal.GeometryScript_AssetUtils.copy_mesh_to_static_mesh(
            dynamic, mesh, options, unreal.GeometryScriptMeshWriteLOD())
    else:
        options = unreal.GeometryScriptCreateNewStaticMeshAssetOptions(
            enable_recompute_tangents=True, enable_collision=False, enable_nanite=len(triangles) >= 12000)
        mesh, outcome = unreal.GeometryScript_NewAssetUtils.create_new_static_mesh_asset_from_mesh(
            dynamic, path, options)
    if not mesh or outcome != unreal.GeometryScriptOutcomePins.SUCCESS:
        raise RuntimeError(f"Could not build {path}: {outcome}")
    mesh.set_material(0, ribbon_material)
    context.assets.set_metadata_tag(mesh, STAMP, stamp)
    if not context.assets.save_loaded_asset(mesh, False):
        raise RuntimeError(f"Could not save {path}")
    return mesh


def attach_tile(context, existing, label, mesh, location, ribbon_material):
    actor = existing.get(label)
    if not actor:
        actor = context.actors.spawn_actor_from_class(unreal.StaticMeshActor, location, unreal.Rotator())
        actor.set_actor_label(label)
        actor.set_editor_property("tags", [TAG])
        actor.set_folder_path("Зима/Снег вдоль бордюров")
    part = actor.get_component_by_class(unreal.StaticMeshComponent)
    part.modify()
    part.set_static_mesh(mesh)
    part.set_material(0, ribbon_material)
    part.set_collision_profile_name("NoCollision")
    part.set_editor_property("generate_overlap_events", False)
    part.set_editor_property("affect_distance_field_lighting", False)
    part.set_editor_property("can_ever_affect_navigation", False)
    part.set_cast_shadow(False)
    return actor


def validate_bindings(context, baseline, destinations):
    actors, bindings, _ = snapshot(context, omit_tags=(TAG, COURTYARD_SNOWFALL_TAG))
    if hash_manifest(actors) != baseline["actors_sha256"]:
        raise RuntimeError("An original Street actor, transform, mesh or collision changed")
    residual = {key: value for key, value in bindings.items() if key not in destinations}
    if hash_manifest(residual) != baseline["protected_materials_sha256"]:
        raise RuntimeError("A material outside the surveyed Street surfaces changed")
    for key, (_, _, kind) in destinations.items():
        if bindings[key].rsplit(".", 1)[0] != FIELDS[kind]:
            raise RuntimeError(f"Missing {kind} snow on {key}")


def validate_tiles(context, entries):
    actors = snow_actors(context)
    if set(actors) != set(entries):
        raise RuntimeError("The saved Street is missing snow tiles or has unexpected extra tiles")
    for label, expected in entries.items():
        part = actors[label].get_component_by_class(unreal.StaticMeshComponent)
        mesh = part.get_editor_property("static_mesh")
        position = actors[label].get_actor_location()
        if (dist((position.x, position.y, position.z), expected["location"]) > .001
                or mesh is None or mesh.get_path_name() != expected["mesh"]
                or context.assets.get_metadata_tag(mesh, STAMP) != expected["geometry_sha256"]
                or part.get_collision_profile_name() != "NoCollision"
                or part.get_material(0).get_path_name().rsplit(".", 1)[0] != PILOT_MATERIAL):
            raise RuntimeError(f"Invalid saved snow tile {label} at {position}; expected {expected['location']}")


def verify_surface_textures(context):
    material_paths = {PILOT_MATERIAL: {"snow_01", "snow_02"},
                      FIELDS["lawn"]: {"snow_02"}, FIELDS["road"]: {"snow_01"}}
    textures = {}
    for path, expected in material_paths.items():
        asset = context.assets.load_asset(path)
        nodes = unreal.MaterialEditingLibrary.get_material_expressions(asset)
        names = {node.get_editor_property("texture").get_name() for node in nodes
                 if isinstance(node, unreal.MaterialExpressionTextureSampleParameter2D)}
        surface_maps = {f"T_{kind}_{channel}" for kind in expected for channel in ("Color", "NormalDX", "Roughness")}
        if names != surface_maps:
            raise RuntimeError(f"Unexpected snow textures on {path}: {sorted(names)}")
        textures[path] = sorted(names)
    return textures


def apply(context):
    folder, survey, destinations = inputs(context)
    state = context.report_dir / "Applied.json"
    if not find_pilot(context):
        from courtyard5_curb_snow import apply as apply_pilot
        previous = context.report_dir
        context.report_dir = context.project / "Saved" / "Courtyard5CurbSnow"
        context.report_dir.mkdir(exist_ok=True)
        apply_pilot(context, {})
        context.report_dir = previous
    pilot = find_pilot(context)
    actors, bindings, _ = snapshot(context, omit_tags=(TAG, COURTYARD_SNOWFALL_TAG))
    baseline = {
        "original_actors": len(actors),
        "actors_sha256": hash_manifest(actors),
        "protected_materials_sha256": hash_manifest({k: v for k, v in bindings.items() if k not in destinations}),
    }
    if state.is_file():
        previous = read_json(state)
        if any(value != previous[key] for key, value in baseline.items()):
            raise RuntimeError("The saved source of Street has changed since the last snow application")
    ribbon = material(context, PILOT_MATERIAL, "ribbon")
    pavement = material(context, FIELDS["walk"], "pavement")
    layers = {"lawn": material(context, FIELDS["lawn"], "lawn"), "walk": pavement, "road": pavement}
    vertices, triangles, colors, pilot_report = fit(context.project / "Transfer")
    pilot_checksum = sha256(repr((vertices, triangles, colors)).encode()).hexdigest()
    pilot_mesh = build_pilot_mesh(context, vertices, triangles, colors, ribbon, pilot_checksum)
    existing = snow_actors(context)
    context.assets.make_directory(f"{PATH}/Meshes")
    entries = {}
    for i, (x, y) in enumerate(survey["tiles"]):
        with gzip.open(folder / f"{x}_{y}.json.gz", "rb") as source:
            source_bytes = source.read()
        data = json.loads(source_bytes)
        digest = sha256(source_bytes).hexdigest()
        name = tile_label(x, y)
        label = f"Снежные кромки {name}"
        asset = asset_for_tile(context, f"{PATH}/Meshes/SM_StreetSnow_{name}", data, digest, ribbon)
        location = [k * 100 for k in data["origin"]]
        entries[label] = {"mesh": asset.get_path_name(), "geometry_sha256": digest, "location": location}
        if (i + 1) % 24 == 0:
            unreal.log(f"PEREULKI_STREET_SNOW built {i + 1}/{len(survey['tiles'])} tiles")
    for key, (component, slot, kind) in destinations.items():
        if component.get_material(slot).get_path_name() != layers[kind].get_path_name():
            component.modify()
            component.set_material(slot, layers[kind])
    mount_pilot(context, pilot_mesh, ribbon)
    for label, data in entries.items():
        mesh = context.assets.load_asset(data["mesh"])
        attach_tile(context, existing, label, mesh, unreal.Vector(*data["location"]), ribbon)
    for label in existing.keys() - entries.keys():
        if not context.actors.destroy_actor(existing[label]):
            raise RuntimeError(f"Could not remove an obsolete generated snow tile: {label}")
    validate_bindings(context, baseline, destinations)
    validate_tiles(context, entries)
    if not context.levels.save_current_level():
        raise RuntimeError("Could not save the existing Street level")
    summary = {key: value for key, value in survey.items() if key not in ("slots", "tiles")}
    emit(state, {**baseline, **summary, "pilot": {**pilot_report, "mesh_sha256": pilot_checksum,
                                                   "actor": pilot.get_name()}, "tiles": entries,
                 "surface_slots": dict(Counter(kind for _, _, kind in destinations.values())), "status": "applied"})
    unreal.log(f"PEREULKI_STREET_SNOW applied {len(entries)} tiles, {len(destinations)} surface assignments, {state}")


def verify(context):
    _, survey, destinations = inputs(context)
    state = read_json(context.report_dir / "Applied.json")
    if state["source_scene_sha256"] != survey["source_scene_sha256"]:
        raise RuntimeError("The saved snow is from a different source Street map")
    validate_bindings(context, state, destinations)
    validate_tiles(context, state["tiles"])
    pilot = find_pilot(context)
    pilot_part = pilot.get_component_by_class(unreal.StaticMeshComponent) if pilot else None
    mesh = pilot_part.get_editor_property("static_mesh") if pilot_part else None
    if (not mesh or mesh.get_path_name().rsplit(".", 1)[0] != PILOT_MESH
            or context.assets.get_metadata_tag(mesh, STAMP) != state["pilot"]["mesh_sha256"]
            or pilot_part.get_collision_enabled() != unreal.CollisionEnabled.NO_COLLISION):
        raise RuntimeError("The original House 5 snow ribbon is missing")
    from validate_street_navigation import prepare_physics, run
    physics = prepare_physics()
    start = time.perf_counter()
    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    groups = run(world, context.project / "Transfer")
    probes = sum(group["probes"] for group in groups)
    passed = sum(group["passed"] for group in groups)
    if passed != probes or not probes:
        raise RuntimeError(f"Street navigation regression: {passed}/{probes}")
    emit(context.report_dir / "Verified.json",
         {**state, "status": "verified", "navigation_passed": passed, "navigation_probes": probes,
          "navigation_readiness": physics, "navigation_duration_seconds": time.perf_counter() - start,
          "texture_bindings": verify_surface_textures(context)})
    unreal.log(f"PEREULKI_STREET_SNOW verified {len(state['tiles'])} tiles, {passed}/{probes} navigation probes")


def main():
    context = setup()
    context.report_dir = context.project / "Saved" / "StreetSnow"
    context.report_dir.mkdir(parents=True, exist_ok=True)
    if os.getenv("PEREULKI_STREET_SNOW_VERIFY") == "1":
        verify(context)
    else:
        apply(context)


if __name__ == "__main__":
    main()
