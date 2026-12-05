"""Layer local winter weathering over the validated courtyard 5 facade bindings."""

from collections import Counter
from pathlib import Path

import unreal

from courtyard5_facades import EDITOR, Graph, output_source
from transfer_format import read_json


ROOT = "/Game/Pereulki/Courtyard5/Winter/Facades"
VERSION = "1"
DOOR_VERSION = "3"
DOOR_OVERLAY_NODES = (
    "Seasonal traces over the installed paint finish",
    "Wet lower edge and matte paint breakup",
    "Horizontal paint and hardware wear",
)
MASONRY = {
    # per-family contributions: masonry tone, damp splash, sill runoff, mineral deposits
    "brick": (.22, .29, .20, .04),
    "trim": (.13, .14, .14, .035),
    "plinth": (.17, .46, .22, .14),
    "steps": (.12, .28, .08, .045),
}

NOISE = """
    struct WeatherNoise {
        float corner(float2 v) { return frac(sin(dot(v,float2(127.1,311.7)))*43758.5453); }
        float field(float2 p) {
            float2 i=floor(p), j=frac(p);
            j=j*j*(3-2*j);
            float a=lerp(corner(i),corner(i+float2(1,0)),j.x);
            float b=lerp(corner(i+float2(0,1)),corner(i+float2(1,1)),j.x);
            return lerp(a,b,j.y);
        }
    };
    WeatherNoise NoiseMap;
"""


def build_wall(graph, surface, position, normal, runoff):
    tint = output_source(graph, "BASE_COLOR", .4)
    old_roughness = output_source(graph, "ROUGHNESS", .82)
    old_ao = output_source(graph, "AMBIENT_OCCLUSION", 1.0)
    weather = graph.custom("Differential weathering of the original masonry", 4, NOISE + """
        float3 p=P*.01;
        float2 wall=float2(abs(N.x)>=abs(N.y)?p.y:p.x,p.z);
        float2 grain=wall*float2(.85,.73);
        grain += abs(N.x)>=abs(N.y)?float2(p.x*.52,N.x*9):float2(p.y*.57,N.y*8);
        float broad=NoiseMap.field(grain);
        float narrow=NoiseMap.field(grain*3.6+float2(31.3,-24.8));
        float cavities=NoiseMap.field(grain*11.7+float2(-8.1,18.3));
        float capillary=NoiseMap.field(float2(grain.x*1.8,p.z*.37)+float2(22.8,-7.2));
        float upright=1-smoothstep(.30,.78,abs(N.z));
        float ground=(1-smoothstep(.05,.46+.75*capillary,p.z))*upright;
        float wet=saturate(ground*(.35+.59*capillary)+Runoff*(.54+.35*narrow));
        float saltBand=smoothstep(.12,.34,p.z)*(1-smoothstep(.52,.96+.24*capillary,p.z))*upright;
        float salt=saltBand*smoothstep(.45,.83,narrow*.6+cavities*.4);
        float ledge=smoothstep(.73,.96,N.z)*smoothstep(.58,.88,.55*broad+.45*narrow);
        return float4(broad*.60+narrow*.29+cavities*.11,wet,salt,ledge);
    """, P=position, N=normal, Runoff=runoff)
    variation, splash, stain, salt = MASONRY[surface]
    ledge = .43 if surface == "trim" else 0
    color = graph.custom("Winter tones over the source brick and plaster", 3, f"""
        float local=1+{variation}*(Weather.x-.46)*2-Weather.y*{splash}-Runoff*{stain};
        float3 base=Source*local*lerp(float3(1.04,1.01,.962),float3(.88,.96,1.02),Weather.x);
        float3 bloom=lerp(base,float3(.48,.45,.39),Weather.z*{salt});
        float3 crust=lerp(float3(.39,.45,.48),float3(.74,.78,.79),saturate(Weather.x*1.4));
        return lerp(bloom,crust,Weather.w*{ledge});
    """, Source=tint, Weather=weather, Runoff=runoff)
    rough = graph.custom("Rough dry masonry, smoother saturated joints", 1, f"""
        float dry=clamp(lerp(Source,.78,.57)+(Weather.x-.43)*.27, .61, .91);
        float wet=lerp(dry,.54,Weather.y*.82);
        return min(.96,lerp(wet,.88,Weather.w*{ledge})+Weather.z*.07);
    """, Source=old_roughness, Weather=weather)
    ao = graph.custom("Contact discoloration at winter splash height", 1, """
        return saturate(Source*(1-Weather.y*.075));
    """, Source=old_ao, Weather=weather)
    graph.output(color, "BASE_COLOR")
    graph.output(rough, "ROUGHNESS")
    graph.output(ao, "AMBIENT_OCCLUSION")


def source_expression(expressions, description):
    node = next((node for node in expressions if isinstance(node, unreal.MaterialExpressionCustom) and
                 node.get_editor_property("description") == description), None)
    if node is None:
        raise RuntimeError(f"Original facade expression is missing: {description}")
    return node


