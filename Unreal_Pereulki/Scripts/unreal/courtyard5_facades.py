"""Extend the existing facade, window and entry materials only on the courtyard 5 actors."""

from collections import Counter
from hashlib import sha1
from pathlib import Path
import sys

import unreal

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "materials"))
from import_materials import Graph
from transfer_format import read_json
from unity_material_specs import keyed, slug

ROOT = "/Game/Pereulki/Courtyard5/Facades"
EDITOR = unreal.MaterialEditingLibrary
VERSION = "1"

SURFACES = {
    "House5_7": "brick", "House5_9": "brick", "House5_10": "brick", "House5_19": "brick",
    "House5_6": "trim", "House5_11": "plinth", "House5_17": "steps",
    "House5_5": "frame", "House5_12": "door", "House5_14": "hardware",
    "CreamBrick": "brick", "RedBrick": "brick", "DarkPlinth": "plinth", "EntranceConcrete": "steps",
    "IvoryFrames": "frame", "EntranceSteel": "door", "DoorHardware": "hardware",
}


def source_asset_name(record):
    digest = sha1(record["id"].encode("utf-8")).hexdigest()[:12]
    return f"MI_{slug(record['name'])}_{digest}"


def family(record):
    if record["shader_name"] == "Street/Glass":
        return "glass"
    return SURFACES.get(record["name"])


def import_runoff(context, folder, data):
    filename = folder / data["image"]
    name = "T_" + filename.stem
    package = f"{ROOT}/Textures/{name}"
    if context.assets.does_asset_exist(package):
        return context.assets.load_asset(package)

    task = unreal.AssetImportTask()
    task.set_editor_property("filename", str(filename))
    task.set_editor_property("destination_path", ROOT + "/Textures")
    task.set_editor_property("destination_name", name)
    task.set_editor_property("factory", unreal.TextureFactory())
    task.set_editor_property("automated", True)
    task.set_editor_property("save", False)
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
    texture = next((asset for asset in task.get_objects() if isinstance(asset, unreal.Texture2D)), None)
    if not texture:
        raise RuntimeError(f"No native runoff texture from {filename}")
    texture.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_MASKS)
    texture.set_editor_property("srgb", False)
    texture.set_editor_property("address_x", unreal.TextureAddress.TA_CLAMP)
    texture.set_editor_property("address_y", unreal.TextureAddress.TA_CLAMP)
    if not context.assets.save_loaded_asset(texture, False):
        raise RuntimeError(f"Could not save {package}")
    return texture


def output_source(graph, name, default):
    prop = getattr(unreal.MaterialProperty, "MP_" + name)
    expression = EDITOR.get_material_property_input_node(graph.asset, prop)
    if expression:
        return expression, EDITOR.get_material_property_input_node_output_name(graph.asset, prop)
    return graph.node("Constant", r=default)


def runoff_mask(graph, position, normal, texture, data):
    origin = graph.node("Constant3Vector", constant=unreal.LinearColor(*data["originUEcm"], 1))
    extent = graph.node("Constant3Vector", constant=unreal.LinearColor(*data["extentUEcm"], 1))
    coords = graph.custom("Runoff below original sills in world space", 2, """
        float3 mapped=(P-Origin)/Extent;
        return saturate(float2(abs(N.x)>=abs(N.y)?mapped.y:mapped.x, 1-mapped.z));
    """, P=position, N=normal, Origin=origin, Extent=extent)
    sample = graph.tex("Courtyard5Runoff", texture, coords, unreal.MaterialSamplerType.SAMPLERTYPE_MASKS)
    return graph.custom("Select the windward or leeward facade mask", 1, """
        float runoff=abs(N.x)>=abs(N.y)?(N.x>=0?Mask.r:Mask.g):(N.y>=0?Mask.b:Mask.a);
        return runoff*(1-smoothstep(.22,.62,abs(N.z)));
    """, N=normal, Mask=(sample, "RGBA"))


