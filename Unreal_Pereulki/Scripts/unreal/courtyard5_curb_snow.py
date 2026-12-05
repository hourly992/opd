"""Build the render-only House 5 curb snow mesh and verify the original Street actors."""

from hashlib import sha256
import json
from math import sqrt
import os
from pathlib import Path
import sys
import traceback

import unreal

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "materials"))
from courtyard5 import emit, hash_manifest, setup, snapshot
from courtyard5_curb_profile import ORIGIN, fit, smooth
from courtyard5_winter_ground import FIELD_COORDS
from courtyard5_winter_supplied import ROOT as SUPPLIED_ROOT, SETTINGS
from import_materials import Graph


PATH = "/Game/Pereulki/Courtyard5/Winter/CurbSnow"
MESH = PATH + "/SM_Courtyard5CurbSnow"
MATERIAL = PATH + "/M_Courtyard5CurbSnow"
TAG = "Pereulki.Courtyard5.CurbSnow"
STAMP = "PereulkiCurbSnowGeometry"
EDITOR = unreal.MaterialEditingLibrary
FACTORY = unreal.AssetToolsHelpers.get_asset_tools()


def original_map(context, name):
    texture = context.assets.load_asset(name)
    if not isinstance(texture, unreal.Texture2D):
        raise RuntimeError(f"Required original winter texture is missing: {name}")
    return texture


