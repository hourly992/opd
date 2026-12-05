"""Use one opaque snow surface on the House 5 ground, curbs and piles."""

from hashlib import sha256

import unreal

from house5_snow_join_geometry import FIELD_MIN, FIELD_SPAN
from house5_snow_material import ROLES, TEXTURES
from street_snow_material import ED, Graph, build_surface, combine, node_value, snow_albedo


FOLDER = "/Game/Pereulki/Courtyard5/SnowJoin"
FIELD = f"{FOLDER}/T_House5SnowJoin"
NAMES = {"body": "M_House5Snow", "lawn": "M_House5Snow_Lawn",
         "pavement": "M_House5Snow_Paving", "ribbon": "M_House5Snow_Approach"}
STAMP = "PereulkiHouse5SnowJoin"
REVISION = "2"


def save(context, asset):
    if not context.assets.save_loaded_asset(asset, False):
        raise RuntimeError(f"Unable to save {asset.get_path_name()}")


def texture(context, path):
    value = context.assets.load_asset(path)
    if not isinstance(value, unreal.Texture2D):
        raise RuntimeError(f"Missing snow texture {path}")
    return value


def load_field(context, filename):
    digest = sha256(filename.read_bytes()).hexdigest()
    existing = context.assets.does_asset_exist(FIELD)
    if existing:
        asset = texture(context, FIELD)
        if context.assets.get_metadata_tag(asset, STAMP) == digest:
            return asset
    task = unreal.AssetImportTask()
    for key, value in {"filename": str(filename), "destination_name": FIELD.split("/")[-1],
                       "destination_path": FOLDER, "automated": True, "replace_existing": existing}.items():
        task.set_editor_property(key, value)
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
    asset = next((value for value in task.get_objects() if isinstance(value, unreal.Texture2D)), None)
    if not asset:
        raise RuntimeError("The House 5 coverage texture did not import.")
    asset.set_editor_property("srgb", False)
    asset.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_VECTOR_DISPLACEMENTMAP)
    asset.set_editor_property("mip_gen_settings", unreal.TextureMipGenSettings.TMGS_NO_MIPMAPS)
    asset.set_editor_property("address_x", unreal.TextureAddress.TA_CLAMP)
    asset.set_editor_property("address_y", unreal.TextureAddress.TA_CLAMP)
    context.assets.set_metadata_tag(asset, STAMP, digest)
    save(context, asset)
    return asset


def world_normal(graph, face, grains, strength):
    return graph.custom("Snow microrelief in world coordinates", 3, """
        float3 n = normalize(Face);
        float3 ref = abs(n.x) < .95 ? float3(1,0,0) : float3(0,1,0);
        float3 u = normalize(ref - n * dot(n,ref));
        float3 v = cross(n,u);
        return normalize(n * Detail.z + Strength * (u * Detail.x + v * Detail.y));
    """, Face=face, Detail=grains, Strength=strength)


def clean_snow(context, graph, world, face):
    coordinates = graph.custom("Shared snow grain scale on ground and drifts", 2, """
        float2 p = World.xy * .01;
        float2 q = p * 2.02;
        return q + .27 * float2(sin(p.y * 1.9 + p.x * .63), cos(p.x * 2.4 - p.y));
    """, World=world)
    uv = graph.custom("Clean patch of the snow scan", 2, """
        float2 mir = 1. - abs(frac(Q * .5) * 2. - 1.);
        return float2(.221,.134) + float2(.177,.180) * mir;
    """, Q=coordinates)
    samples = {role: graph.tex("CleanSnow" + role, texture(context, TEXTURES[role]), uv,
                                getattr(unreal.MaterialSamplerType, "SAMPLERTYPE_" + sampler))
               for role, sampler in ROLES.items()}
    color = graph.custom("Same snow reflectance on each surface", 3, """
        float2 p = World.xy * .01;
        float grain = saturate(dot(Scan, float3(.2126,.7152,.0722)));
        float wind = .979 + .044 * sin(p.x*1.52 + cos(p.y*.91)) * sin(p.y*1.61 - .46*p.x)
                          + .021 * sin(dot(p,float2(5.18,7.53))) * cos(dot(p,float2(7.86,-6.27)));
        float variation = .82 + .25 * smoothstep(.29,.83,grain);
        return float3(.728,.739,.743) * variation * wind;
    """, World=world, Scan=(samples["BaseColor"], "RGB"))
    rough = graph.custom("Matte snow crystals", 1, "return .83 + .13 * Crystal;",
                         Crystal=(samples["Roughness"], "R"))
    grains = graph.custom("Keep normal-map direction at mirrored UV joins", 3, """
        float2 dir = 1. - 2. * step(1., frac(Q*.5)*2.);
        return float3(Scan.xy*dir, Scan.z);
    """, Scan=(samples["Normal"], "RGB"), Q=coordinates)
    normal = world_normal(graph, face, grains, node_value(graph, .51))
    return color, rough, normal, node_value(graph, .24)