def wall_detail(graph, kind, position, normal, runoff):
    color = output_source(graph, "BASE_COLOR", .35)
    rough = output_source(graph, "ROUGHNESS", .8)
    ao = output_source(graph, "AMBIENT_OCCLUSION", 1)
    structure = graph.custom("Mineral variation, splashback and retained dampness", 3, """
        float3 m=P*.01;
        float wall=1-smoothstep(.24,.74,abs(N.z));
        float patch=.5+.24*sin(dot(m,float3(1.63,.93,.84))+sin(dot(m,float3(.64,1.31,1.87))))
                       +.15*cos(dot(m,float3(2.17,-2.61,1.55)));
        float fine=sin(dot(m,float3(58.7,77.9,65.3)))*sin(dot(m,float3(-73.6,48.1,83.8)));
        float grainFade=0;
        #if PIXELSHADER
        grainFade=saturate(length(fwidth(m))*23);
        #endif
        float aggregate=.5+.5*lerp(fine,0,grainFade);
        float wet=(1-smoothstep(.05,.70+.17*patch,m.z))*(.48+.38*patch)*wall;
        return float3(patch,wet,aggregate);
    """, P=position, N=normal)
    strengths = {
        "brick": (.14, .19, .45, .05),
        "trim": (.10, .12, .39, .03),
        "plinth": (.15, .41, .24, .12),
        "steps": (.13, .32, .06, .12),
    }
    variation, splash, stain, mineral = strengths[kind]
    composite = graph.custom("Natural soiling without replacing source masonry", 3, f"""
        float drain=saturate(Runoff);
        float efflorescence=saturate((Weather.x-.52)*2.6)*(1-Weather.y)*{mineral};
        float shade=1+(Weather.x-.52)*{variation}+(Weather.z-.5)*.043-Weather.y*{splash}-drain*{stain};
        float3 aged=Base*shade*lerp(float3(1,1,1),float3(.87,.93,1),Weather.y*.25);
        return lerp(aged,lerp(aged,float3(.54,.51,.44),.33),efflorescence);
    """, Base=color, Weather=structure, Runoff=runoff)
    reflect = graph.custom("Roughness by brick, mortar and dried runoff", 1, """
        return clamp(Rough+(Weather.x-.55)*.17+(Weather.z-.5)*.025+Runoff*.12-Weather.y*.11,.48,.96);
    """, Rough=rough, Weather=structure, Runoff=runoff)
    contact = graph.custom("Conservative facade micro-occlusion", 1, """
        return saturate(AO*(1-Weather.y*.095-Runoff*.035));
    """, AO=ao, Weather=structure, Runoff=runoff)
    graph.output(composite, "BASE_COLOR")
    graph.output(reflect, "ROUGHNESS")
    graph.output(contact, "AMBIENT_OCCLUSION")


def frame_or_entry(graph, kind, position):
    base = output_source(graph, "BASE_COLOR", .16)
    rough = output_source(graph, "ROUGHNESS", .66)
    surface = graph.custom("Paint grain and concentrated daily wear", 3, """
        float3 w=P*.01;
        float grain=sin(dot(w,float3(17.31,16.9,2.52))+sin(dot(w,float3(4.31,-8.55,3.8))));
        float coarse=.5+.5*cos(dot(w,float3(4.65,-3.11,4.47))+sin(dot(w,float3(9.3,1.24,2.38))));
        float scuff=(1-smoothstep(.10,.69,w.z))*(.3+.7*coarse);
        float chip=pow(saturate(.58*grain+.42*coarse),7);
        return float3(scuff,coarse,chip);
    """, P=position)

    if kind == "frame":
        color = graph.custom("PVC with restrained dullness and exterior grime", 3, """
            return Base*lerp(float3(1,1,1),float3(.75,.72,.68),saturate(.08+.17*Wear.y+.12*Wear.x));
        """, Base=base, Wear=surface)
        finish = graph.custom("Slightly worn window frame specular", 1, """
            return clamp(lerp(.30,Rough,.38)+Wear.y*.19,.28,.66);
        """, Rough=rough, Wear=surface)
    else:
        bare = .15 if kind == "hardware" else .082
        color = graph.custom("Enamel, abrasion and oxidized exposed points", 3, """
            float scuffs=saturate(Wear.x*.20+Wear.y*.03);
            float3 enamel=Base*(1-scuffs)*lerp(float3(1,1,1),float3(1.12,1.03,.86),Wear.y*.19);
            return lerp(enamel,lerp(float3(.105,.058,.031),float3(.37,.35,.30),Wear.x),Wear.z*.36);
        """, Base=base, Wear=surface)
        finish = graph.custom("Coated metal roughness and burnished contact", 1, """
            return clamp(lerp(.39,Rough,.44)+Wear.y*.16-Wear.x*.095-Wear.z*.07,.27,.76);
        """, Rough=rough, Wear=surface)
        metal = graph.custom("Small flakes reveal the original steel", 1, f"return saturate(Wear.z*{bare});", Wear=surface)
        graph.output(metal, "METALLIC")
    graph.output(color, "BASE_COLOR")
    graph.output(finish, "ROUGHNESS")