def exact_input(material, expression, name):
    names = list(EDITOR.get_material_expression_input_names(expression))
    inputs = list(EDITOR.get_inputs_for_material_expression(material, expression))
    if name not in names or not inputs[names.index(name)]:
        raise RuntimeError(f"Original facade input {name} has no connection on {expression.get_name()}")
    return inputs[names.index(name)]


def original_door_layers(autumn, winter):
    expressions = {node.get_name(): node for node in EDITOR.get_material_expressions(winter)}
    original = []
    for prop, name in ((unreal.MaterialProperty.MP_BASE_COLOR, "Base"), (unreal.MaterialProperty.MP_ROUGHNESS, "Rough")):
        autumn_finish = EDITOR.get_material_property_input_node(autumn, prop)
        if not autumn_finish:
            raise RuntimeError(f"No autumn door finish for {prop} in {autumn.get_path_name()}")
        source = exact_input(autumn, autumn_finish, name)
        layer = expressions.get(source.get_name())
        if not layer:
            raise RuntimeError(f"Missing duplicate of authored door input {source.get_name()} in {winter.get_path_name()}")
        if isinstance(layer, unreal.MaterialExpressionCustom):
            for input_name in EDITOR.get_material_expression_input_names(layer):
                exact_input(winter, layer, input_name)
        original.append(layer)
    return tuple(original)


def build_openings(graph, surface, position, door_layers=()):
    if surface == "door":
        # Follow the live inputs of the source door finish, bypassing its oblique weathering.
        source_color, source_roughness = door_layers
    else:
        source_color = output_source(graph, "BASE_COLOR", .12)
        source_roughness = output_source(graph, "ROUGHNESS", .4)
    if surface == "glass":
        uv = graph.node("TextureCoordinate")
        condensation = graph.custom("Light frost restricted to glazing seals", 1, NOISE + """
            float lower=smoothstep(.71,.99,UV.y);
            float edge=min(UV.x,1-UV.x);
            float seal=1-smoothstep(.012,.112,edge);
            float ice=NoiseMap.field(UV*float2(21,8)+floor(P.xy*.07));
            float open=NoiseMap.field(UV*float2(7,3)+floor(P.xy*.011));
            return saturate(lower*.27+seal*.31)*smoothstep(.26,.64,ice*.72+open*.28);
        """, UV=uv, P=position)
        color = graph.custom("Clear windows with restrained cool condensation", 3,
                             "return lerp(Source,Source*.86+float3(.09,.105,.12),Cold*.46);",
                             Source=source_color, Cold=condensation)
        rough = graph.custom("Glass roughness near glazing seals", 1,
                             "return clamp(Source+Cold*.12,.085,.275);", Source=source_roughness, Cold=condensation)
    else:
        scuff_frequency = "23,19.5" if surface == "door" else "8,15.2"
        wear_code = """
            float3 p=P*.01;
            float2 coord=float2(p.x*.77+p.y*.59,p.z);
            float macro=NoiseMap.field(coord*float2(4,3)+float2(11.9,8.2));
            float scuffs=NoiseMap.field(coord*float2(FREQUENCY)+float2(-5.3,17.4));
            float splash=(1-smoothstep(.04,.40+macro*.51,p.z))*(.36+macro*.61);
            return float2(splash,smoothstep(.56,.82,scuffs)*macro);
        """.replace("FREQUENCY", scuff_frequency)
        wear = graph.custom("Horizontal paint and hardware wear", 2, NOISE + wear_code, P=position)
        opacity = {"door": .25, "hardware": .18, "frame": .11}[surface]
        color = graph.custom("Seasonal traces over the installed paint finish", 3, f"""
            float3 aged=Source*(1-Wear.x*{opacity});
            float3 grain=lerp(aged,aged*.91+float3(.068,.070,.062),Wear.y*.18);
            return lerp(aged,grain,.82);
        """, Source=source_color, Wear=wear)
        base_roughness = "lerp(Source,.50,.30)" if surface == "door" else "Source"
        rough = graph.custom("Wet lower edge and matte paint breakup", 1,
                             f"return clamp({base_roughness}-Wear.x*.079+Wear.y*.16,.28,.78);",
                             Source=source_roughness, Wear=wear)
    graph.output(color, "BASE_COLOR")
    graph.output(rough, "ROUGHNESS")


def remove_old_opening_overlay(master):
    expressions = EDITOR.get_material_expressions(master)
    prior = [source_expression(expressions, title) for title in DOOR_OVERLAY_NODES]
    unclipped_position = EDITOR.get_inputs_for_material_expression(master, prior[-1])
    if len(unclipped_position) != 1 or not isinstance(unclipped_position[0], unreal.MaterialExpressionWorldPosition):
        raise RuntimeError(f"Unexpected position input on old door overlay {master.get_path_name()}")
    for node in (*prior, *unclipped_position):
        EDITOR.delete_material_expression(master, node)