def surface_textures(context, graph, kind, world):
    prefix, scale = SETTINGS[kind]
    uv = graph.custom("Original snow tile placement " + prefix, 2, """
        float2 p=World.xy*.01;
        float2 q=float2(dot(p,float2(.918,-.396)),dot(p,float2(.396,.918)));
        float2 warp=float2(sin(p.y*.81+p.x*.32)+cos(p.x*.48),
                           cos(p.x*.77-p.y*.34)+sin(p.y*.53))*.145;
        return (q+warp)/Tile;
    """, World=world, Tile=graph.node("Constant", r=scale))
    root = SUPPLIED_ROOT + "/Textures/T_" + prefix
    albedo = graph.tex(prefix + "_Color", original_map(context, root + "_Color"),
                       uv, unreal.MaterialSamplerType.SAMPLERTYPE_COLOR)
    normal = graph.tex(prefix + "_Normal", original_map(context, root + "_NormalDX"),
                       uv, unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
    rough = graph.tex(prefix + "_Roughness", original_map(context, root + "_Roughness"),
                      uv, unreal.MaterialSamplerType.SAMPLERTYPE_MASKS)
    return (albedo, "RGB"), (normal, "RGB"), (rough, "R")


def build_material(context):
    assets = context.assets
    assets.make_directory(PATH)
    material = assets.load_asset(MATERIAL) if assets.does_asset_exist(MATERIAL) else None
    if not material:
        material = FACTORY.create_asset("M_Courtyard5CurbSnow", PATH, unreal.Material, unreal.MaterialFactoryNew())
    if not material:
        raise RuntimeError("Could not create the curb snow material")
    EDITOR.delete_all_material_expressions(material)
    material.set_editor_property("blend_mode", unreal.BlendMode.BLEND_OPAQUE)
    graph = Graph(material, defer_outputs=True)
    vertex = graph.node("VertexColor")
    world = graph.node("WorldPosition",
                       world_position_shader_offset=unreal.WorldPositionIncludedOffsets.WPT_EXCLUDE_ALL_SHADER_OFFSETS)
    distance = original_map(context, "/Game/Pereulki/Courtyard5/Winter/Ground/T_House5SnowProximity")
    coords = graph.custom("Same plinth and walkway survey as the existing snow", 2, FIELD_COORDS, World=world)
    field = graph.tex("SnowContactField", distance, coords, unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR)
    lawn, lawn_normal, lawn_rough = surface_textures(context, graph, "snow", world)
    path, path_normal, path_rough = surface_textures(context, graph, "asphalt", world)
    color = graph.custom("Match the adjacent snow at each contact", 3, """
        float2 p=World.xy*.01;
        float coarse=.51+.22*sin(dot(p,float2(.96,.61))+sin(p.y*.74))
                         +.18*sin(dot(p,float2(-1.74,2.10))+cos(p.x*.59));
        float border=min(Field.r,Field.g);
        float fringe=1-smoothstep(.018,.44,border+(coarse-.52)*.16);
        float3 grit=float3(.25,.224,.198)*lerp(.71,1.21,saturate(coarse));
        float tonal=lerp(.83,1.11,saturate(coarse));
        float3 lawn=lerp(Lawn*tonal,grit,fringe*.28);
        float3 path=lerp(Path*.73*tonal,grit,fringe*.10)*.86 + float3(.012,.011,.010);
        float detail=.93+.18*frac(sin(dot(floor(p*35),float2(42.31,289.17)))*23517.51);
        return lerp(lerp(lawn,path,Side), grit*detail,saturate(Dirt));
    """, World=world, Field=(field, "RGB"), Lawn=lawn, Path=path, Side=(vertex, "R"), Dirt=(vertex, "B"))
    rough = graph.custom("Matte snow with a compacted foot", 1, """
        return lerp(max(.73,Lawn),max(.75,Path),Side);
    """, Lawn=lawn_rough, Path=path_rough, Side=(vertex, "R"))
    normal = graph.custom("Match the microrelief on both sides of the ribbon", 3, """
        float3 n=lerp(Lawn,Path,Side);
        return normalize(float3(n.xy*.65,n.z));
    """, Lawn=lawn_normal, Path=path_normal, Side=(vertex, "R"))
    specular = graph.custom("Dielectric response of the lawn and sidewalk snow", 1,
                            "return lerp(.29,.23,Side);", Side=(vertex, "R"))
    graph.output(color, "BASE_COLOR")
    graph.output(rough, "ROUGHNESS")
    graph.output(normal, "NORMAL")
    graph.output(specular, "SPECULAR")
    graph.connect_outputs()
    EDITOR.recompile_material(material)
    if not assets.save_loaded_asset(material, False):
        raise RuntimeError("Could not save the curb snow material")
    return material


def smooth_normals(vertices, triangles, channels):
    normals = [[0.0, 0.0, 0.0] for _ in vertices]
    for ia, ib, ic in triangles:
        a, b, c = vertices[ia], vertices[ib], vertices[ic]
        x, y, z = (j - i for i, j in zip(a, c))
        u, v, w = (j - i for i, j in zip(a, b))
        normal = (y * w - v * z, z * u - w * x, x * v - u * y)
        if normal[2] <= 1e-8:
            raise RuntimeError(f"Folded snow corner at {a}")
        for index in (ia, ib, ic):
            for channel, value in enumerate(normal):
                normals[index][channel] += value
    result = []
    for normal, (_, feather, _, _) in zip(normals, channels):
        contact = smooth(0, .90, feather)
        normal[0] *= contact
        normal[1] *= contact
        length = sqrt(sum(value * value for value in normal))
        result.append(unreal.Vector(*(value / length for value in normal)))
    return result


def build_mesh(context, vertices, triangles, channels, material, checksum):
    mesh = context.assets.load_asset(MESH) if context.assets.does_asset_exist(MESH) else None
    if mesh and context.assets.get_metadata_tag(mesh, STAMP) == checksum:
        return mesh
    dynamic = unreal.new_object(unreal.DynamicMesh)
    data = unreal.GeometryScriptSimpleMeshBuffers(
        vertices=[unreal.Vector(*(component * 100 for component in vertex)) for vertex in vertices],
        triangles=[unreal.IntVector(*triangle) for triangle in triangles],
    )
    data.set_editor_property("normals", smooth_normals(vertices, triangles, channels))
    data.set_editor_property("vertex_colors", [unreal.LinearColor(*row) for row in channels])
    data.set_editor_property("uv0", [unreal.Vector2D(x * .25, y * .25) for x, y, _ in vertices])
    unreal.GeometryScript_MeshEdits.append_buffers_to_mesh(dynamic, data, defer_change_notifications=True)
    if dynamic.get_triangle_count() != len(triangles):
        raise RuntimeError("Some curb snow triangles did not survive the conversion")
    if mesh:
        options = unreal.GeometryScriptCopyMeshToAssetOptions(enable_recompute_tangents=True)
        _, outcome = unreal.GeometryScript_AssetUtils.copy_mesh_to_static_mesh(
            dynamic, mesh, options, unreal.GeometryScriptMeshWriteLOD())
    else:
        options = unreal.GeometryScriptCreateNewStaticMeshAssetOptions(
            enable_recompute_tangents=True, enable_collision=False, enable_nanite=False)
        mesh, outcome = unreal.GeometryScript_NewAssetUtils.create_new_static_mesh_asset_from_mesh(
            dynamic, MESH, options)
    if not mesh or outcome != unreal.GeometryScriptOutcomePins.SUCCESS:
        raise RuntimeError(f"Failed to build the curb snow mesh: {outcome}")
    mesh.set_material(0, material)
    context.assets.set_metadata_tag(mesh, STAMP, checksum)
    if not context.assets.save_loaded_asset(mesh, False):
        raise RuntimeError("Could not save the curb snow mesh")
    return mesh


def find_snow(context):
    matches = [actor for actor in context.actors.get_all_level_actors() if actor.actor_has_tag(TAG)]
    if len(matches) > 1:
        raise RuntimeError("The continuous curb snow mesh is duplicated")
    return matches[0] if matches else None


def mount(context, mesh, material):
    actor = find_snow(context)
    if not actor:
        actor = context.actors.spawn_actor_from_class(unreal.StaticMeshActor,
            unreal.Vector(*(value * 100 for value in ORIGIN)), unreal.Rotator())
        actor.set_actor_label("Снежная лента · двор дома №5")
        actor.set_folder_path("Двор дома №5/Зима")
        actor.set_editor_property("tags", [TAG])
    part = actor.get_component_by_class(unreal.StaticMeshComponent)
    part.modify()
    part.set_static_mesh(mesh)
    part.set_material(0, material)
    part.set_collision_profile_name("NoCollision")
    part.set_editor_property("generate_overlap_events", False)
    part.set_editor_property("affect_distance_field_lighting", False)
    part.set_editor_property("can_ever_affect_navigation", False)
    part.set_cast_shadow(False)
    return actor


def apply(context, report):
    before, bindings, _ = snapshot(context)
    existing = find_snow(context)
    if existing:
        before.pop(existing.get_name())
        bindings = {key: value for key, value in bindings.items()
                    if not key.startswith(f"{existing.get_name()}/")}
    vertices, triangles, colors, fit_report = fit(context.project / "Transfer")
    checksum = sha256(repr((vertices, triangles, colors)).encode()).hexdigest()
    material = build_material(context)
    mesh = build_mesh(context, vertices, triangles, colors, material, checksum)
    actor = mount(context, mesh, material)
    after, new_bindings, _ = snapshot(context)
    new_bindings = {key: value for key, value in new_bindings.items() if not key.startswith(f"{actor.get_name()}/")}
    after.pop(actor.get_name())
    if before != after or new_bindings != bindings:
        raise RuntimeError("An existing Street actor or material changed while mounting the snow")
    if not context.levels.save_current_level():
        raise RuntimeError("Unable to save Street")
    report.update(fit_report, status="applied", original_actors=len(before), actors_sha256=hash_manifest(before),
                  bindings_sha256=hash_manifest(bindings), mesh_sha256=checksum, vertices=len(vertices),
                  triangles=len(triangles), actor=actor.get_name())


def verify(context, report):
    prior = json.loads((context.report_dir / "Applied.json").read_text(encoding="utf-8"))
    actor = find_snow(context)
    if actor is None or actor.get_name() != prior["actor"]:
        raise RuntimeError("The saved snow ribbon actor was not found")
    component = actor.get_component_by_class(unreal.StaticMeshComponent)
    mesh = component.get_editor_property("static_mesh")
    material = component.get_material(0)
    if (not mesh or mesh.get_path_name().split(".")[0] != MESH
            or not material or material.get_path_name().split(".")[0] != MATERIAL
            or context.assets.get_metadata_tag(mesh, STAMP) != prior["mesh_sha256"]
            or component.get_collision_enabled() != unreal.CollisionEnabled.NO_COLLISION
            or component.get_editor_property("can_ever_affect_navigation")):
        raise RuntimeError("Snow ribbon mesh, material or collision differs after reload")
    actors, bindings, _ = snapshot(context)
    actors.pop(actor.get_name())
    bindings = {key: value for key, value in bindings.items() if not key.startswith(f"{actor.get_name()}/")}
    if prior["actors_sha256"] != hash_manifest(actors) or prior["bindings_sha256"] != hash_manifest(bindings):
        raise RuntimeError("A retained actor, transform, collision or material changed on Street")
    report.update(prior, status="verified", added_actor_count=1, collision="NoCollision")


def main():
    context = setup()
    context.report_dir = context.project / "Saved" / "Courtyard5CurbSnow"
    context.report_dir.mkdir(parents=True, exist_ok=True)
    checking = os.environ.get("PEREULKI_CURB_SNOW_VERIFY") == "1"
    path = context.report_dir / ("Verified.json" if checking else "Applied.json")
    report = {"status": "in_progress"}
    try:
        (verify if checking else apply)(context, report)
    except Exception:
        report.update(status="error", error=traceback.format_exc())
        raise
    finally:
        emit(path if report["status"] != "error" else path.with_suffix(".error.json"), report)
    unreal.log(f"PEREULKI_CURB_SNOW {report['status']} {path}")


if __name__ == "__main__":
    main()