def glass_detail(graph, position):
    old_roughness = output_source(graph, "ROUGHNESS", .14)
    old_color = output_source(graph, "BASE_COLOR", .06)
    uv = graph.node("TextureCoordinate")
    film = graph.custom("Light dust close to the glass seal and lower edge", 1, """
        float edge=min(min(UV.x,1-UV.x),min(UV.y,1-UV.y));
        float border=1-smoothstep(.016,.16,edge);
        float sill=smoothstep(.63,1,UV.y)*.4;
        float trace=.70+.30*cos(dot(P,float3(.043,.029,.0083))+sin(P.z*.017));
        return saturate((border*.42+sill)*trace);
    """, UV=uv, P=position)
    color = graph.custom("Subtle glazing film and sky-tinted reflection", 3,
                         "return lerp(Base,Base*.88+float3(.023,.026,.032),Film*.40);",
                         Base=old_color, Film=film)
    roughness = graph.custom("Windows retain readable reflections in day and dusk", 1,
                             "return clamp(Rough*.71+.035+Film*.155,.09,.26);", Rough=old_roughness, Film=film)
    graph.output(color, "BASE_COLOR")
    graph.output(roughness, "ROUGHNESS")


def build_master(context, source, kind, house, data, texture):
    use_runoff = kind in {"brick", "trim", "plinth", "steps"}
    suffix = f"_{house}" if use_runoff else ""
    name = f"M_{source.get_name()}_{kind}{suffix}"
    target = f"{ROOT}/Masters/{name}"
    if context.assets.does_asset_exist(target):
        parent = context.assets.load_asset(target)
        if context.assets.get_metadata_tag(parent, "PereulkiFacadeVersion") != VERSION:
            raise RuntimeError(f"Unexpected revision in existing facade master {target}")
        return parent
    parent = context.assets.duplicate_asset(source.get_path_name(), target)
    if not isinstance(parent, unreal.Material):
        raise RuntimeError(f"Cannot copy existing Unreal material graph {source.get_path_name()}")
    graph = Graph(parent, defer_outputs=True)
    position = graph.node("WorldPosition")
    if use_runoff:
        flat = graph.node("Constant3Vector", constant=unreal.LinearColor(0, 0, 1, 1))
        normal = graph.transform(flat, "TANGENT", "WORLD")
        runoff = runoff_mask(graph, position, normal, texture, data)
        wall_detail(graph, kind, position, normal, runoff)
    elif kind == "glass":
        glass_detail(graph, position)
    else:
        frame_or_entry(graph, kind, position)
    graph.connect_outputs()
    EDITOR.recompile_material(parent)
    context.assets.set_metadata_tag(parent, "PereulkiFacadeVersion", VERSION)
    if not context.assets.save_loaded_asset(parent, False):
        raise RuntimeError(f"Cannot save native courtyard facade master {target}")
    return parent


