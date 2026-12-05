"""Weather the authored surfaces around the detailed house at Дунина-Горкавича, 5."""

from hashlib import sha1
import json
from pathlib import Path
import sys

import unreal

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "materials"))
from import_materials import Graph


DESTINATION = "/Game/Pereulki/Courtyard5/Surfaces"
FOLDER_LABEL = "Двор дома №5/Асфальт и мощение"
DECAL_TAG = "Pereulki.Courtyard5.SurfaceDecal="
EDITOR = unreal.MaterialEditingLibrary
MATERIALS = unreal.MaterialProperty
FACTORY = unreal.AssetToolsHelpers.get_asset_tools()
SURFACE_REVISION = "2"
WEAR_FIELD_NAME = "House 5 boundary and PBR weathering"

# Only material slots of these authored renderers are eligible. Shared road
# meshes run the weathered material only near №5, gated in world coordinates.
SOURCE_SURFACES = {
    "438453743": ("Асфальт, парковочные уширения и корона дороги", {
        "ReferenceAsphalt": "asphalt", "ReferenceServiceAsphalt": "asphalt",
    }),
    "551265842": ("Объединённый асфальт проездов и въездов", {"Court 7 · southeast access": "asphalt"}),
    "4000000027": ("Местные асфальтовые проезды · короткие подходы к входам", {"Court 7 · southwest access": "asphalt"}),
    "1053760652": ("Мощение, отмостка, клумбы и площадка", {
        "RedGreyRunningBond": "pavers", "IvoryPaint": "curb", "Concrete": "curb", "ReferenceKerbstone": "curb",
    }),
    "1752515838": ("Скруглённое мощение · 5", {"RedGreyRunningBond": "pavers"}),
    "4000000013": ("Уличный тротуар · непрерывная плитка 3,2 м", {"RedGreyRunningBond": "pavers"}),
    "604807464": ("Составные бордюры и подпорная кромка газона", {"ReferenceKerbstone": "curb"}),
    "4000000041": ("Бордюр широкой уличной полосы", {"ReferenceKerbstone": "curb"}),
    "778538393": ("Белый бордюр -1_-1", {"ReferenceKerbstone": "curb"}),
    "219589703": ("Белый бордюр -1_0", {"ReferenceKerbstone": "curb"}),
}

# Original mesh ray samples: each complete 5x5 rotated footprint rests on
# a single authored asphalt surface, across a maximum elevation range of 0.5 cm.
# tuple: key, label, style, metres (Unity X, Y, Z), UE half-width and length in cm, yaw, variation
DECALS = (
    ("front_branch", "Продольная трещина у подхода к дому №5", "crack", (-30.8, .03859454, 13.3), 50, 135, 25, .17),
    ("parking_patch", "Старая заплата на парковочном кармане", "patch", (-28.1, .03754291, 10.4), 60, 100, 13, .43),
    ("old_joint", "Старая трещина на примыкании проезда", "crack", (-22.0, .03869747, -3.3), 38, 83, 18, .72),
    ("second_patch", "Локальная заплата возле уличной кромки", "patch", (-33.1, .03809283, 18.6), 65, 102, 52, .87),
    ("inner_branch", "Тонкая трещина дворового въезда", "crack", (-24.0, .02336247, 24.5), 50, 85, 30, .32),
)

