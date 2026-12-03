"""Use the same PBR evaluation on the terrain and on both sides of a snow ribbon."""

from pathlib import Path
import sys

import unreal

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "materials"))
from import_materials import Graph
from courtyard5_winter_supplied import ROOT as TEXTURE_ROOT, SETTINGS


ED = unreal.MaterialEditingLibrary
REVISION = "5"
REVISION_KEY = "PereulkiStreetSnowShading"
SOURCE_NAMES = {"lawn": "snow", "pavement": "asphalt"}
RESPONSE = {"lawn": (1., .73, .29), "pavement": (.67, .77, .23)}
FRESH_ALBEDO = {"lawn": (.13, .50, .53, .81), "pavement": (.12, .34, .41, .81)}


def node_value(graph, number):
    return graph.node("Constant", r=number)


def snow_albedo(graph, color, kind):
    dark, clean, packed, fresh = FRESH_ALBEDO[kind]
    return graph.custom("Snow reflectance with darker tracked details", 3, f"""
        float luma = dot(Surface,float3(.2126,.7152,.0722));
        float snow = smoothstep({dark},{clean},luma);
        float lifted = lerp({packed},{fresh},snow);
        float strength = smoothstep(.065,.195,luma);
        return Surface + max(lifted-luma,0.)*strength;
    """, Surface=color)


def build_surface(context, graph, kind, world, *, courtyard_freshness=False, calibrate=True):
    prefix, tile = SETTINGS[SOURCE_NAMES[kind]]
    uv = graph.custom("Shared world projection, " + kind, 2, """
        float2 p=World.xy*.01;
        float2 q=float2(dot(p,float2(.918,-.396)),dot(p,float2(.396,.918)));
        float2 warp=float2(sin(p.y*.81+p.x*.32)+cos(p.x*.48),
                           cos(p.x*.77-p.y*.34)+sin(p.y*.53))*.145;
        return (q+warp)/Tile;
    """, World=world, Tile=node_value(graph, tile))
    maps = {}
    for channel, sampler in (("Color", "COLOR"), ("NormalDX", "NORMAL"), ("Roughness", "MASKS")):
        filename = f"T_{prefix}_{channel}"
        asset = context.assets.load_asset(f"{TEXTURE_ROOT}/Textures/{filename}")
        if not isinstance(asset, unreal.Texture2D):
            raise RuntimeError(f"Missing supplied winter map {filename}")
        maps[channel] = graph.tex(filename, asset, uv, getattr(unreal.MaterialSamplerType, "SAMPLERTYPE_" + sampler))
    gain, floor, specular = RESPONSE[kind]
    color = graph.custom("Broad variation on " + kind, 3, """
        float2 p=World.xy*.01;
        float coarse=.51+.22*sin(dot(p,float2(.96,.61))+sin(p.y*.74))
                         +.18*sin(dot(p,float2(-1.74,2.10))+cos(p.x*.59));
        float shade=lerp(.83,1.11,saturate(coarse));
        return Cover*Gain*shade + .011;
    """, World=world, Cover=(maps["Color"], "RGB"), Gain=node_value(graph, gain))
    if calibrate:
        color = snow_albedo(graph, color, kind)
    if kind == "lawn" and courtyard_freshness:
        color = graph.custom("Fresh snow on the House 5 lawns", 3, """
            float2 p=World.xy*.01;
            float2 yard=abs(p-float2(13.5,18.75))-float2(20.,23.5);
            float2 wing=abs(p-float2(41.,-6.))-float2(14.5,9.5);
            float mask=max(1.-smoothstep(0.,8.,max(yard.x,yard.y)),
                           1.-smoothstep(0.,6.,max(wing.x,wing.y)));
            float brightness=dot(Previous,float3(.2126,.7152,.0722));
            float untouched=smoothstep(.24,.62,brightness);
            float3 fresh=float3(.768,.773,.775)*(.974+.025*sin(p.x*1.14+sin(p.y*.733))*cos(p.y*1.68));
            return lerp(Previous,max(Previous,fresh),mask*(.23+.46*untouched));
        """, World=world, Previous=color)
    roughness = graph.binary("Max", (maps["Roughness"], "R"), node_value(graph, floor))
    return color, roughness, (maps["NormalDX"], "RGB"), node_value(graph, specular)


def combine(graph, lawn, pavement, channels, index, dimensions):
    return graph.custom("Align the surface at each buried edge", dimensions,
                        "return lerp(Lawn,Pavement,Side);",
                        Lawn=lawn[index], Pavement=pavement[index], Side=(channels, "R"))


def material(context, path, kind):
    folder, name = path.rsplit("/", 1)
    context.assets.make_directory(folder)
    asset = context.assets.load_asset(path) if context.assets.does_asset_exist(path) else None
    revision = f"{REVISION}:{kind}"
    if asset and context.assets.get_metadata_tag(asset, REVISION_KEY) == revision:
        return asset
    if not asset:
        asset = unreal.AssetToolsHelpers.get_asset_tools().create_asset(name, folder, unreal.Material,
                                                                       unreal.MaterialFactoryNew())
    if not asset:
        raise RuntimeError(f"Unable to create {path}")
    for expression in list(ED.get_material_expressions(asset)):
        ED.delete_material_expression(asset, expression)
    asset.set_editor_property("blend_mode", unreal.BlendMode.BLEND_OPAQUE)
    asset.set_editor_property("tangent_space_normal", False)
    graph = Graph(asset, defer_outputs=True)
    world = graph.node("WorldPosition",
                       world_position_shader_offset=unreal.WorldPositionIncludedOffsets.WPT_EXCLUDE_ALL_SHADER_OFFSETS)
    flat = graph.node("Constant3Vector", constant=unreal.LinearColor(0, 0, 1, 1))
    base_normal = graph.transform(flat, "TANGENT", "WORLD")
    if kind == "ribbon":
        vertex = graph.node("VertexColor")
        sides = [build_surface(context, graph, side, world, courtyard_freshness=True)
                 for side in ("lawn", "pavement")]
        color, roughness, detail, specular = [combine(graph, *sides, vertex, i, dims)
                                             for i, dims in enumerate((3, 1, 3, 1))]
        color = graph.custom("Compacted snow and small deposits of road grit", 3, """
            float2 p=World.xy*.01;
            float varied=.78+.22*sin(dot(p,float2(11.2,6.3)))*cos(p.y*8.1);
            return lerp(Snow,float3(.28,.247,.215)*varied,Dirt);
        """, World=world, Snow=color, Dirt=(vertex, "B"))
    else:
        color, roughness, detail, specular = build_surface(context, graph, kind, world, courtyard_freshness=True)
    normal = graph.custom("Shared world-space microrelief along the join", 3, """
        float3 n=normalize(Base);
        float3 axis=abs(n.x)<.95 ? float3(1,0,0) : float3(0,1,0);
        float3 tangent=normalize(axis-n*dot(axis,n));
        float3 across=normalize(cross(n,tangent));
        return normalize((tangent*Detail.x+across*Detail.y)*.64 + n*Detail.z);
    """, Base=base_normal, Detail=detail)
    graph.output(color, "BASE_COLOR")
    graph.output(roughness, "ROUGHNESS")
    graph.output(normal, "NORMAL")
    graph.output(specular, "SPECULAR")
    graph.connect_outputs()
    ED.recompile_material(asset)
    context.assets.set_metadata_tag(asset, REVISION_KEY, revision)
    if not context.assets.save_loaded_asset(asset, False):
        raise RuntimeError(f"Unable to save {path}")
    return asset
