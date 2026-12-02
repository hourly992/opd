"""Give the existing Street sky shell an overcast winter layer."""

from pathlib import Path
import sys

import unreal

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "materials"))
from import_materials import Graph

FOLDER = "/Game/Pereulki/Courtyard5/Winter/Sky"
NAME = "M_WinterOvercast"
MATERIAL = FOLDER + "/" + NAME
EDITOR = unreal.MaterialEditingLibrary

CLOUD_COLOR = """
float3 dir=normalize(-View);
float height=saturate(dir.z);
float2 plane=dir.xy/max(dir.z+.31,.25);
float2 p=plane*float2(1.06,1.80)+float2(7.21,3.37);
float signal=0;
float amplitude=.56;
[unroll] for (int level=0;level<4;++level)
{
    float2 cell=floor(p);
    float2 f=frac(p);
    f=f*f*(3-2*f);
    // Sample the identical lattice coordinate from both cells that share it.
    float4 gx=cell.x+float4(0,1,0,1);
    float4 gy=cell.y+float4(0,0,1,1);
    precise float4 lattice=gx*39.346+gy*12.137;
    float4 h=frac(sin(lattice)*43758.5453);
    signal+=amplitude*lerp(lerp(h.x,h.y,f.x),lerp(h.z,h.w,f.x),f.y);
    p=float2(.86*p.x-.51*p.y,.51*p.x+.86*p.y)*2.12+float2(2.6,-1.8);
    amplitude*=.49;
}
float bank=smoothstep(.31,.75,signal);
float horizon=1-smoothstep(.015,.47,height);
float horizonFade=smoothstep(-.075,.07,dir.z);
float shade=lerp(.74,1.10,bank)*lerp(.92,1.14,horizon);
shade=lerp(.83,shade,horizonFade);
float3 day=shade*float3(.980,.991,1)*460;
float3 twilight=shade*float3(.93,.962,1)*33;
float3 night=shade*float3(.69,.78,.92)*.26;
return lerp(lerp(twilight,day,saturate(Daylight)),night,saturate(Night));
"""


def apply(context):
    shells = [a for a in context.actors.get_all_level_actors()
              if a.actor_has_tag("Pereulki.Stars")]
    if len(shells) != 1:
        raise RuntimeError(f"Expected one existing sky shell, found {len(shells)}")
    shell = shells[0].get_component_by_class(unreal.StaticMeshComponent)
    if not shell or shell.get_num_materials() != 1:
        raise RuntimeError("The original sky shell lacks its dedicated material slot")
    context.assets.make_directory(FOLDER)
    asset = context.assets.load_asset(MATERIAL) if context.assets.does_asset_exist(MATERIAL) else None
    if not asset:
        asset = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
            NAME, FOLDER, unreal.Material, unreal.MaterialFactoryNew())
    if not asset:
        raise RuntimeError("Failed to create the winter sky material")
    for expression in list(EDITOR.get_material_expressions(asset)):
        EDITOR.delete_material_expression(asset, expression)
    asset.set_editor_property("blend_mode", unreal.BlendMode.BLEND_OPAQUE)
    asset.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
    asset.set_editor_property("two_sided", True)
    asset.set_editor_property("is_sky", True)
    graph = Graph(asset, defer_outputs=True)
    color = graph.custom("Overcast stratus lit from above", 3, CLOUD_COLOR,
                         View=graph.node("CameraVectorWS"), Daylight=graph.scalar("Daylight", 1.0),
                         Night=graph.scalar("NightBlend", 0.0))
    graph.output(color, "EMISSIVE_COLOR")
    graph.connect_outputs()
    EDITOR.recompile_material(asset)
    if not context.assets.save_loaded_asset(asset, False):
        raise RuntimeError(f"Could not save {MATERIAL}")
    shell.modify()
    shell.set_material(0, asset)
    return {"shell": shells[0].get_name(), "material": asset.get_path_name(),
            "procedural_cloud_layers": 4, "real_time_sky_capture": True}