SURFACE_FIELD = """
// Position is already in Unreal world centimetres and converted to metres here.
float3 w = World * .01;
float2 p = w.xy;
float margin = min(min(p.x + 39, 39 - p.x), min(p.y + 43, 43 - p.y));
float region = smoothstep(0, 5, margin);
if (region <= .0001) return float4(1, 1, 1, 0);

float2 cell = floor(p * .61);
float2 f = frac(p * .61);
f = f*f*(3-2*f);
float4 hash = frac(sin(dot(cell, float2(127.1,311.7)) + float4(0,127.1,311.7,438.8)) * 43758.5453);
float macro = lerp(lerp(hash.x,hash.y,f.x), lerp(hash.z,hash.w,f.x), f.y);
cell = floor(p * 4.7);
f = frac(p * 4.7);
f = f*f*(3-2*f);
hash = frac(sin(dot(cell, float2(73.7,219.3)) + float4(0,73.7,219.3,293.0)) * 19463.8232);
float mottling = lerp(lerp(hash.x,hash.y,f.x), lerp(hash.z,hash.w,f.x), f.y);
float stain = smoothstep(.48, .82, macro*.71 + mottling*.29);
float pinholes = smoothstep(.77, .98, mottling) * (.55 + .45 * macro);

float3 gain;
float rough;
if (Kind < .5) {
    // Grey exposed aggregate, darker binder and variable ground moisture.
    float worn = .91 + .21*(macro-.42) + .15*(mottling-.5) - .18*stain + .08*pinholes;
    gain = worn * lerp(float3(1.025,1.008,.985), float3(.971,.988,1.014), stain);
    rough = .036 + .062*mottling - .043*stain;
} else if (Kind < 1.5) {
    // Keep source block colors and joints while weathering the shaded areas.
    gain = (.99 + .13*(macro-.45) + .09*(mottling-.5) - .16*stain)
           * lerp(float3(1.015,1.005,.982), float3(.995,1.004,.987), stain);
    rough = .024 + .023*mottling - .079*stain;
} else {
    float edge = smoothstep(.07,.20,w.z);
    float soil = (1-edge) * (.085 + .12*stain);
    gain = (.99 + .13*(mottling-.48) - .10*stain - soil) * float3(1.015,1.004,.977);
    rough = .025 + .04*mottling - .052*stain;
}
return float4(lerp(1, gain, region), rough*region);
"""

ROAD_FRINGE = """
float2 p = World.xy * .01;
return smoothstep(0,5,min(min(p.x+39,39-p.x),min(p.y+43,43-p.y)));
"""

DECAL_FIELD = """
float2 p = UV - .5;
float x = p.x;
float run = .033*sin((x+Seed)*21) + .016*sin((x-Seed)*57) + .011*sin(x*137+Seed*11);
float chip = frac(sin(dot(floor(UV*float2(244,178)), float2(113.7, 67.1)) + Seed*157.3)*43758.5453);
if (Kind < .5) {
    float edge = 1 - smoothstep(.34,.48,abs(x));
    float width = .0045 + .003*smoothstep(-.4,.33,x) + .002*chip;
    float distance = abs(p.y-run);
    float core = 1-smoothstep(width*.45,width*1.95,distance);
    float envelope = (1-smoothstep(.014,.059,distance))*.19;
    float fork = run + max(0,x+.105) * .54 + .012*sin(x*68)*smoothstep(-.105,.18,x);
    float forkDistance = abs(p.y-fork);
    float branch = smoothstep(-.115,-.04,x)*(1-smoothstep(.19,.28,x));
    branch *= (1-smoothstep(.003,.012,forkDistance))*.59;
    float strand = run - max(0,.01-x)*.58;
    float small = (1-smoothstep(.003,.010,abs(p.y-strand))) * smoothstep(-.34,-.24,x) * (1-smoothstep(-.06,.02,x));
    float alpha = min(.92,(max(max(core*.81,branch),small*.43)+envelope)*edge);
    float grey = .021 + .012*chip + .011*(1-core);
    return float4(grey*float3(1,.975,.952), alpha);
}
// Rough lap joint, intermittent pinholes, and a finer asphalt grain inside the repair.
float2 v = abs(p + float2(.031*sin(p.y*18+Seed), .043*sin(p.x*12-Seed)));
float edge = length(max((v-float2(.225,.179))*float2(1.07,1.0),0));
edge += .011*sin(x*38+p.y*23+Seed) + .004*(chip-.5);
float body = 1-smoothstep(.092,.123,edge);
float seam = (1-smoothstep(.007,.024,abs(edge-.106))) * body;
float2 gritPos = floor(UV * float2(121,89));
float aggregate = frac(sin(dot(gritPos,float2(67.9,37.1)))*23561.13);
float mottled = .069 + .032*aggregate + .024*chip + .010*sin(x*24+p.y*17);
float grey = lerp(mottled,.026+.020*chip,seam*.80);
return float4(grey*float3(1.015,.989,.96), body*lerp(.54,.77,seam));
"""


