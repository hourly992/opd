"""Add GPU-animated snowfall and overcast daylight to existing Street."""

import os
from pathlib import Path
from random import Random
import sys

import unreal

sys.path.insert(0, str(Path(__file__).resolve().parent))
from courtyard5 import COURTYARD_SNOWFALL_TAG, emit, hash_manifest, setup, snapshot
import courtyard5_winter_sky as sky
from import_materials import Graph
from transfer_format import read_json


FOLDER = "/Game/Pereulki/Courtyard5/Winter/Snowfall"
MATERIAL = FOLDER + "/M_House5FallingSnow"
MESH = FOLDER + "/SM_House5FallingSnow"
REVISION = "1"
REVISION_TAG = "PereulkiSnowfallGeometry"
ORIGIN = (900., 2100., 0.)
COLUMNS, ROWS, FLAKES_PER_COLUMN = 42, 44, 8
ZONE_PITCH = 190.
HEIGHT = 2280.
LOW = 31.
ANCHOR_SIZE = 4.
CORNERS = ((0., 0.), (1., 0.), (1., 1.), (0., 1.))
EDITOR = unreal.MaterialEditingLibrary


def make_material(context):
    material = context.assets.load_asset(MATERIAL) if context.assets.does_asset_exist(MATERIAL) else None
    if not material:
        material = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
            "M_House5FallingSnow", FOLDER, unreal.Material, unreal.MaterialFactoryNew())
    if not material:
        raise RuntimeError("Could not create the falling snow material")
    for expression in list(EDITOR.get_material_expressions(material)):
        EDITOR.delete_material_expression(material, expression)
    material.set_editor_property("blend_mode", unreal.BlendMode.BLEND_TRANSLUCENT)
    material.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
    material.set_editor_property("two_sided", True)
    material.set_editor_property("use_translucency_vertex_fog", False)
    material.set_editor_property("max_world_position_offset_displacement", HEIGHT + 250.)
    graph = Graph(material, defer_outputs=True)
    seed = graph.node("TextureCoordinate", coordinate_index=1)
    corner = graph.node("TextureCoordinate", coordinate_index=0)
    time = graph.node("Time")
    height = graph.node("Constant", r=HEIGHT)
    eye = graph.node("CameraPositionWS")
    progress = graph.custom("Individual fall speed and loop timing", 1, """
        return frac(Seed.x + Seconds * lerp(43.0, 91.0, Seed.y) / Height);
    """, Seed=seed, Seconds=time, Height=height)
    world = graph.node("WorldPosition",
                       world_position_shader_offset=unreal.WorldPositionIncludedOffsets.WPT_EXCLUDE_ALL_SHADER_OFFSETS)
    motion = graph.custom("3D snowfall with soft sideways drift", 3, """
        float2 uv = Corner * 2 - 1;
        float3 rest = float3(uv.x, 0, uv.y) * AnchorSize;
        float3 origin = World - rest;
        float phase = Seed.y * 43.1 + Seed.x * 19.3;
        float fall = 1 - Progress;
        float3 drift = float3(126 * Progress + sin(Seconds * .74 + phase) * 29,
                              54 * Progress + cos(Seconds * .93 + phase) * 33,
                              Height * (fall - Seed.x));
        float3 toEye = Eye - (origin + drift);
        float3 facing = normalize(toEye + float3(.0001, 0, .0001));
        float3 right = normalize(float3(-facing.y, facing.x, .00003));
        float3 up = normalize(cross(facing, right));
        float radius = lerp(.74, 2.95, pow(Seed.y, 1.65));
        float tilt = sin(Seconds * .93 + phase) * .24;
        float2 shape = float2(uv.x + uv.y * tilt, uv.y * lerp(1.1, 1.50, Seed.y));
        return drift - rest + (right * shape.x + up * shape.y) * radius;
    """, Corner=corner, World=world, Eye=eye, Seed=seed, Progress=progress, Height=height, Seconds=time,
                          AnchorSize=graph.node("Constant", r=ANCHOR_SIZE))
    moved_world = graph.node("WorldPosition")
    opacity = graph.custom("Fine irregular flakes with distance and height fades", 1, """
        float2 p = Corner * 2 - 1;
        float radius = length(p);
        float irregular = .036 * sin(p.x * 8 + Seed.y * 7) * cos(p.y * 7 - Seed.x * 3);
        float flake = (1 - smoothstep(.20, .96, radius + irregular)) * (.58 + .39 * Seed.y);
        float distance = length(World - Eye);
        float visible = smoothstep(160.0, 340.0, distance) * (1 - smoothstep(1730.0, 4780.0, distance));
        float envelope = smoothstep(.018, .105, Progress) * (1 - smoothstep(.902, .987, Progress));
        return flake * visible * envelope;
    """, Corner=corner, Seed=seed, World=moved_world, Eye=eye, Progress=progress)
    emission = graph.custom("Daylight reflected by the flakes", 3, """
        return float3(.984,.993,1.0) * lerp(255,424,Seed.y) * Sky;
    """, Seed=seed, Sky=graph.scalar("SkyBrightness", 1.0))
    graph.output(motion, "WORLD_POSITION_OFFSET")
    graph.output(opacity, "OPACITY")
    graph.output(emission, "EMISSIVE_COLOR")
    graph.connect_outputs()
    EDITOR.recompile_material(material)
    save_asset(context, material)
    return material


