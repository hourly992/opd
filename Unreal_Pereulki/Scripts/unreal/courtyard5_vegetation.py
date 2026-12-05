"""Vary the authored courtyard grass and shrubs without moving scenery."""

from hashlib import sha1
import json
from pathlib import Path
import sys

import unreal

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "materials"))
from import_materials import Graph
from instanced_materials import ensure_instanced_material


DESTINATION = "/Game/Pereulki/Courtyard5/Vegetation"
FOCUS_CM = (-4500.0, -4600.0, 6500.0, 4450.0)
VEGETATION_REVISION = "Court5Vegetation1"
EDITOR = unreal.MaterialEditingLibrary
SHRUB_WORDS = (
    "shrub", "bush", "hedge", "hawthorn", "spirea", "rowan", "barberry", "bramble",
    "куст", "изгородь", "боярыш", "спирея", "рябина", "барбарис", "подлесок",
)


def _intersects(center, extent):
    x_min, y_min, x_max, y_max = FOCUS_CM
    return (center.x + extent.x >= x_min and center.x - extent.x <= x_max
            and center.y + extent.y >= y_min and center.y - extent.y <= y_max)


def _source_name(material):
    return material.get_path_name().split(".", 1)[0]


def _target(variant, asset):
    signature = sha1(_source_name(asset).encode("utf-8")).hexdigest()[:10]
    return f"{DESTINATION}/{variant}_{asset.get_name()}_{signature}"


def _input(master, name):
    prop = getattr(unreal.MaterialProperty, "MP_" + name)
    node = EDITOR.get_material_property_input_node(master, prop)
    name = EDITOR.get_material_property_input_node_output_name(master, prop) if node else ""
    return (node, name) if node else None


def _material_zone(graph):
    world = graph.node("WorldPosition",
                       world_position_shader_offset=unreal.WorldPositionIncludedOffsets.WPT_EXCLUDE_ALL_SHADER_OFFSETS)
    world = graph.custom("Courtyard world position in metres", 3, "return Pos.xyz * .01;", Pos=world)
    limits = graph.vector("CourtyardLimitsMetres", tuple(value * .01 for value in FOCUS_CM))
    weight = graph.custom("Keep changes inside house 5 courtyard", 1, """
        float2 distanceIn = min(Position.xy - Limits.xy, Limits.zw - Position.xy);
        return smoothstep(0.0, 4.0, min(distanceIn.x, distanceIn.y));
    """, Position=world, Limits=limits)
    variation = graph.custom("Growth patches on the authored lawn", 1, """
        float2 p = Position.xy;
        float broad = sin(p.x*.89 + sin(p.y*.59)*.72) * .50
                      + cos(p.y*.81 - p.x*.53) * .29;
        float small = sin(dot(p, float2(2.17, 1.53))) * .19;
        return saturate(.50 + broad*.54 + small);
    """, Position=world)
    return weight, variation


def _build_master(assets, source, grass):
    path = _target("M_Grass" if grass else "M_Shrub", source)
    cached = assets.load_asset(path) if assets.does_asset_exist(path) else None
    if cached and assets.get_metadata_tag(cached, VEGETATION_REVISION) == "ready":
        return cached
    if cached:
        raise RuntimeError(f"Existing vegetation parent is missing its completed material marker: {path}")
    base = assets.duplicate_asset(_source_name(source), path)
    if not base:
        raise RuntimeError(f"Unable to duplicate vegetation parent {source.get_path_name()}")

    color = _input(base, "BASE_COLOR")
    subsurface = _input(base, "SUBSURFACE_COLOR")
    wind = _input(base, "WORLD_POSITION_OFFSET")
    if not color or not subsurface or not wind:
        raise RuntimeError(f"Missing authored foliage outputs on {source.get_path_name()}")
    graph = Graph(base, defer_outputs=True)
    weight, patches = _material_zone(graph)
    seed = graph.node("PerInstanceRandom")
    uv = graph.node("TextureCoordinate")
    fresh = graph.vector("CourtyardHealthyGrowth", (0.73, 1.06, 0.61, 1) if grass else (.84, 1.04, .81, 1))
    dry = graph.vector("CourtyardDryGrowth", (1.22, 0.98, 0.65, 1) if grass else (1.13, .99, .70, 1))
    color_strength = graph.scalar("CourtyardColorStrength", .84 if grass else .70)

    def vary(original, description):
        return graph.custom(description, 3, """
            float plant = lerp(.20, .80, PerPlant);
            float blend = smoothstep(.18, .80, lerp(Patches, plant, .49));
            float3 tone = lerp(Healthy.rgb, Dry.rgb, blend);
            float tip = smoothstep(.03, .86, 1.0 - UV.y);
            float shade = lerp(.86, 1.12, tip*.55 + plant*.45);
            return Original.rgb * lerp(1, tone * shade, Courtyard * Strength);
        """, Original=original, Courtyard=weight, PerPlant=seed, Patches=patches, UV=uv,
            Healthy=fresh, Dry=dry, Strength=color_strength)

    graph.output(vary(color, "Autumn color by tuft and growth patch"), "BASE_COLOR")
    graph.output(vary(subsurface, "Keep lit grass and leaf transmission consistent"), "SUBSURFACE_COLOR")
    if grass:
        height_strength = graph.scalar("CourtyardHeightCentimetres", 6.0)
        height = graph.custom("Uneven rooted blade heights in the courtyard", 3, """
            float tip = saturate(1.0-UV.y);
            float tuft = lerp(-.36, .86, PerPlant) + (Patches-.50)*.52;
            return Original + float3(0,0,Courtyard*Height*tip*tip*tuft);
        """, Original=wind, Courtyard=weight, PerPlant=seed, Patches=patches,
            UV=uv, Height=height_strength)
        graph.output(height, "WORLD_POSITION_OFFSET")
    graph.connect_outputs()
    EDITOR.layout_material_expressions(base)
    EDITOR.recompile_material(base)
    assets.set_metadata_tag(base, VEGETATION_REVISION, "ready")
    if not assets.save_loaded_asset(base, False):
        raise RuntimeError(f"Could not save edited foliage parent {path}")
    return base