def input_for(material, prop):
    node = EDITOR.get_material_property_input_node(material, prop)
    if node is None:
        raise RuntimeError(f"{material.get_path_name()} has no {prop} input to preserve")
    return node, EDITOR.get_material_property_input_node_output_name(material, prop)


def channel(graph, source, *rgb):
    mask = graph.node("ComponentMask", **{name: name in rgb for name in "rgba"})
    graph.link(source, mask, "")
    return mask


def save(context, asset):
    if not context.assets.save_loaded_asset(asset, only_if_is_dirty=False):
        raise RuntimeError(f"Could not save {asset.get_path_name()}")


def update_weathering(context, master, kind):
    if context.assets.get_metadata_tag(master, "Courtyard5SurfaceRevision") == SURFACE_REVISION:
        return
    field = next((node for node in EDITOR.get_material_expressions(master) if isinstance(node, unreal.MaterialExpressionCustom)
                  and node.get_editor_property("description") == WEAR_FIELD_NAME), None)
    if field is None:
        raise RuntimeError(f"Courtyard wear field missing from {master.get_path_name()}")
    field.set_editor_property("code", SURFACE_FIELD)
    if kind == "asphalt":
        graph = Graph(master, defer_outputs=True)
        world = graph.node("WorldPosition", world_position_shader_offset=unreal.WorldPositionIncludedOffsets.WPT_EXCLUDE_ALL_SHADER_OFFSETS)
        region = graph.custom("House 5 asphalt footprint", 1, ROAD_FRINGE, World=world)
        rough = input_for(master, MATERIALS.MP_ROUGHNESS)
        graph.output(graph.custom("Matte aggregate microfacets", 1,
                                  "return lerp(R, max(R, .77 + .055*sin(World.x*.041)*sin(World.y*.037)), Region);",
                                  R=rough, World=world, Region=region), "ROUGHNESS")
        specular = EDITOR.get_material_property_input_node(master, MATERIALS.MP_SPECULAR)
        source_specular = (input_for(master, MATERIALS.MP_SPECULAR) if specular else graph.node("Constant", r=.5))
        graph.output(graph.custom("Remove broad white asphalt glints", 1,
                                  "return lerp(S, min(S, .27), Region);", S=source_specular, Region=region), "SPECULAR")
        graph.connect_outputs()
    EDITOR.recompile_material(master)
    context.assets.set_metadata_tag(master, "Courtyard5SurfaceRevision", SURFACE_REVISION)
    save(context, master)


def source_variant(context, material, kind):
    original = material.get_path_name()
    instance_name = f"MI_C5_{material.get_name().removeprefix('MI_')}_{kind}"
    instance_path = f"{DESTINATION}/{instance_name}"
    existing = context.assets.load_asset(instance_path) if context.assets.does_asset_exist(instance_path) else None
    if existing is not None and context.assets.get_metadata_tag(existing, "Courtyard5OriginalMaterial") != original:
        raise RuntimeError(f"Material destination conflict at {instance_path}")

    if not isinstance(material, unreal.MaterialInstanceConstant):
        raise RuntimeError(f"Expected a saved source material instance at {original}")
    parent = material.get_editor_property("parent")
    if not isinstance(parent, unreal.Material):
        raise RuntimeError(f"Expected a saved material master for {original}")
    parent_key = sha1(parent.get_path_name().encode()).hexdigest()[:12]
    master_path = f"{DESTINATION}/M_C5_{kind}_{parent_key}"
    if context.assets.does_asset_exist(master_path):
        master = context.assets.load_asset(master_path)
    else:
        master = context.assets.duplicate_asset(parent.get_path_name(), master_path)
        if master is None:
            raise RuntimeError(f"Could not clone source master into {master_path}")
        base = input_for(master, MATERIALS.MP_BASE_COLOR)
        rough = input_for(master, MATERIALS.MP_ROUGHNESS)
        graph = Graph(master, defer_outputs=True)
        world = graph.node("WorldPosition", world_position_shader_offset=unreal.WorldPositionIncludedOffsets.WPT_EXCLUDE_ALL_SHADER_OFFSETS)
        kind_node = graph.node("Constant", r=float(("asphalt", "pavers", "curb").index(kind)))
        field = graph.custom(WEAR_FIELD_NAME, 4, SURFACE_FIELD, World=world, Kind=kind_node)
        graph.output(graph.binary("Multiply", base, channel(graph, field, "r", "g", "b")), "BASE_COLOR")
        # A zero offset outside the boundary round-trips the existing roughness.
        added = graph.binary("Add", rough, channel(graph, field, "a"))
        bounded = graph.node("Saturate")
        graph.link(added, bounded, "")
        graph.output(bounded, "ROUGHNESS")
        graph.connect_outputs()
    update_weathering(context, master, kind)
    if existing is not None:
        if existing.get_editor_property("parent") != master:
            raise RuntimeError(f"Courtyard material {instance_path} lost its weathered parent")
        return existing
    variant = context.assets.duplicate_asset(original, instance_path)
    if variant is None:
        raise RuntimeError(f"Could not clone source instance into {instance_path}")
    EDITOR.set_material_instance_parent(variant, master)
    EDITOR.update_material_instance(variant)
    context.assets.set_metadata_tag(variant, "Courtyard5OriginalMaterial", original)
    save(context, variant)
    return variant


