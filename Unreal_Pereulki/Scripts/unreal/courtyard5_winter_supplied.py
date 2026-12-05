"""Import the three supplied PBR sets and apply them to the correct street surfaces."""

from hashlib import sha1, sha256
from pathlib import Path
import sys

import unreal

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "materials"))
from import_materials import Graph

ROOT = "/Game/Pereulki/Courtyard5/Winter/Ground/Supplied"
EDITOR = unreal.MaterialEditingLibrary
TOOLS = unreal.AssetToolsHelpers.get_asset_tools()
BASE = "WinterSuppliedBase"
TEXTURE_DIGEST = "WinterSuppliedFileSHA256"
SETTINGS = {"snow": ("snow_02", 3.5), "asphalt": ("snow_01", 3.2), "road": ("asphalt_snow", 5.2)}


def save(assets, asset):
    if not assets.save_loaded_asset(asset, False):
        raise RuntimeError(f"Could not save {asset.get_path_name()}")


def import_maps(context):
    assets = context.assets
    folder = ROOT + "/Textures"
    assets.make_directory(folder)
    directory = context.project / "Transfer" / "Courtyard5" / "Winter" / "Supplied"
    textures = {}
    for kind, (prefix, _) in SETTINGS.items():
        textures[kind] = {}
        for role in ("Color", "NormalDX", "Roughness"):
            name = f"T_{prefix}_{role}"
            path = f"{folder}/{name}"
            filename = directory / f"{prefix}_{role}.png"
            if not filename.is_file():
                raise FileNotFoundError(f"Missing supplied winter map: {filename}")
            digest = sha256(filename.read_bytes()).hexdigest()
            previous = assets.load_asset(path) if assets.does_asset_exist(path) else None
            if previous and assets.get_metadata_tag(previous, TEXTURE_DIGEST) == digest:
                textures[kind][role] = previous
                continue
            task = unreal.AssetImportTask()
            for key, value in (("filename", str(filename)), ("destination_name", name),
                               ("destination_path", folder), ("automated", True),
                               ("replace_existing", bool(previous)), ("save", False)):
                task.set_editor_property(key, value)
            TOOLS.import_asset_tasks([task])
            asset = next((item for item in task.get_objects() if isinstance(item, unreal.Texture2D)), None)
            if asset is None:
                raise RuntimeError(f"Could not import supplied winter map: {filename}")
            compression = {"Color": unreal.TextureCompressionSettings.TC_DEFAULT,
                           "NormalDX": unreal.TextureCompressionSettings.TC_NORMALMAP,
                           "Roughness": unreal.TextureCompressionSettings.TC_MASKS}
            asset.set_editor_property("compression_settings", compression[role])
            asset.set_editor_property("srgb", role == "Color")
            if role == "NormalDX":
                asset.set_editor_property("flip_green_channel", False)
            assets.set_metadata_tag(asset, TEXTURE_DIGEST, digest)
            save(assets, asset)
            textures[kind][role] = asset
    return textures


def original(context, current):
    if not current.get_path_name().startswith(ROOT + "/"):
        return current
    source_path = context.assets.get_metadata_tag(current, BASE)
    source = context.assets.load_asset(source_path) if source_path else None
    if not source:
        raise RuntimeError(f"Missing prior winter material for {current.get_path_name()}")
    return source


def input_of(graph, channel):
    prop = getattr(unreal.MaterialProperty, "MP_" + channel)
    node = EDITOR.get_material_property_input_node(graph.asset, prop)
    if node is not None:
        return node, EDITOR.get_material_property_input_node_output_name(graph.asset, prop)
    if channel == "NORMAL":
        return graph.node("Constant3Vector", constant=unreal.LinearColor(0, 0, 1, 1))
    raise RuntimeError(f"Missing {channel} on {graph.asset.get_path_name()}")


