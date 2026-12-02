"""Use snow-only scans for the shaped drifts and the raised snow on the houses."""

import unreal

from street_snow_material import ED, Graph, node_value


SNOW_SCAN = "/Game/Pereulki/StreetSnow/Scans/SnowPile"
ROLES = {"BaseColor": "COLOR", "Normal": "NORMAL", "Roughness": "MASKS"}
TEXTURES = {role: f"{SNOW_SCAN}/T_SnowPile_{role}" for role in ROLES}
DITHER = "/Engine/Functions/Engine_MaterialFunctions02/Utility/DitherTemporalAA.DitherTemporalAA"


def used_snow_textures(asset):
    return sorted({node.get_editor_property("texture").get_path_name().rsplit(".", 1)[0]
                   for node in ED.get_material_expressions(asset)
                   if isinstance(node, unreal.MaterialExpressionTextureSampleParameter2D)
                   and node.get_editor_property("texture")})


def make(context, folder, kind):
    name = "M_House5_PackedSnow" if kind == "bank" else "M_House5_RaisedSnow"
    path = f"{folder}/{name}"
    key = "PereulkiHouse5VolumeSnow"
    revision = f"{3 if kind == 'bank' else 1}:{kind}"
    asset = context.assets.load_asset(path) if context.assets.does_asset_exist(path) else None
    if asset and context.assets.get_metadata_tag(asset, key) == revision:
        return asset
    textures = {}
    for role, source in TEXTURES.items():
        texture = context.assets.load_asset(source)
        if not isinstance(texture, unreal.Texture2D):
            raise RuntimeError(f"Import the supplied Snow Pile scan before creating {path}: {source}")
        textures[role] = texture
    if not asset:
        asset = unreal.AssetToolsHelpers.get_asset_tools().create_asset(name, folder, unreal.Material,
                                                                       unreal.MaterialFactoryNew())
    if not asset:
        raise RuntimeError(f"Could not create {path}")
    for expression in list(ED.get_material_expressions(asset)):
        ED.delete_material_expression(asset, expression)
    graph = Graph(asset, defer_outputs=True)
    if kind == "bank":
        asset.set_editor_property("blend_mode", unreal.BlendMode.BLEND_MASKED)
    asset.set_editor_property("tangent_space_normal", True)
    world = graph.node("WorldPosition",
                       world_position_shader_offset=unreal.WorldPositionIncludedOffsets.WPT_EXCLUDE_ALL_SHADER_OFFSETS)
    metric = graph.custom("Snow over the measured surface distance", 2, "return UV * Density;",
                          UV=graph.node("TextureCoordinate"), Density=node_value(graph, 1.16 if kind == "bank" else 1.18))
    scan_uv = graph.custom("A clean area of the original snow deposit", 2, """
        float2 folded=1.-abs(frac(Coord*.5)*2.-1.);
        return float2(.221,.134)+float2(.177,.180)*folded;
    """, Coord=metric)
    scan = {role: graph.tex("DepositedSnow" + role, texture, scan_uv,
                            getattr(unreal.MaterialSamplerType, "SAMPLERTYPE_" + ROLES[role]))
            for role, texture in textures.items()}
    vertex = graph.node("VertexColor")
    color = graph.custom("Packed grains and a narrow contact with the path", 3, """
        float3 p=World*.01;
        float grain=clamp(dot(Scan,float3(.2126,.7152,.0722))/.76,.67,1.12);
        float shape=.985+.025*sin(dot(p,float3(2.84,-2.16,4.35))+cos(p.y*2.9))
                            *sin(dot(p,float3(-1.73,3.61,2.14)));
        float3 fresh=float3(.768,.773,.775)*shape*lerp(1.,grain,.74);
        float snowDirt=saturate(Dirt)*(.53+.47*sin(p.x*11.+cos(p.z*15.))*sin(p.y*12.3-p.z*7.9));
        fresh*=1.-snowDirt*.18;
        float contact=(1.-smoothstep(.052,.255,Depth))*Hard*Bank;
        float3 compacted=float3(.434,.443,.45)*lerp(1.,grain,.48);
        return lerp(fresh,compacted,contact*.91);
    """, World=world, Scan=(scan["BaseColor"], "RGB"), Dirt=(vertex, "B"),
                          Hard=(vertex, "R"), Depth=(vertex, "G"), Bank=node_value(graph, float(kind == "bank")))
    rough = graph.custom("Matte snow crystals", 1, "return clamp(.54+Scan*.40+Dirt*.03,.76,.96);",
                         Scan=(scan["Roughness"], "R"), Dirt=(vertex, "B"))
    normal = graph.custom("Measured snow grains without stretched imprints", 3, """
        float2 orientation=1.-2.*step(1.,frac(Coord*.5)*2.);
        return normalize(float3(Scan.xy*orientation*Strength,Scan.z));
    """, Scan=(scan["Normal"], "RGB"), Coord=metric, Strength=node_value(graph, .60 if kind == "bank" else .62))
    for output, node in (("BASE_COLOR", color), ("ROUGHNESS", rough), ("NORMAL", normal),
                         ("SPECULAR", node_value(graph, .26))):
        graph.output(node, output)
    if kind == "bank":
        coverage = graph.custom("Feather only the thin skirt into the existing snow", 1, """
            float2 p=World.xy*.01;
            float breakup=.004*sin(p.x*22.2+cos(p.y*18.6))*sin(p.y*23.4)
                         +.003*sin(p.x*47.7-p.y*29.1);
            return smoothstep(.027,.151+.017*Hard,Depth*1.45+breakup);
        """, World=world, Depth=(vertex, "G"), Hard=(vertex, "R"))
        feather = graph.node("MaterialFunctionCall")
        dither = unreal.load_object(None, DITHER)
        if not dither:
            raise RuntimeError(f"Missing built-in temporal feather {DITHER}")
        feather.set_material_function(dither)
        graph.link(coverage, feather, "Alpha Threshold")
        graph.output(feather, "OPACITY_MASK")
    graph.connect_outputs()
    ED.recompile_material(asset)
    context.assets.set_metadata_tag(asset, key, revision)
    if not context.assets.save_loaded_asset(asset, False):
        raise RuntimeError(f"Could not save {path}")
    return asset