def _variant(assets, source, grass, masters):
    path = _target("MI_Grass" if grass else "MI_Shrub", source)
    cached = assets.load_asset(path) if assets.does_asset_exist(path) else None
    if cached and assets.get_metadata_tag(cached, VEGETATION_REVISION) == "ready":
        return cached
    parent = source.get_editor_property("parent")
    if not isinstance(parent, unreal.Material):
        raise RuntimeError(f"Expected a direct imported vegetation material parent on {source.get_path_name()}")
    key = parent.get_path_name(), grass
    if key not in masters:
        masters[key] = _build_master(assets, parent, grass)
    derived = cached or assets.duplicate_asset(_source_name(source), path)
    if not derived:
        raise RuntimeError(f"Unable to duplicate vegetation instance {source.get_path_name()}")
    EDITOR.set_material_instance_parent(derived, masters[key])
    EDITOR.update_material_instance(derived)
    ensure_instanced_material(derived)
    assets.set_metadata_tag(derived, VEGETATION_REVISION, "ready")
    if not assets.save_loaded_asset(derived, False):
        raise RuntimeError(f"Could not save edited foliage instance {path}")
    return derived


def apply(context):
    """Apply local variants to the already-open Street map and report the material-only edits."""
    assets = context.assets
    assets.make_directory(DESTINATION)
    masters = {}
    variants = {}
    records = []
    for actor in context.actors.get_all_level_actors():
        if not actor.actor_has_tag("Pereulki.Imported"):
            continue
        center, extent = actor.get_actor_bounds(False)
        if not _intersects(center, extent):
            continue
        label = actor.get_actor_label()
        folder = str(actor.get_folder_path())
        for component in actor.get_components_by_class(unreal.StaticMeshComponent):
            if not component.get_editor_property("static_mesh"):
                continue
            mesh = component.get_editor_property("static_mesh")
            semantic = f"{label} {folder} {mesh.get_name()}".casefold()
            instanced = isinstance(component, unreal.InstancedStaticMeshComponent)
            for slot in range(component.get_num_materials()):
                source = component.get_material(slot)
                if not isinstance(source, unreal.MaterialInstanceConstant):
                    continue
                source_path = source.get_path_name()
                if source_path.startswith(DESTINATION + "/"):
                    records.append({
                        "actor": label, "mesh": mesh.get_name(), "slot": slot,
                        "kind": "grass" if source.get_name().startswith("MI_Grass_") else "shrub",
                        "instanced": instanced,
                        "componentInstances": component.get_instance_count() if instanced else 1,
                        "material": source_path, "alreadyApplied": True,
                    })
                    continue
                if not source_path.startswith("/Game/Pereulki/Materials/Unity/"):
                    continue
                parent = source.get_editor_property("parent")
                if not parent or not parent.get_name().startswith("M_Unity_foliage_"):
                    continue
                foliage = EDITOR.get_material_instance_vector_parameter_value(source, "Foliage")
                grass = foliage.r > .5
                plant_description = f"{semantic} {source.get_name().casefold()}"
                if not grass and not any(word in plant_description for word in SHRUB_WORDS):
                    continue
                key = source_path, grass
                if key not in variants:
                    variants[key] = _variant(assets, source, grass, masters)
                component.modify()
                component.set_material(slot, variants[key])
                records.append({
                    "actor": label, "mesh": mesh.get_name(), "slot": slot,
                    "kind": "grass" if grass else "shrub", "instanced": instanced,
                    "componentInstances": component.get_instance_count() if instanced else 1,
                    "sourceMaterial": source_path, "material": variants[key].get_path_name(),
                })
    if not records:
        raise RuntimeError("House 5 vegetation could not bind any original grass or shrub material slots")
    return {
        "focusCm": FOCUS_CM, "borderFadeCm": 400, "materialSlots": len(records),
        "uniqueVariants": len({row["material"] for row in records}),
        "grassSlots": sum(row["kind"] == "grass" for row in records),
        "shrubSlots": sum(row["kind"] == "shrub" for row in records),
        "transformsChanged": 0, "collisionChanged": False, "addedGeometry": 0,
        "slots": records,
    }