def save_asset(context, asset):
    if not context.assets.save_loaded_asset(asset, False):
        raise RuntimeError(f"Failed to save {asset.get_path_name()}")


def make_mesh(context, material):
    asset = context.assets.load_asset(MESH) if context.assets.does_asset_exist(MESH) else None
    if asset and context.assets.get_metadata_tag(asset, REVISION_TAG) == REVISION:
        return asset
    positions = []
    indices = []
    corners = []
    seeds = []
    rng = Random(512091)
    for ix in range(COLUMNS):
        for iy in range(ROWS):
            for _ in range(FLAKES_PER_COLUMN):
                x = (ix - COLUMNS * .5 + rng.random()) * ZONE_PITCH
                y = (iy - ROWS * .5 + rng.random()) * ZONE_PITCH
                phase, variation = rng.random(), rng.random()
                z = LOW + phase * HEIGHT
                n = len(positions)
                indices.extend((unreal.IntVector(n, n + 1, n + 2), unreal.IntVector(n, n + 2, n + 3)))
                for u, v in CORNERS:
                    positions.append(unreal.Vector(x + (2 * u - 1) * ANCHOR_SIZE, y,
                                                   z + (2 * v - 1) * ANCHOR_SIZE))
                    corners.append(unreal.Vector2D(u, v))
                    seeds.append(unreal.Vector2D(phase, variation))
    buffers = unreal.GeometryScriptSimpleMeshBuffers(vertices=positions, triangles=indices)
    buffers.set_editor_property("uv0", corners)
    buffers.set_editor_property("uv1", seeds)
    dynamic = unreal.new_object(unreal.DynamicMesh)
    unreal.GeometryScript_MeshEdits.append_buffers_to_mesh(dynamic, buffers, defer_change_notifications=True)
    if dynamic.get_triangle_count() != len(indices):
        raise RuntimeError("Falling snow mesh has incomplete billboards")
    if asset:
        options = unreal.GeometryScriptCopyMeshToAssetOptions(enable_recompute_tangents=True)
        _, result = unreal.GeometryScript_AssetUtils.copy_mesh_to_static_mesh(
            dynamic, asset, options, unreal.GeometryScriptMeshWriteLOD())
    else:
        options = unreal.GeometryScriptCreateNewStaticMeshAssetOptions(
            enable_recompute_tangents=True, enable_collision=False, enable_nanite=False)
        asset, result = unreal.GeometryScript_NewAssetUtils.create_new_static_mesh_asset_from_mesh(
            dynamic, MESH, options)
    if not asset or result != unreal.GeometryScriptOutcomePins.SUCCESS:
        raise RuntimeError(f"Could not create snowfall static mesh: {result}")
    asset.set_material(0, material)
    context.assets.set_metadata_tag(asset, REVISION_TAG, REVISION)
    save_asset(context, asset)
    return asset


def actor_with_tag(context, tag):
    matches = [actor for actor in context.actors.get_all_level_actors() if actor.actor_has_tag(tag)]
    if len(matches) > 1:
        raise RuntimeError(f"More than one actor tagged {tag}")
    return matches[0] if matches else None


def set_editor_day(context):
    light_actors = {
        tag: actor_with_tag(context, "Pereulki." + tag) for tag in ("Sun", "Sky", "Fog")
    }
    if not all(light_actors.values()):
        raise RuntimeError("The original Street lights and fog are required")
    sun = light_actors["Sun"].get_component_by_class(unreal.DirectionalLightComponent)
    skylight = light_actors["Sky"].get_component_by_class(unreal.SkyLightComponent)
    fog = light_actors["Fog"].get_component_by_class(unreal.ExponentialHeightFogComponent)
    for component in (sun, skylight, fog):
        component.modify()
    set_fog(fog)
    sun.set_atmosphere_sun_light(False)
    sun.set_atmosphere_sun_disk_color_scale(unreal.LinearColor(0, 0, 0))
    sun.set_use_temperature(False)
    sun.set_light_color(unreal.LinearColor(.985, .993, 1.), True)
    sun.set_light_source_angle(42.)
    sun.set_intensity(320.)
    skylight.set_intensity(3.38)