def build_variant(context, source, record, kind, house, data, texture):
    name = f"MI_{house}_{source_asset_name(record)[3:]}"
    target = f"{ROOT}/Instances/{name}"
    if context.assets.does_asset_exist(target):
        return context.assets.load_asset(target)
    original_parent = source.get_editor_property("parent")
    parent = build_master(context, original_parent, kind, house, data, texture)
    instance = context.assets.duplicate_asset(source.get_path_name(), target)
    if not isinstance(instance, unreal.MaterialInstanceConstant):
        raise RuntimeError(f"Cannot copy {source.get_path_name()} to {target}")
    EDITOR.set_material_instance_parent(instance, parent)
    floats = keyed(record.get("floats"))
    normal_gain = {"brick": 1.25, "trim": 1.12, "plinth": 1.14, "steps": 1.19}.get(kind)
    if normal_gain is not None:
        old_scale = floats.get("_BumpStrength", floats.get("_NormalScale", .22))
        settings = unreal.LinearColor(min(.55, old_scale*normal_gain), floats.get("_RoughnessScale", 1),
                                      floats.get("_RoughnessBias", 0), floats.get("_OcclusionStrength", 1))
        EDITOR.set_material_instance_vector_parameter_value(instance, "NormalAndRoughness", settings)
    EDITOR.update_material_instance(instance)
    if not context.assets.save_loaded_asset(instance, False):
        raise RuntimeError(f"Cannot save native courtyard facade instance {target}")
    return instance


def apply(context):
    transfer = Path(context.project) / "Transfer"
    input_dir = transfer / "Courtyard5"
    runoff = read_json(input_dir / "FacadeRunoff.json")
    street = read_json(transfer / "Data/street.json")
    if runoff["sourceSceneSha256"] != street["sourceSceneSha256"]:
        raise ValueError("The facade runoff masks are from a different Unity scene revision")
    materials = {row["id"]: row for row in read_json(transfer / "Data/materials.json")["materials"]}
    import_report = Path(context.project) / "Reports" / "StreetImport.json"
    if not import_report.is_file():
        import_report = Path(context.project) / "Saved" / "StreetImport.json"
    placements = read_json(import_report)["actors"]
    actors = {str(actor.get_name()): actor for actor in context.actors.get_all_level_actors()}
    variants = {}
    choices = []
    counts = Counter()
    buildings = Counter()
    problems = []
    for house, data in runoff["facades"].items():
        texture = import_runoff(context, input_dir, data)
        for row in street["instances"]:
            if not (data["prefix"] in row["path"] and row["active"] and row["enabled"] and
                    not row["forceRenderingOff"] and row["lodLevel"] <= 0):
                continue
            slots = [(slot, mid, family(materials[mid])) for slot, mid in enumerate(row["materials"]) if mid in materials]
            slots = [(slot, mid, finish) for slot, mid, finish in slots if finish]
            if not slots:
                continue
            placement = placements.get(row["id"])
            actor = actors.get(placement["actor"]) if placement else None
            if not actor:
                problems.append(row["path"])
                continue
            mesh = actor.get_component_by_class(unreal.StaticMeshComponent)
            for slot, mid, finish in slots:
                record = materials[mid]
                source_name = source_asset_name(record)
                expected = f"/Game/Pereulki/Materials/Unity/{source_name}"
                target = f"{ROOT}/Instances/MI_{house}_{source_name[3:]}"
                current = mesh.get_material(slot) if mesh else None
                current_path = current.get_path_name().split(".", 1)[0] if current else ""
                if current_path not in {expected, target}:
                    problems.append(f"{row['path']} slot {slot}: {current_path} != {expected}")
                    continue
                choices.append((house, data, texture, row, mesh, slot, mid, finish, expected))
    if problems:
        raise RuntimeError(f"Cannot verify {len(problems)} original facade slots: " + " | ".join(problems[:12]))
    if not choices:
        raise RuntimeError("The currently loaded level has none of the source courtyard facade materials")

    bindings = []
    for house, data, texture, row, mesh, slot, mid, finish, expected in choices:
        key = house, mid
        if key not in variants:
            source = context.assets.load_asset(expected)
            variants[key] = build_variant(context, source, materials[mid], finish, house, data, texture)
        asset = variants[key]
        mesh.set_material(slot, asset)
        buildings[house] += 1
        counts[finish] += 1
        bindings.append({"building": house, "renderer": row["name"], "sourceId": row["id"], "slot": slot,
                         "surface": finish, "asset": asset.get_path_name()})
    return {"buildings": dict(buildings), "materialFamilies": dict(counts), "bindings": bindings,
            "authoredSills": {key: data["authoredSills"] for key, data in runoff["facades"].items()},
            "streakedSills": {key: sum(data["paintedSillsByOutwardAxis"]) for key, data in runoff["facades"].items()}}