SUBSTRATE_DESTINATION = f"{DESTINATION}/Substrate"
SUBSTRATE_REVISION = "Court5Substrate1"
AUTHORED_TURF_SLOTS = {
    "1934349764": ("Газон -1_-1", "Lawn ground"),
    "304104916": ("Газон 0_-1", "Lawn ground"),
    "489684680": ("Газон -1_0", "Lawn ground"),
    "1121939675": ("Газон 0_0", "Lawn ground"),
}
SUBSTRATE_FIELD = """
float2 p = World.xy * .01;
// Soft elliptical boundaries prevent a visible rectangle across the authored district tiles.
float area = saturate(1-smoothstep(.70,1,length((p-float2(8,13))/float2(35,31))));
if (area <= .0001) return float4(1,1,1,0);
float2 warp = float2(sin(p.y*.96)+cos(p.x*.44), cos(p.x*.82)-sin(p.y*.71))*.24;
float total = 0;
float2 frequency = float2(.59,1.0);
[unroll] for (int layer=0; layer<3; ++layer) {
    float2 samplePoint=(p+warp)*frequency.x;
    float2 cell=floor(samplePoint);
    float2 f=frac(samplePoint);
    f=f*f*(3-2*f);
    float4 h=frac(sin(dot(cell,float2(123.1,317.7))+float4(17,140.1,334.7,457.8))*43758.5453);
    float noise=lerp(lerp(h.x,h.y,f.x),lerp(h.z,h.w,f.x),f.y);
    total+=noise*frequency.y;
    frequency*=float2(4.21,.47);
}
float patch=saturate(total/1.69);
float straw=smoothstep(.44,.67,patch);
float soil=smoothstep(.58,.80,patch);
float damp=(1-smoothstep(.22,.40,patch));
float3 tone=lerp(float3(.78,1.02,.76),float3(1.13,1.015,.65),straw);
tone=lerp(tone,float3(1.04,.78,.53),soil*.77);
tone*=lerp(1,.80,damp*.51);
float rough=.052*straw+.037*soil-.056*damp;
return float4(lerp(1,tone,area),rough*area);
"""


def _turf_mask(graph, source, channels):
    node = graph.node("ComponentMask", **{channel: channel in channels for channel in "rgba"})
    graph.link(source, node, "")
    return node


def _turf_asset(assets, source, masters):
    name = source.get_name()
    path = f"{SUBSTRATE_DESTINATION}/MI_{name.removeprefix('MI_')}"
    if assets.does_asset_exist(path):
        variant = assets.load_asset(path)
        if assets.get_metadata_tag(variant, SUBSTRATE_REVISION) != _source_name(source):
            raise RuntimeError(f"Unverified vegetation substrate asset {path}")
        return variant
    parent = source.get_editor_property("parent")
    if not isinstance(parent, unreal.Material):
        raise RuntimeError(f"Expected an original turf master on {name}")
    parent_path = _source_name(parent)
    if parent_path not in masters:
        key = sha1(parent_path.encode("utf-8")).hexdigest()[:10]
        master_path = f"{SUBSTRATE_DESTINATION}/M_CourtyardTurf_{key}"
        if assets.does_asset_exist(master_path):
            master = assets.load_asset(master_path)
            if assets.get_metadata_tag(master, SUBSTRATE_REVISION) != parent_path:
                raise RuntimeError(f"Unverified substrate parent {master_path}")
        else:
            master = assets.duplicate_asset(parent_path, master_path)
            if not master:
                raise RuntimeError(f"Could not create substrate parent {master_path}")
            color = _input(master, "BASE_COLOR")
            roughness = _input(master, "ROUGHNESS")
            if not color or not roughness:
                raise RuntimeError(f"Incomplete source turf graph {parent_path}")
            graph = Graph(master, defer_outputs=True)
            world = graph.node("WorldPosition",
                               world_position_shader_offset=unreal.WorldPositionIncludedOffsets.WPT_EXCLUDE_ALL_SHADER_OFFSETS)
            field = graph.custom("Local autumn turf and exposed dry patches", 4, SUBSTRATE_FIELD, World=world)
            graph.output(graph.binary("Multiply", color, _turf_mask(graph, field, "rgb")), "BASE_COLOR")
            rough_delta = graph.binary("Add", roughness, _turf_mask(graph, field, "a"))
            bounded_roughness = graph.node("Saturate")
            graph.link(rough_delta, bounded_roughness, "")
            graph.output(bounded_roughness, "ROUGHNESS")
            graph.connect_outputs()
            EDITOR.recompile_material(master)
            assets.set_metadata_tag(master, SUBSTRATE_REVISION, parent_path)
            if not assets.save_loaded_asset(master, False):
                raise RuntimeError(f"Could not save substrate parent {master_path}")
        masters[parent_path] = master
    variant = assets.duplicate_asset(_source_name(source), path)
    if not variant:
        raise RuntimeError(f"Could not create {path}")
    EDITOR.set_material_instance_parent(variant, masters[parent_path])
    EDITOR.update_material_instance(variant)
    assets.set_metadata_tag(variant, SUBSTRATE_REVISION, _source_name(source))
    if not assets.save_loaded_asset(variant, False):
        raise RuntimeError(f"Could not save {path}")
    return variant