def load_targets(context):
    raw = json.loads((context.project / "Transfer" / "Data" / "street.json").read_text(encoding="utf-8-sig"))
    source_materials = json.loads((context.project / "Transfer" / "Data" / "materials.json").read_text(encoding="utf-8-sig"))
    names = {row["id"]: row["name"] for row in source_materials["materials"]}
    manifest = context.project / "Reports" / "StreetImport.json"
    if not manifest.is_file():
        manifest = context.project / "Saved" / "StreetImport.json"
    mapping = json.loads(manifest.read_text(encoding="utf-8-sig"))["actors"]
    actors = {str(actor.get_name()): actor for actor in context.actors.get_all_level_actors()}
    selected = {}
    for row in raw["instances"]:
        key = row["id"].rsplit("-", 2)[1]
        source = SOURCE_SURFACES.get(key)
        if not source or not row["active"] or not row["enabled"] or row["lodLevel"] > 0:
            continue
        label, kinds = source
        if row["name"] != label or key in selected:
            raise RuntimeError(f"Unexpected source surface identity for {key}")
        placement = mapping[row["id"]]
        if "instance" in placement:
            raise RuntimeError(f"Unexpected instance cluster for {label}")
        actor = actors[placement["actor"]]
        component = actor.get_component_by_class(unreal.StaticMeshComponent)
        slots = [(index, kinds[names[material_id]], names[material_id]) for index, material_id in enumerate(row["materials"])
                 if material_id in names and names[material_id] in kinds]
        if not component or not slots:
            raise RuntimeError(f"Could not locate migrated material slots on {label}")
        selected[key] = (component, label, slots)
    if len(selected) != len(SOURCE_SURFACES):
        raise RuntimeError(f"Missing original courtyard renderers: {sorted(SOURCE_SURFACES.keys() - selected.keys())}")
    return selected.values()


def decal_master(context):
    path = f"{DESTINATION}/M_C5_AsphaltDecal"
    if context.assets.does_asset_exist(path):
        return context.assets.load_asset(path)
    material = FACTORY.create_asset("M_C5_AsphaltDecal", DESTINATION, unreal.Material, unreal.MaterialFactoryNew())
    if material is None:
        raise RuntimeError(f"Could not create {path}")
    material.set_editor_property("material_domain", unreal.MaterialDomain.MD_DEFERRED_DECAL)
    material.set_editor_property("blend_mode", unreal.BlendMode.BLEND_TRANSLUCENT)
    graph = Graph(material, defer_outputs=True)
    uv = graph.node("TextureCoordinate")
    seed = graph.scalar("Variation", .32)
    kind = graph.scalar("TarPatch", 0.)
    field = graph.custom("Cracked bitumen and aggregate repair", 4, DECAL_FIELD, UV=uv, Seed=seed, Kind=kind)
    graph.output(channel(graph, field, "r", "g", "b"), "BASE_COLOR")
    graph.output(channel(graph, field, "a"), "OPACITY")
    graph.output(graph.scalar("Repair roughness", .81), "ROUGHNESS")
    graph.connect_outputs()
    EDITOR.recompile_material(material)
    save(context, material)
    return material