def build_master(context, source, surface):
    name = f"M_Winter_{source.get_name()}"
    package = f"{ROOT}/Masters/{name}"
    version = DOOR_VERSION if surface == "door" else VERSION
    if context.assets.does_asset_exist(package):
        master = context.assets.load_asset(package)
        present = context.assets.get_metadata_tag(master, "PereulkiWinterFacadeVersion")
        if present == version:
            return master
        if surface != "door" or present not in {"1", "2"}:
            raise RuntimeError(f"Unexpected revision in existing material master {package}")
        door_layers = original_door_layers(source, master)
        remove_old_opening_overlay(master)
    else:
        master = context.assets.duplicate_asset(source.get_path_name(), package)
        door_layers = original_door_layers(source, master) if surface == "door" and isinstance(master, unreal.Material) else ()
    if not isinstance(master, unreal.Material):
        raise RuntimeError(f"Couldn't duplicate facade master {source.get_path_name()}")
    graph = Graph(master, defer_outputs=True)
    existing = EDITOR.get_material_expressions(master)
    graph.count = len(existing)
    position = graph.node("WorldPosition")
    if surface in MASONRY:
        flat = graph.node("Constant3Vector", constant=unreal.LinearColor(0, 0, 1, 1))
        normal = graph.transform(flat, "TANGENT", "WORLD")
        runoff = next((node for node in existing if isinstance(node, unreal.MaterialExpressionCustom) and
                       node.get_editor_property("description") == "Select the windward or leeward facade mask"), None)
        if runoff is None:
            raise RuntimeError(f"No original sill runoff in {source.get_path_name()}")
        build_wall(graph, surface, position, normal, runoff)
    else:
        build_openings(graph, surface, position, door_layers if surface == "door" else ())
    graph.connect_outputs()
    if surface == "glass" and "NightBlend" not in set(map(str, EDITOR.get_scalar_parameter_names(master))):
        raise RuntimeError(f"Duplicated glass lost its NightBlend runtime parameter: {package}")
    EDITOR.recompile_material(master)
    context.assets.set_metadata_tag(master, "PereulkiWinterFacadeVersion", version)
    if not context.assets.save_loaded_asset(master, False):
        raise RuntimeError(f"Couldn't save {package}")
    return master


def winter_path(source_path):
    return f"{ROOT}/Instances/MI_Winter_{source_path.split('.')[-1][3:]}"


def build_instance(context, source_path, surface):
    package = winter_path(source_path)
    exists = context.assets.does_asset_exist(package)
    if exists and surface != "door":
        return context.assets.load_asset(package)
    source = context.assets.load_asset(source_path)
    if not isinstance(source, unreal.MaterialInstanceConstant):
        raise RuntimeError(f"Couldn't load autumn facade instance {source_path}")
    parent = build_master(context, source.get_editor_property("parent"), surface)
    if exists:
        instance = context.assets.load_asset(package)
        if instance.get_editor_property("parent") != parent:
            raise RuntimeError(f"Winter door {package} does not inherit from the refreshed facade master")
        return instance
    instance = context.assets.duplicate_asset(source_path, package)
    if not isinstance(instance, unreal.MaterialInstanceConstant):
        raise RuntimeError(f"Couldn't duplicate instance to {package}")
    EDITOR.set_material_instance_parent(instance, parent)
    EDITOR.update_material_instance(instance)
    if not context.assets.save_loaded_asset(instance, False):
        raise RuntimeError(f"Couldn't save {package}")
    return instance


def apply(context):
    project = Path(context.project)
    authored = read_json(project / "Reports/Courtyard5/Applied.json")["modules"]["courtyard5_facades"]
    report_file = project / "Reports/StreetImport.json"
    if not report_file.is_file():
        report_file = project / "Saved/StreetImport.json"
    placements = read_json(report_file)["actors"]
    actors = {str(actor.get_name()): actor for actor in context.actors.get_all_level_actors()}
    assignments = []
    for row in authored["bindings"]:
        actor_id = placements[row["sourceId"]]["actor"]
        actor = actors.get(actor_id)
        component = actor.get_component_by_class(unreal.StaticMeshComponent) if actor else None
        current = component.get_material(row["slot"]) if component else None
        package = current.get_path_name().rsplit(".", 1)[0] if current else ""
        if package not in {row["asset"].rsplit(".", 1)[0], winter_path(row["asset"])}:
            raise RuntimeError(f"Expected previous facade binding for {actor_id} slot {row['slot']}: {package}")
        assignments.append((component, row))

    variants = {}
    for _, row in assignments:
        source = row["asset"]
        if source not in variants:
            variants[source] = build_instance(context, source, row["surface"])
    details = []
    for component, row in assignments:
        asset = variants[row["asset"]]
        component.set_material(row["slot"], asset)
        details.append({**row, "autumnAsset": row["asset"], "asset": asset.get_path_name()})
    return {"buildings": dict(Counter(row["building"] for row in details)),
            "families": dict(Counter(row["surface"] for row in details)),
            "realSills": authored["authoredSills"], "bindings": details, "uniqueInstances": len(variants)}
