"""Use the same PBR evaluation on the terrain and on both sides of a snow ribbon."""

from pathlib import Path
import sys

import unreal

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "materials"))
from import_materials import Graph
from courtyard5_winter_supplied import ROOT as TEXTURE_ROOT, SETTINGS


ED = unreal.MaterialEditingLibrary
REVISION = "3"
REVISION_KEY = "PereulkiStreetSnowShading"
SOURCE_NAMES = {"lawn": "snow", "pavement": "asphalt"}
RESPONSE = {"lawn": (1., .73, .29), "pavement": (.67, .77, .23)}


def node_value(graph, number):
    return graph.node("Constant", r=number)


def build_surface(context, graph, kind, world):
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
    if kind in ("ribbon", "bank"):
        vertex = graph.node("VertexColor")
        sides = [build_surface(context, graph, side, world) for side in ("lawn", "pavement")]
        color, roughness, detail, specular = [combine(graph, *sides, vertex, i, dims)
                                             for i, dims in enumerate((3, 1, 3, 1))]
        color = graph.custom("Compacted snow and small deposits of road grit", 3, """
            float2 p=World.xy*.01;
            float varied=.78+.22*sin(dot(p,float2(11.2,6.3)))*cos(p.y*8.1);
            return lerp(Snow,float3(.28,.247,.215)*varied,Dirt);
        """, World=world, Snow=color, Dirt=(vertex, "B"))
        if kind == "bank":
            # The ground projection remains exact at the toe. Prints on the path
            # give way to compacted, granular snow as the drift rises.
            packed = graph.custom("Depth above the existing snow", 1,
                                  "return smoothstep(.030,.31,Depth);", Depth=(vertex, "G"))
            color = graph.custom("Weathered flakes in the body of the drift", 3, """
                float3 p=World*.01;
                float waves=sin(dot(p,float3(4.81,3.17,5.2))+sin(p.y*3.1+p.z*9.0))
                   *cos(dot(p,float3(-5.51,6.72,7.3)));
                float coarse=sin(dot(p,float3(13.7,-17.2,26.1)))*sin(dot(p,float3(19.61,7.19,-17.1)));
                float grain=sin(dot(p,float3(381,201,115)))*sin(dot(p,float3(-183,391,175)));
                float shade=.60 + .039*waves + .025*coarse + .010*grain;
                float3 crust=lerp(shade.xxx*float3(1,.996,.988),float3(.30,.273,.248),Dirt*.95);
                return lerp(Floor,crust,Packed);
            """, Floor=color, Packed=packed, Dirt=(vertex, "B"), World=world)
            detail = graph.custom("Microrelief in packed snow", 3, """
                float3 p=World*.01;
                float2 grain=float2(sin(dot(p,float3(168,76,132))),cos(dot(p,float3(-118,187,113))));
                float2 crust=.05*grain + .09*float2(sin(dot(p,float3(28.1,-13.7,11))),
                                                   cos(dot(p,float3(16.7,29.8,17))));
                return normalize(lerp(Original,float3(crust,1),Packed));
            """, Original=detail, Packed=packed, World=world)
    else:
        color, roughness, detail, specular = build_surface(context, graph, kind, world)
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