def decal_instance(context, master, key, kind, seed):
    name = f"MI_C5_Decal_{key}"
    path = f"{DESTINATION}/{name}"
    instance = context.assets.load_asset(path) if context.assets.does_asset_exist(path) else FACTORY.create_asset(
        name, DESTINATION, unreal.MaterialInstanceConstant, unreal.MaterialInstanceConstantFactoryNew())
    if instance is None:
        raise RuntimeError(f"Could not create {path}")
    EDITOR.set_material_instance_parent(instance, master)
    EDITOR.set_material_instance_scalar_parameter_value(instance, "TarPatch", float(kind == "patch"))
    EDITOR.set_material_instance_scalar_parameter_value(instance, "Variation", seed)
    EDITOR.update_material_instance(instance)
    save(context, instance)
    return instance


def apply(context):
    context.assets.make_directory(DESTINATION)
    overrides = []
    variants = {}
    for component, label, slots in load_targets(context):
        for index, kind, source_name in slots:
            if index >= component.get_num_materials():
                raise RuntimeError(f"Missing slot {index} on {label}")
            current = component.get_material(index)
            if current is None:
                raise RuntimeError(f"Missing original material {source_name} on {label}")
            if current.get_path_name().startswith(f"{DESTINATION}/MI_C5_"):
                original_path = context.assets.get_metadata_tag(current, "Courtyard5OriginalMaterial")
                current = context.assets.load_asset(original_path)
                if current is None:
                    raise RuntimeError(f"Cannot load original material {original_path}")
            variant_key = (current.get_path_name(), kind)
            if variant_key not in variants:
                variants[variant_key] = source_variant(context, current, kind)
            overrides.append((component, index, variants[variant_key], label, source_name, kind))

    master = decal_master(context)
    decals = [(row, decal_instance(context, master, row[0], row[2], row[-1])) for row in DECALS]
    generated = {str(tag).removeprefix(DECAL_TAG): actor for actor in context.actors.get_all_level_actors()
                 for tag in actor.tags if str(tag).startswith(DECAL_TAG)}
    report = {"surfaceOverrides": [], "decals": [], "surfaceRevision": SURFACE_REVISION,
              "worldAreaM": {"min": [-39, -43], "max": [39, 43], "fade": 5}}

    for component, index, variant, label, source_name, kind in overrides:
        component.modify()
        component.set_material(index, variant)
        report["surfaceOverrides"].append({"actor": label, "slot": index, "category": kind,
                                           "source": source_name, "material": variant.get_path_name()})

    for (key, label, kind, (x, y, z), half_width, half_length, yaw, _), material in decals:
        location = unreal.Vector(z * 100, x * 100, y * 100 + .35)
        rotation = unreal.Rotator(pitch=-90., yaw=yaw, roll=0.)
        actor = generated.get(key)
        if actor is None:
            actor = context.actors.spawn_actor_from_class(unreal.DecalActor, location, rotation)
        if actor is None:
            raise RuntimeError(f"Could not place courtyard decal {key}")
        actor.set_actor_label(label)
        actor.set_folder_path(FOLDER_LABEL)
        actor.set_editor_property("tags", ["Pereulki.Courtyard5", f"{DECAL_TAG}{key}"])
        component = actor.get_editor_property("decal")
        component.modify()
        component.set_decal_material(material)
        component.set_editor_property("decal_size", unreal.Vector(4.5, half_width, half_length))
        component.set_editor_property("sort_order", 2)
        component.set_fade_screen_size(.002)
        report["decals"].append({"name": label, "kind": kind, "worldCm": [location.x, location.y, location.z],
                                 "extentCm": [4.5, half_width, half_length], "yaw": yaw})
    unreal.log(f"PEREULKI_COURTYARD5_SURFACES slots={len(overrides)} unique={len(variants)} decals={len(decals)}")
    return report
