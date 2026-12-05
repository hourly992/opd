"""Import the supplied PBR snow scans and place their instances in the existing map."""

from collections import defaultdict
from hashlib import sha256
from math import dist
import os
from pathlib import Path
import sys

import unreal

sys.path.insert(0, str(Path(__file__).resolve().parent))
from courtyard5 import STREET_SNOW_SCANS_TAG, emit, hash_manifest, setup, snapshot, transform_values
from courtyard5_curb_snow import STAMP
from instanced_materials import ensure_instanced_material, ensure_usage
from street_snow import asset_for_tile
from street_snow_material import ED, Graph, build_surface
from transfer_format import read_json


ROOT = "/Game/Pereulki/StreetSnow/Scans"
AUDIT = "StreetSnowScans"
ASSETS = {"SnowEmbankment": "uhuldcyfa", "SnowPile": "xgxhcjxqx"}
ROLES = {"BaseColor": ("TC_DEFAULT", "COLOR"), "Normal": ("TC_NORMALMAP", "NORMAL"),
         "Roughness": ("TC_MASKS", "MASKS")}
REVISION = "1"
TAG = STREET_SNOW_SCANS_TAG
TOOLS = unreal.AssetToolsHelpers.get_asset_tools()


def save(context, asset):
    if not context.assets.save_loaded_asset(asset, False):
        raise RuntimeError(f"Unable to save {asset.get_path_name()}")


def import_textures(context, directory, name, geometry):
    folder = f"{ROOT}/{name}"
    context.assets.make_directory(folder)
    result = {}
    for role, (compression, _) in ROLES.items():
        file = directory / name / f"{role}.jpg"
        digest = sha256(file.read_bytes()).hexdigest()
        if digest != geometry["sources"][file.name]:
            raise RuntimeError(f"The prepared texture differs from the original {file.name}")
        filename = f"T_{name}_{role}"
        path = f"{folder}/{filename}"
        asset = context.assets.load_asset(path) if context.assets.does_asset_exist(path) else None
        if not asset or context.assets.get_metadata_tag(asset, "PereulkiSnowScan") != digest:
            task = unreal.AssetImportTask()
            task.set_editor_property("filename", str(file))
            task.set_editor_property("destination_name", filename)
            task.set_editor_property("destination_path", folder)
            task.set_editor_property("automated", True)
            task.set_editor_property("replace_existing", bool(asset))
            TOOLS.import_asset_tasks([task])
            asset = next((item for item in task.get_objects() if isinstance(item, unreal.Texture2D)), None)
            if not asset:
                raise RuntimeError(f"Failed to import {file}")
            asset.set_editor_property("compression_settings", getattr(unreal.TextureCompressionSettings, compression))
            asset.set_editor_property("srgb", role == "BaseColor")
            if role == "Normal":
                # The supplied green channel encodes the opposite V direction to the UE tangent frame.
                asset.set_editor_property("flip_green_channel", True)
            context.assets.set_metadata_tag(asset, "PereulkiSnowScan", digest)
            save(context, asset)
        result[role] = asset
    return result


