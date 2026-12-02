"""Fresh snow on roofs and facade ledges, using the project's existing snow maps."""

import unreal

from street_snow_material import ED, Graph, build_surface


def make(context, folder):
    name = "M_House5_RaisedSnow"
    path = f"{folder}/{name}"
    key = "PereulkiRaisedSnowRevision"
    revision = "1"
    asset = context.assets.load_asset(path) if context.assets.does_asset_exist(path) else None
    if asset and context.assets.get_metadata_tag(asset, key) == revision:
        return asset
    if not asset:
        asset = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
            name, folder, unreal.Material, unreal.MaterialFactoryNew())
    if not asset:
        raise RuntimeError("Cannot create the building snow material")
    for expression in ED.get_material_expressions(asset):
        ED.delete_material_expression(asset, expression)
    graph = Graph(asset, defer_outputs=True)
    asset.set_editor_property("tangent_space_normal", False)
    world = graph.node("WorldPosition",
                       world_position_shader_offset=unreal.WorldPositionIncludedOffsets.WPT_EXCLUDE_ALL_SHADER_OFFSETS)
    projected = graph.custom("Fine grain of settled snow", 3, "return World*1.8;", World=world)
    cover, rough, detail, specular = build_surface(context, graph, "lawn", projected)
    vertex = graph.node("VertexColor")
    color = graph.custom("White granular snow and sheltered wind crust", 3, """
        float grit=sin(dot(World.xy,float2(2.51,1.77)))*sin(dot(World.xy,float2(-2.39,1.11)));
        return lerp(float3(.70,.72,.73)*(.97+.03*grit), Cover, .34 + saturate(Dirt)*.52);
    """, Cover=cover, Dirt=(vertex, "B"), World=world)
    flat = graph.node("Constant3Vector", constant=unreal.LinearColor(0, 0, 1, 1))
    face = graph.transform(flat, "TANGENT", "WORLD")
    normal = graph.custom("Subtle grains over the fitted roof normals", 3, """
        float3 n=normalize(Face);
        float3 axis=abs(n.x)<.95 ? float3(1,0,0) : float3(0,1,0);
        float3 s=normalize(axis-n*dot(axis,n));
        return normalize(n*Detail.z+(s*Detail.x+cross(n,s)*Detail.y)*.26);
    """, Face=face, Detail=detail)
    for output, node in (("BASE_COLOR", color), ("ROUGHNESS", rough),
                         ("SPECULAR", specular), ("NORMAL", normal)):
        graph.output(node, output)
    graph.connect_outputs()
    ED.recompile_material(asset)
    context.assets.set_metadata_tag(asset, key, revision)
    if not context.assets.save_loaded_asset(asset, False):
        raise RuntimeError("Cannot save the building snow material")
    return asset