def build(graph, kind, textures, local_mask, field_coords, proximity):
    world = graph.node("WorldPosition",
                       world_position_shader_offset=unreal.WorldPositionIncludedOffsets.WPT_EXCLUDE_ALL_SHADER_OFFSETS)
    area = graph.custom("Apply winter textures inside the surveyed yard", 1, local_mask, World=world)
    uv = graph.custom("World-aligned tile scale in metres", 2, """
        float2 p=World.xy*.01;
        float2 q=float2(dot(p,float2(.918,-.396)),dot(p,float2(.396,.918)));
        float2 warp=float2(sin(p.y*.81+p.x*.32)+cos(p.x*.48),
                           cos(p.x*.77-p.y*.34)+sin(p.y*.53))*.145;
        return (q+warp)/Tile;
    """, World=world, Tile=graph.node("Constant", r=SETTINGS[kind][1]))
    field_uv = graph.custom("Original paving and plinth proximity UV", 2, field_coords, World=world)
    field = graph.tex("WinterWearProximity", proximity, field_uv, unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR)
    coat = graph.tex("SuppliedWinterBaseColor", textures["Color"], uv, unreal.MaterialSamplerType.SAMPLERTYPE_COLOR)
    roughness = graph.tex("SuppliedWinterRoughness", textures["Roughness"], uv, unreal.MaterialSamplerType.SAMPLERTYPE_MASKS)
    normal = graph.tex("SuppliedWinterNormal", textures["NormalDX"], uv, unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)

    existing_color = input_of(graph, "BASE_COLOR")
    existing_roughness = input_of(graph, "ROUGHNESS")
    existing_normal = input_of(graph, "NORMAL")
    choices = {"snow": ("1.00", "1.0", ".28", ".72"), "asphalt": (".73", ".86", ".10", ".74"),
               "road": ("1.0", ".95", ".07", ".66")}
    gain, cover, rim_strength, rough_floor = choices[kind]
    color = graph.custom("Snow cover with dirty plinth and curb margins", 3, f"""
        float2 m=World.xy*.01;
        float coarse=.51+.22*sin(dot(m,float2(.96,.61))+sin(m.y*.74))
                         +.18*sin(dot(m,float2(-1.74,2.10))+cos(m.x*.59));
        float border=min(Field.r, Field.g);
        float fringe=(1-smoothstep(.018,.44,border+(coarse-.52)*.16));
        float3 grit=float3(.25,.224,.198)*lerp(.71,1.21,saturate(coarse));
        float3 textured=Cover*{gain}*lerp(.83,1.11,saturate(coarse));
        textured=lerp(textured,grit,fringe*{rim_strength});
        return lerp(Previous, textured, Area*{cover});
    """, World=world, Field=(field, "RGB"), Cover=(coat, "RGB"), Previous=existing_color, Area=area)
    rough = graph.custom("Preserve the authored roughness with a matte floor", 1, f"""
        return lerp(Previous, max({rough_floor},Map), Area*.91);
    """, Previous=existing_roughness, Map=(roughness, "R"), Area=area)
    relief = graph.custom("Supplied tangent normal plus existing ground relief", 3, """
        return normalize(lerp(Previous, normalize(float3(Map.xy*.74,Map.z)), Area*.86));
    """, Previous=existing_normal, Map=(normal, "RGB"), Area=area)
    graph.output(color, "BASE_COLOR")
    graph.output(rough, "ROUGHNESS")
    graph.output(relief, "NORMAL")
    graph.connect_outputs()


def variant(context, previous, kind, textures, local_mask, field_coords, proximity):
    if kind not in SETTINGS:
        return previous
    assets = context.assets
    prefix = SETTINGS[kind][0]
    key = sha1(previous.get_path_name().encode()).hexdigest()[:12]
    destination = f"{ROOT}/Instances/MI_{prefix}_{key}"
    if assets.does_asset_exist(destination):
        result = assets.load_asset(destination)
        if assets.get_metadata_tag(result, BASE) != previous.get_path_name():
            raise RuntimeError(f"Invalid supplied winter variant {destination}")
        return result
    parent = previous.get_editor_property("parent")
    parent_key = sha1(parent.get_path_name().encode()).hexdigest()[:12]
    master_path = f"{ROOT}/Masters/M_{prefix}_{parent_key}"
    if assets.does_asset_exist(master_path):
        master = assets.load_asset(master_path)
    else:
        master = assets.duplicate_asset(parent.get_path_name(), master_path)
        if not master:
            raise RuntimeError(f"Could not duplicate {master_path}")
        build(Graph(master, defer_outputs=True), kind, textures[kind], local_mask, field_coords, proximity)
        EDITOR.recompile_material(master)
        save(assets, master)
    result = assets.duplicate_asset(previous.get_path_name(), destination)
    if not result:
        raise RuntimeError(f"Could not duplicate {destination}")
    EDITOR.set_material_instance_parent(result, master)
    EDITOR.update_material_instance(result)
    assets.set_metadata_tag(result, BASE, previous.get_path_name())
    save(assets, result)
    return result