def make_material(context, name, surface, textures):
    folder = f"{ROOT}/{name}"
    suffix = "Lawn" if surface == "lawn" else "Pavement"
    filename = f"M_{name}_{suffix}"
    path = f"{folder}/{filename}"
    asset = context.assets.load_asset(path) if context.assets.does_asset_exist(path) else None
    if asset and context.assets.get_metadata_tag(asset, "PereulkiSnowScanMaterial") == REVISION:
        return asset
    if not asset:
        asset = TOOLS.create_asset(filename, folder, unreal.Material, unreal.MaterialFactoryNew())
    if not asset:
        raise RuntimeError(f"Could not create {path}")
    for expression in ED.get_material_expressions(asset):
        ED.delete_material_expression(asset, expression)
    asset.set_editor_property("tangent_space_normal", False)
    graph = Graph(asset, defer_outputs=True)
    uv = graph.node("TextureCoordinate")
    scan = {role: graph.tex(role, textures[role], uv, getattr(unreal.MaterialSamplerType, "SAMPLERTYPE_" + sampler))
            for role, (_, sampler) in ROLES.items()}
    world = graph.node("WorldPosition",
                       world_position_shader_offset=unreal.WorldPositionIncludedOffsets.WPT_EXCLUDE_ALL_SHADER_OFFSETS)
    color, roughness, detail, _ = build_surface(context, graph, surface, world)
    mask = graph.custom("Feather into the existing snow", 1, "return smoothstep(.015,.81,Height);",
                        Height=(graph.node("VertexColor"), "R"))
    scan_gain = graph.node("Constant", r=.92 if surface == "lawn" else .85)
    base = graph.custom("Blend photographed snow with the ground at the contact", 3,
                        "return lerp(Ground,Snow*Gain,Mask);",
                        Ground=color, Snow=(scan["BaseColor"], "RGB"), Gain=scan_gain, Mask=mask)
    rough = graph.custom("Snow roughness", 1, "return lerp(Ground,clamp(Scan,.62,.97),Mask);",
                         Ground=roughness, Scan=(scan["Roughness"], "R"), Mask=mask)
    flat = graph.node("Constant3Vector", constant=unreal.LinearColor(0, 0, 1, 1))
    world_face = graph.transform(flat, "TANGENT", "WORLD")
    scan_normal = graph.transform((scan["Normal"], "RGB"), "TANGENT", "WORLD")
    normal = graph.custom("Blend both normals in world space", 3, """
        float3 n = normalize(Face);
        float3 ref = abs(n.x)<.95 ? float3(1,0,0) : float3(0,1,0);
        float3 s=normalize(ref-n*dot(n,ref));
        float3 ground=normalize((s*Detail.x+cross(n,s)*Detail.y)*.64+n*Detail.z);
        return normalize(lerp(ground,Scan,Mask));
    """, Face=world_face, Detail=detail, Scan=scan_normal, Mask=mask)
    for output, node in (("BASE_COLOR", base), ("ROUGHNESS", rough), ("NORMAL", normal),
                         ("SPECULAR", graph.node("Constant", r=.26))):
        graph.output(node, output)
    graph.connect_outputs()
    ensure_instanced_material(asset)
    ensure_usage(asset, unreal.MaterialUsage.MATUSAGE_NANITE)
    ED.recompile_material(asset)
    context.assets.set_metadata_tag(asset, "PereulkiSnowScanMaterial", REVISION)
    save(context, asset)
    return asset


def pose(row):
    transform = unreal.Transform()
    transform.translation = unreal.Vector(*(v * 100 for v in row["location"]))
    transform.rotation = unreal.Rotator(yaw=row["yaw"]).quaternion()
    transform.scale3d = unreal.Vector(*row["scale"])
    return transform


def scene_signature(context):
    actors, bindings, lighting = snapshot(context, omit_tag=TAG)
    return {"actors": len(actors), "layout_sha256": hash_manifest(actors),
            "bindings_sha256": hash_manifest(bindings), "lighting_sha256": hash_manifest(lighting)}


def clusters(context):
    result = {}
    for actor in context.actors.get_all_level_actors():
        if actor.actor_has_tag(TAG):
            name = actor.get_actor_label()
            if name in result:
                raise RuntimeError(f"Duplicate snow scan cluster {name}")
            result[name] = actor
    return result


def mount(context, existing, label, mesh, material, transforms):
    actor = existing.get(label)
    if actor is None:
        actor = context.actors.spawn_actor_from_class(unreal.Actor, unreal.Vector(), unreal.Rotator())
        actor.set_actor_label(label)
        actor.set_folder_path("Зима/Снежные сканы")
        actor.set_editor_property("tags", [TAG])
        editor = unreal.get_engine_subsystem(unreal.SubobjectDataSubsystem)
        roots = editor.k2_gather_subobject_data_for_instance(actor)
        params = unreal.AddNewSubobjectParams(parent_handle=roots[0],
                                              new_class=unreal.HierarchicalInstancedStaticMeshComponent)
        handle, reason = editor.add_new_subobject(params)
        if not unreal.SubobjectDataBlueprintFunctionLibrary.is_handle_valid(handle):
            raise RuntimeError(f"Could not create {label}: {reason}")
    component = actor.get_component_by_class(unreal.HierarchicalInstancedStaticMeshComponent)
    if not component:
        raise RuntimeError(f"Missing instance renderer in {label}")
    root = actor.get_editor_property("root_component")
    if root:
        root.set_mobility(unreal.ComponentMobility.STATIC)
    component.modify()
    component.set_mobility(unreal.ComponentMobility.STATIC)
    component.set_static_mesh(mesh)
    component.set_material(0, material)
    component.set_collision_profile_name("NoCollision")
    component.set_editor_property("generate_overlap_events", False)
    component.set_editor_property("can_ever_affect_navigation", False)
    component.set_editor_property("affect_distance_field_lighting", False)
    component.clear_instances()
    component.add_instances(transforms, False, True, False)