def apply_substrate(context):
    """Weather the original turf base around house 5 without touching ground geometry."""
    data = context.project / "Transfer" / "Data"
    scene = json.loads((data / "street.json").read_text(encoding="utf-8-sig"))
    material_specs = json.loads((data / "materials.json").read_text(encoding="utf-8-sig"))
    material_names = {row["id"]: row["name"] for row in material_specs["materials"]}
    source_meshes = {mesh["id"]: mesh for mesh in scene["meshes"]}
    report_path = context.project / "Reports" / "StreetImport.json"
    if not report_path.is_file():
        report_path = context.project / "Saved" / "StreetImport.json"
    report = json.loads(report_path.read_text(encoding="utf-8-sig"))["actors"]
    actors = {str(actor.get_name()): actor for actor in context.actors.get_all_level_actors()}
    targets = {}
    for row in scene["instances"]:
        identity = row["id"].rsplit("-", 2)[1]
        match = AUTHORED_TURF_SLOTS.get(identity)
        if not match:
            continue
        label, name = match
        if row["name"] != label or not row["active"] or not row["enabled"] or row["lodLevel"] > 0:
            raise RuntimeError(f"Unexpected original lawn identity {label}")
        submeshes = source_meshes[row["mesh"]]["submeshes"]
        slots = [slot for slot, material in enumerate(row["materials"])
                 if material_names.get(material) == name and slot < len(submeshes) and submeshes[slot]["indexCount"]]
        location = report.get(row["id"])
        if len(slots) != 1 or not location or "instance" in location:
            raise RuntimeError(f"Expected one noninstanced turf slot on {label}")
        component = actors[location["actor"]].get_component_by_class(unreal.StaticMeshComponent)
        if not component or slots[0] >= component.get_num_materials():
            raise RuntimeError(f"Native turf slot {slots[0]} is not present on {label}")
        targets[identity] = label, component, slots[0]
    if set(targets) != set(AUTHORED_TURF_SLOTS):
        raise RuntimeError(f"Missing original turf: {sorted(set(AUTHORED_TURF_SLOTS) - set(targets))}")

    assets = context.assets
    assets.make_directory(SUBSTRATE_DESTINATION)
    masters = {}
    variants = {}
    applied = []
    for label, component, slot in targets.values():
        source = component.get_material(slot)
        if not isinstance(source, unreal.MaterialInstanceConstant):
            raise RuntimeError(f"Missing original turf instance on {label} slot {slot}")
        path = _source_name(source)
        if path.startswith(SUBSTRATE_DESTINATION + "/"):
            applied.append({"actor": label, "slot": slot, "material": path, "alreadyApplied": True})
            continue
        if not path.startswith("/Game/Pereulki/Materials/Unity/"):
            raise RuntimeError(f"Unexpected lawn material {path} on {label}")
        if path not in variants:
            variants[path] = _turf_asset(assets, source, masters)
        variant = variants[path]
        component.modify()
        component.set_material(slot, variant)
        applied.append({"actor": label, "slot": slot, "sourceMaterial": path, "material": _source_name(variant)})
    return {
        "slots": applied, "visualRegionCm": {"center": [800, 1300], "radii": [3500, 3100]},
        "transformsChanged": 0, "collisionChanged": False, "addedGeometry": 0,
    }