def original_snow(context, graph, kind, world, face, *, calibrate=True):
    width = (3, 1, 3, 1)
    if kind == "ribbon":
        vertex = graph.node("VertexColor")
        lawn, paving = [build_surface(context, graph, name, world, courtyard_freshness=True, calibrate=calibrate)
                        for name in ("lawn", "pavement")]
        color, rough, detail, specular = [combine(graph, lawn, paving, vertex, index, dimension)
                                         for index, dimension in enumerate(width)]
        color = graph.custom("Retain the surrounding Street snow", 3, """
            float2 p=World.xy*.01;
            float varied=.78+.22*sin(dot(p,float2(11.2,6.3)))*cos(p.y*8.1);
            return lerp(Snow,float3(.28,.247,.215)*varied,Dirt);
        """, World=world, Snow=color, Dirt=(vertex, "B"))
    else:
        color, rough, detail, specular = build_surface(context, graph, kind, world, courtyard_freshness=True,
                                                      calibrate=calibrate)
    return color, rough, world_normal(graph, face, detail, node_value(graph, .64)), specular


def make_material(context, kind, field):
    name = NAMES[kind]
    path = f"{FOLDER}/{name}"
    asset = context.assets.load_asset(path) if context.assets.does_asset_exist(path) else (
        unreal.AssetToolsHelpers.get_asset_tools().create_asset(name, FOLDER, unreal.Material, unreal.MaterialFactoryNew()))
    if not asset:
        raise RuntimeError(f"Could not create {path}")
    revision = REVISION if kind == "body" else "3"
    if context.assets.get_metadata_tag(asset, STAMP) == revision:
        return asset
    for expression in list(ED.get_material_expressions(asset)):
        ED.delete_material_expression(asset, expression)
    asset.set_editor_property("blend_mode", unreal.BlendMode.BLEND_OPAQUE)
    asset.set_editor_property("tangent_space_normal", False)
    graph = Graph(asset, defer_outputs=True)
    world = graph.node("WorldPosition",
                       world_position_shader_offset=unreal.WorldPositionIncludedOffsets.WPT_EXCLUDE_ALL_SHADER_OFFSETS)
    face = graph.transform(graph.node("Constant3Vector", constant=unreal.LinearColor(0, 0, 1, 1)), "TANGENT", "WORLD")
    snow = clean_snow(context, graph, world, face)
    if kind != "body":
        coords = graph.custom("Local snow coverage and clear contacts", 2,
                              f"return (World.xy*.01 - float2({FIELD_MIN[0]},{FIELD_MIN[1]}))/{FIELD_SPAN};",
                              World=world)
        scope = graph.tex("House5Scope", field, coords, unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR)
        original = original_snow(context, graph, kind, world, face, calibrate=False)
        if kind in ("pavement", "ribbon"):
            # Keep the existing footsteps legible in the centre of paths. Their reflectance
            # and normal both converge to the same snow at the buried edges.
            weight = (scope, "G")
            color = graph.custom("Footprints in packed snow", 3, """
                float step = dot(Tracked, float3(.2126,.7152,.0722));
                return Snow * (1.-.30 * Wear * (1.-smoothstep(.15,.55,step)));
            """, Snow=snow[0], Tracked=original[0], Wear=weight)
            normal = graph.custom("Soft impressions on walked snow", 3, """
                return normalize(lerp(Fresh, Tracked, Wear * .45));
            """, Fresh=snow[2], Tracked=original[2], Wear=weight)
            snow = (color, snow[1], normal, snow[3])
        # A few long walkway meshes use this material even outside the courtyard mask.
        # Restore the common snow reflectance there and preserve the authored centre.
        outer_kind = "lawn" if kind == "lawn" else "pavement"
        outside = (snow_albedo(graph, original[0], outer_kind), *original[1:])
        lerp = "return lerp(Original, Fresh, Scope);"
        normal_lerp = "return normalize(lerp(Original, Fresh, Scope));"
        snow = tuple(graph.custom("Blend into the surrounding map outside House 5", width, code,
                                  Fresh=fresh, Original=old, Scope=(scope, "R"))
                     for width, code, fresh, old in zip((3, 1, 3, 1), (lerp, lerp, normal_lerp, lerp), snow, outside))
    for output, node in zip(("BASE_COLOR", "ROUGHNESS", "NORMAL", "SPECULAR"), snow):
        graph.output(node, output)
    graph.connect_outputs()
    ED.recompile_material(asset)
    context.assets.set_metadata_tag(asset, STAMP, revision)
    save(context, asset)
    return asset


def build_materials(context, filename):
    context.assets.make_directory(FOLDER)
    field = load_field(context, filename)
    return {kind: make_material(context, kind, field) for kind in NAMES}