def verify(context, report):
    if scene_signature(context) != report["protected_scene"]:
        raise RuntimeError("The original winter actors or materials changed while adding the snow scans")
    installed = clusters(context)
    if installed.keys() != report["clusters"].keys():
        raise RuntimeError("The saved Street has an unexpected set of snowy clusters")
    for label, item in report["clusters"].items():
        part = installed[label].get_component_by_class(unreal.HierarchicalInstancedStaticMeshComponent)
        if not part or part.get_instance_count() != len(item["transforms"]):
            raise RuntimeError(f"Missing instances in {label}")
        mesh = part.get_editor_property("static_mesh")
        if (mesh.get_path_name() != item["mesh"] or context.assets.get_metadata_tag(mesh, STAMP) != item["mesh_sha256"]
                or part.get_material(0).get_path_name() != item["material"]
                or part.get_collision_enabled() != unreal.CollisionEnabled.NO_COLLISION):
            raise RuntimeError(f"Snow scan reference or collision mismatch in {label}")
        for i, expected in enumerate(item["transforms"]):
            transform = part.get_instance_transform(i, world_space=True)
            actual = transform_values(transform)
            if (dist(actual[0], expected[0]) > .015 or dist(actual[2], expected[2]) > .001
                    or abs(sum(x * y for x, y in zip(actual[1], expected[1]))) < .99999):
                raise RuntimeError(f"Instance {i} moved in {label}")


def apply(context, directory):
    layout = read_json(directory / "Placement.json")
    scene = read_json(context.project / "Transfer" / "Data" / "street.json")
    if layout["source_scene_sha256"] != scene["sourceSceneSha256"]:
        raise RuntimeError("The snow scans have been fitted to a different Street transfer")
    baseline = scene_signature(context)
    current = clusters(context)
    report = {"protected_scene": baseline, "layout_sha256": hash_manifest(layout),
              "counts": {"SnowEmbankment": len(layout["embankments"]), "SnowPile": len(layout["piles"])},
              "main_sides": layout["main_sides"], "roads_with_banks": layout["roads_with_banks"], "clusters": {}}
    for name, rows in (("SnowEmbankment", layout["embankments"]), ("SnowPile", layout["piles"])):
        geometry = read_json(directory / name / "Mesh.json")
        if geometry["asset_id"] != ASSETS[name]:
            raise RuntimeError(f"Wrong prepared mesh for {name}")
        textures = import_textures(context, directory, name, geometry)
        groups = defaultdict(list)
        for row in rows:
            groups[row["surface"]].append(pose(row))
        materials = {surface: make_material(context, name, surface, textures) for surface in groups}
        digest = hash_manifest([geometry, list(materials)])
        mesh = asset_for_tile(context, f"{ROOT}/{name}/SM_{name}", geometry, digest, next(iter(materials.values())))
        for surface, transforms in groups.items():
            material = materials[surface]
            label = f"{name}_{surface}"
            mount(context, current, label, mesh, material, transforms)
            report["clusters"][label] = {"mesh": mesh.get_path_name(), "mesh_sha256": digest,
                                         "material": material.get_path_name(), "transforms": list(map(transform_values, transforms))}
    for label in current.keys() - report["clusters"].keys():
        if not context.actors.destroy_actor(current[label]):
            raise RuntimeError(f"Could not remove obsolete snow scan cluster {label}")
    verify(context, report)
    if not context.levels.save_current_level():
        raise RuntimeError("Could not save Street with snow scans")
    return report


def main():
    context = setup()
    reports = context.project / "Saved" / AUDIT
    reports.mkdir(parents=True, exist_ok=True)
    source = context.project / "Transfer" / AUDIT
    if os.environ.get("PEREULKI_SNOW_SCANS_VERIFY") == "1":
        report = read_json(reports / "Applied.json")
        verify(context, report)
        report["status"] = "verified"
        emit(reports / "Verified.json", report)
    else:
        report = apply(context, source)
        report["status"] = "applied"
        emit(reports / "Applied.json", report)
    unreal.log(f"PEREULKI_SNOW_SCANS {report['status']} {report['counts']}")


if __name__ == "__main__":
    main()