def set_fog(fog):
    fog.set_fog_density(.151)
    fog.set_fog_height_falloff(.24)
    fog.set_editor_property("fog_inscattering_luminance", unreal.LinearColor(.58, .60, .61))
    fog.set_start_distance(1900.)
    fog.set_fog_max_opacity(.83)
    fog.set_volumetric_fog(True)
    fog.set_volumetric_fog_start_distance(1650.)
    fog.set_volumetric_fog_near_fade_in_distance(2600.)
    fog.set_volumetric_fog_extinction_scale(1.60)
    fog.set_volumetric_fog_scattering_distribution(.22)


def mount(context, mesh, material):
    actor = actor_with_tag(context, COURTYARD_SNOWFALL_TAG)
    if not actor:
        actor = context.actors.spawn_actor_from_class(unreal.StaticMeshActor, unreal.Vector(*ORIGIN), unreal.Rotator())
        if not actor:
            raise RuntimeError("Could not place the snowfall visual")
        actor.set_actor_label("Снегопад · двор дома №5")
        actor.set_folder_path("Двор дома №5/Зима")
        actor.set_editor_property("tags", [COURTYARD_SNOWFALL_TAG])
    component = actor.get_component_by_class(unreal.StaticMeshComponent)
    component.modify()
    component.set_static_mesh(mesh)
    component.set_material(0, material)
    component.set_collision_profile_name("NoCollision")
    component.set_editor_property("generate_overlap_events", False)
    component.set_editor_property("can_ever_affect_navigation", False)
    component.set_editor_property("affect_distance_field_lighting", False)
    component.set_editor_property("visible_in_reflection_captures", False)
    component.set_editor_property("visible_in_real_time_sky_captures", False)
    component.set_cast_shadow(False)
    return actor


def fingerprint(context):
    actors, material_bindings, _ = snapshot(context, omit_tag=COURTYARD_SNOWFALL_TAG)
    return {"actor_count": len(actors), "actors_sha256": hash_manifest(actors),
            "material_bindings_sha256": hash_manifest(material_bindings)}


def apply(context):
    baseline = fingerprint(context)
    context.assets.make_directory(FOLDER)
    material = make_material(context)
    actor = mount(context, make_mesh(context, material), material)
    sky.apply(context)
    set_editor_day(context)
    if fingerprint(context) != baseline:
        raise RuntimeError("Snowfall changed existing actor placements, meshes, collisions or material bindings")
    if not context.levels.save_current_level():
        raise RuntimeError("Failed to save Street with snowfall")
    return {**baseline, "status": "applied", "snowfall_actor": actor.get_name(),
            "animated_flakes": COLUMNS * ROWS * FLAKES_PER_COLUMN,
            "mesh": MESH, "material": MATERIAL, "sky_material": sky.MATERIAL}


def verify(context):
    state = read_json(context.report_dir / "Applied.json")
    if any(state[k] != v for k, v in fingerprint(context).items()):
        raise RuntimeError("Existing actors or materials differed after reopening Street")
    actor = actor_with_tag(context, COURTYARD_SNOWFALL_TAG)
    if not actor or actor.get_name() != state["snowfall_actor"]:
        raise RuntimeError("Missing saved snowfall actor")
    part = actor.get_component_by_class(unreal.StaticMeshComponent)
    mesh, material = part.get_editor_property("static_mesh"), part.get_material(0)
    if (not mesh or mesh.get_path_name().split(".")[0] != MESH or not material
            or material.get_path_name().split(".")[0] != MATERIAL
            or part.get_collision_enabled() != unreal.CollisionEnabled.NO_COLLISION
            or part.get_editor_property("can_ever_affect_navigation")):
        raise RuntimeError("Bad asset or collision on snowfall actor")
    sun = actor_with_tag(context, "Pereulki.Sun").get_component_by_class(unreal.DirectionalLightComponent)
    fog = actor_with_tag(context, "Pereulki.Fog").get_component_by_class(unreal.ExponentialHeightFogComponent)
    if (sun.get_editor_property("atmosphere_sun_light") or sun.get_editor_property("use_temperature")
            or abs(fog.get_editor_property("start_distance") - 1900.) > .01
            or abs(fog.get_editor_property("volumetric_fog_start_distance") - 1650.) > .01):
        raise RuntimeError("Incorrect saved overcast or fog settings")
    return {**state, "status": "verified", "collision": "NoCollision"}


def main():
    context = setup()
    context.report_dir = context.project / "Saved" / "Courtyard5Snowfall"
    context.report_dir.mkdir(exist_ok=True)
    checking = os.getenv("PEREULKI_SNOWFALL_VERIFY") == "1"
    result = verify(context) if checking else apply(context)
    emit(context.report_dir / ("Verified.json" if checking else "Applied.json"), result)
    unreal.log(f"PEREULKI_SNOWFALL {result['status']} Street, {result['animated_flakes']} animated flakes")


if __name__ == "__main__":
    main()
