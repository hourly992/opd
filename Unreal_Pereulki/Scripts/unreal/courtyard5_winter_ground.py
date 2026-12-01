"""Snow, road treatment, and plowed edges for the existing House 5 ground."""

from hashlib import sha1, sha256
import json
from pathlib import Path
import sys

import unreal

from courtyard5_winter_field import FIELD_MIN, FIELD_SPAN, make as make_proximity
import courtyard5_winter_supplied as supplied

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "materials"))
from import_materials import Graph


DESTINATION = "/Game/Pereulki/Courtyard5/Winter/Ground"
ORIGINAL_TAG = "Courtyard5WinterGroundOriginal"
REVISION_TAG = "Courtyard5WinterGroundRevision"
REVISION = "3"
FIELD_TAG = "Courtyard5SnowProximitySHA256"
EDITOR = unreal.MaterialEditingLibrary
FACTORY = unreal.AssetToolsHelpers.get_asset_tools()

LAWN_SLOTS = {
    "148822048": ("Grass", "Lawn ground"),
    "1934349764": ("Газон -1_-1", "Lawn ground"),
    "304104916": ("Газон 0_-1", "Lawn ground"),
    "489684680": ("Газон -1_0", "Lawn ground"),
    "1121939675": ("Газон 0_0", "Lawn ground"),
    "1782999738": ("Накрывки отдельными блоками и грунт · 2", "Court 7 island autumn"),
}
MAINTAINED_DRIVEWAYS = {
    "372265247", "1662765826", "2022198860", "1650301844", "1363887925", "1341107362", "901801881",
}
ADJACENT_ASPHALT = {
    "736707031": {"ReferenceServiceAsphalt": "road"},
    **{key: {"MappedParkingAsphalt": "asphalt"} for key in MAINTAINED_DRIVEWAYS},
}
LAYER_NAME = "House 5 winter limits in local world coordinates"
LAYER = "float3 p=World*.01; return 1-smoothstep(.90,1.055,length((p.xy-float2(3,0))/float2(53,50)));"
FIELD_COORDS_NAME = "Original hardscape and plinth coordinates"
FIELD_COORDS = f"return (World.xy * 0.01 - ({FIELD_MIN:.1f})) / {FIELD_SPAN:.1f};"
SNOW_NAME = "Snow drift, grit at paving and plinth"

# Performs real-valued world noise on three scales. Broad drifts retain a
# continuous snow layer and small salt/grit variation persists at walking distance.
SNOW = """
float2 p=World.xy*.01;
float2 warp=float2(sin(p.y*.51)+cos(p.x*.43),cos(p.x*.49)-sin(p.y*.38))*.20;
float frequency=.55;
float3 noise=float3(0,0,0);
[unroll] for(int i=0;i<3;i++) {
    float2 q=(p+warp)*frequency;
    float2 c=floor(q), f=frac(q);
    f=f*f*(3-2*f);
    float2 hashAxis=float2(123.1,317.7);
    float4 corners=float4(dot(c,hashAxis),dot(c+float2(1,0),hashAxis),
                          dot(c+float2(0,1),hashAxis),dot(c+float2(1,1),hashAxis));
    float4 h=frac(sin(corners+17.0)*43758.5453);
    noise[i]=lerp(lerp(h.x,h.y,f.x),lerp(h.z,h.w,f.x),f.y);
    frequency*=4.7;
}
float road=clamp(Proximity.r,0,1)*2.5;
float wall=clamp(Proximity.g,0,1)*2.5;
float terrain=.012+(noise.x-.5)*.24+(noise.y-.5)*.13;
float jagged=(noise.x-.5)*.48+(noise.y-.5)*.46+(noise.z-.5)*.10;
float roadRim=1-smoothstep(.06,.96,road+jagged);
float wallRim=1-smoothstep(.04,.66,wall+jagged*.66);
float grit=max(roadRim,wallRim*.75);
float disturbed=smoothstep(.38,.76,noise.x*.30+noise.y*.45+noise.z*.25);
float icyDrifts=smoothstep(.57,.84,noise.x*.53+noise.y*.42+noise.z*.05);
float3 clean=float3(.742,.793,.843)*(1+terrain+(noise.z-.5)*.075);
float3 compact=float3(.401,.467,.529)*(1+(noise.y-.45)*.30);
float3 salt=float3(.231,.211,.185)*(1+(noise.z-.46)*.40);
float rim=grit*(.54+.43*disturbed);
float3 snow=lerp(clean,compact,saturate(rim+.22*icyDrifts));
snow=lerp(snow,salt,grit*(.12+.66*disturbed));
return float4(snow,saturate(.92-.19*grit-.10*icyDrifts-.036*noise.y));
"""

SNOW_NORMAL = """
float2 p=World.xy;
float2 q=p*.041;
float2 swell=float2(cos(q.x+sin(q.y*.7)),sin(q.y+cos(q.x*.62)))*.028;
float2 ridges=float2(cos(p.x*.125+sin(p.y*.094)),sin(p.y*.142+cos(p.x*.122)))*.024;
float2 grain=float2(cos(p.x*.77+p.y*.212),sin(p.y*.803-p.x*.447));
float footprint=max(length(ddx(p)),length(ddy(p)));
return normalize(float3(swell+ridges+grain*.035*(1-smoothstep(3,10,footprint)),1));
"""

HARDSCAPE = """
float2 p=World.xy*.01;
float2 q=p*float2(3.2,2.4);
float grain=frac(sin(dot(floor(p*15),float2(113.7,67.1)))*43758.5453);
float uneven=sin(q.x+sin(q.y*.32))*cos(q.y+sin(q.x*.47))*.5+.5;
float seam=smoothstep(.49,.84,uneven*.75+grain*.25);
float drift=Proximity.b*(1-smoothstep(.015,.095,Proximity.r)) * smoothstep(.57,.84,uneven);
float frost=Kind<.5 ? .028+.047*seam+.064*drift : Kind<1.5 ? .031+.059*seam+.094*drift : .054+.084*seam+.14*drift;
float tint=1.01-.063*uneven+.035*grain;
float3 clean=Original.rgb*tint*float3(.994,1.011,1.033);
float3 salt=Kind<.5?float3(.245,.263,.284):float3(.46,.484,.511);
if(Kind>1.5) salt=float3(.536,.572,.617);
float3 color=lerp(clean,salt,frost);
float roughness=max(Rough,Kind<.5?.815+.056*seam:Kind<1.5?.79+.035*seam:.78+.039*seam);
return float4(lerp(Original.rgb,color,Area),lerp(Rough,roughness,Area));
"""


def load_proximity(context):
    path=f"{DESTINATION}/T_House5SnowProximity"
    transfer=context.project / "Transfer"
    filename=transfer / "Courtyard5" / "Winter" / "House5SnowProximity.png"
    if not filename.is_file():
        filename,_=make_proximity(transfer)
    digest=sha256(filename.read_bytes()).hexdigest()
    existing=context.assets.load_asset(path) if context.assets.does_asset_exist(path) else None
    if existing is not None and context.assets.get_metadata_tag(existing,FIELD_TAG)==digest:
        return existing
    task=unreal.AssetImportTask()
    for key,value in (("filename",str(filename)),("destination_path",DESTINATION),("destination_name", "T_House5SnowProximity"),
                      ("automated",True),("save",False),("replace_existing",existing is not None)):
        task.set_editor_property(key,value)
    FACTORY.import_asset_tasks([task])
    texture=next((asset for asset in task.get_objects() if isinstance(asset, unreal.Texture2D)),None)
    if texture is None:
        raise RuntimeError(f"Could not import snow proximity field from {filename}")
    texture.set_editor_property("srgb",False)
    texture.set_editor_property("compression_settings",unreal.TextureCompressionSettings.TC_VECTOR_DISPLACEMENTMAP)
    texture.set_editor_property("mip_gen_settings",unreal.TextureMipGenSettings.TMGS_NO_MIPMAPS)
    texture.set_editor_property("address_x",unreal.TextureAddress.TA_CLAMP)
    texture.set_editor_property("address_y",unreal.TextureAddress.TA_CLAMP)
    context.assets.set_metadata_tag(texture,FIELD_TAG,digest)
    save(context,texture)
    return texture


def save(context, asset):
    if not context.assets.save_loaded_asset(asset, only_if_is_dirty=False):
        raise RuntimeError(f"Could not save {asset.get_path_name()}")


def original_input(material, key, *, optional=None):
    prop=getattr(unreal.MaterialProperty,f"MP_{key}")
    node=EDITOR.get_material_property_input_node(material,prop)
    if node is not None:
        return node,EDITOR.get_material_property_input_node_output_name(material,prop)
    if optional is None:
        raise RuntimeError(f"Expected a {key} input in {material.get_path_name()}")
    return optional


def mask(graph,node,channels):
    result=graph.node("ComponentMask",**{name:name in channels for name in "rgba"})
    graph.link(node,result,"")
    return result


def add_winter_graph(material,kind,field_texture):
    graph=Graph(material,defer_outputs=True)
    world=graph.node("WorldPosition",world_position_shader_offset=unreal.WorldPositionIncludedOffsets.WPT_EXCLUDE_ALL_SHADER_OFFSETS)
    uv=graph.custom(FIELD_COORDS_NAME,2,FIELD_COORDS,World=world)
    field=graph.tex("WDistanceField",field_texture,uv,unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR)
    area=graph.custom(LAYER_NAME,1,LAYER,World=world)
    base=original_input(material,"BASE_COLOR")
    rough=original_input(material,"ROUGHNESS")
    rough_target=graph.node("Constant",r=.29 if kind=="snow" else .23 if kind=="asphalt" else .34)
    specular=original_input(material,"SPECULAR",optional=graph.node("Constant",r=.5))
    graph.output(graph.custom("Winter dielectric specular response",1,
                              "return lerp(Spec,min(Target,Spec),Area);",Spec=specular,Target=rough_target,Area=area),"SPECULAR")
    if kind=="snow":
        snow=graph.custom(SNOW_NAME,4,SNOW,World=world,Proximity=(field,"RGB"))
        graph.output(graph.custom("Snow over original lawn texture",3,
                                  "return lerp(Source.rgb,Winter.rgb,Area);",Source=base,Winter=mask(graph,snow,"rgb"),Area=area),"BASE_COLOR")
        graph.output(graph.custom("Snow roughness over original turf",1,
                                  "return lerp(Source,Winter,Area);",Source=rough,Winter=mask(graph,snow,"a"),Area=area),"ROUGHNESS")
        flat=graph.node("Constant3Vector",constant=unreal.LinearColor(0,0,1,1))
        normal=original_input(material,"NORMAL",optional=flat)
        snow_normal=graph.custom("Shallow windpacked drifts, filtered at distance",3,SNOW_NORMAL,World=world)
        graph.output(graph.custom("Snow normal without geometric displacement",3,
                                  "return normalize(lerp(Source,Winter,Area));",Source=normal,Winter=snow_normal,Area=area),"NORMAL")
    else:
        selector=graph.node("Constant",r=float(("asphalt","pavers","curb").index(kind)))
        layer=graph.custom("Plowed asphalt and salt at road edges",4,HARDSCAPE,World=world,Proximity=(field,"RGB"),
                           Original=base,Rough=rough,Area=area,Kind=selector)
        graph.output(mask(graph,layer,"rgb"),"BASE_COLOR")
        graph.output(mask(graph,layer,"a"),"ROUGHNESS")
    graph.connect_outputs()


def update_master(context, master, kind):
    if not isinstance(master, unreal.Material) or not master.get_path_name().startswith(f"{DESTINATION}/"):
        raise RuntimeError(f"Unexpected winter ground master for {kind}: {master}")
    if context.assets.get_metadata_tag(master,REVISION_TAG)==REVISION:
        return
    expected={FIELD_COORDS_NAME:FIELD_COORDS,LAYER_NAME:LAYER}
    if kind=="snow":
        expected[SNOW_NAME]=SNOW
    nodes={node.get_editor_property("description"):node for node in EDITOR.get_material_expressions(master)
           if isinstance(node,unreal.MaterialExpressionCustom)}
    for name,code in expected.items():
        if name not in nodes:
            raise RuntimeError(f"Missing expression {name} in {master.get_path_name()}")
        nodes[name].set_editor_property("code",code)
    EDITOR.recompile_material(master)
    context.assets.set_metadata_tag(master,REVISION_TAG,REVISION)
    save(context,master)


def variant(context,source,kind,texture):
    if source.get_path_name().startswith(f"{DESTINATION}/"):
        update_master(context,source.get_editor_property("parent"),kind)
        return source
    if not isinstance(source,unreal.MaterialInstanceConstant):
        raise RuntimeError(f"Expected a source instance for {source.get_path_name()}")
    key=sha1(source.get_path_name().encode()).hexdigest()[:10]
    path=f"{DESTINATION}/MI_Winter_{source.get_name().removeprefix('MI_')}_{kind}_{key}"
    if context.assets.does_asset_exist(path):
        loaded=context.assets.load_asset(path)
        if context.assets.get_metadata_tag(loaded,ORIGINAL_TAG)!=source.get_path_name():
            raise RuntimeError(f"Material destination conflict at {path}")
        update_master(context,loaded.get_editor_property("parent"),kind)
        return loaded
    parent=source.get_editor_property("parent")
    if not isinstance(parent,unreal.Material):
        raise RuntimeError(f"Expected a source master for {source.get_path_name()}")
    parent_key=sha1(parent.get_path_name().encode()).hexdigest()[:12]
    master_path=f"{DESTINATION}/M_C5Winter_{kind}_{parent_key}"
    if context.assets.does_asset_exist(master_path):
        master=context.assets.load_asset(master_path)
    else:
        master=context.assets.duplicate_asset(parent.get_path_name(),master_path)
        if not master:
            raise RuntimeError(f"Cannot duplicate {master_path}")
        add_winter_graph(master,kind,texture)
    update_master(context,master,kind)
    item=context.assets.duplicate_asset(source.get_path_name(),path)
    if not item:
        raise RuntimeError(f"Cannot duplicate {path}")
    EDITOR.set_material_instance_parent(item,master)
    EDITOR.update_material_instance(item)
    context.assets.set_metadata_tag(item,ORIGINAL_TAG,source.get_path_name())
    save(context,item)
    return item


def selected_slots(context,actors):
    from courtyard5_surfaces import SOURCE_SURFACES

    source=context.project/"Transfer"/"Data"
    scene=json.loads((source/"street.json").read_text(encoding="utf-8-sig"))
    specs=json.loads((source/"materials.json").read_text(encoding="utf-8-sig"))
    materials={row["id"]:row["name"] for row in specs["materials"]}
    meshes={row["id"]:row for row in scene["meshes"]}
    report=context.project/"Reports"/"StreetImport.json"
    if not report.is_file():
        report=context.project/"Saved"/"StreetImport.json"
    lookup=json.loads(report.read_text(encoding="utf-8-sig"))["actors"]
    selections={**SOURCE_SURFACES,**{key:(title,{material:"snow"}) for key,(title,material) in LAWN_SLOTS.items()}}
    road_title, road_materials = selections["438453743"]
    selections["438453743"] = (road_title, {material: "road" for material in road_materials})
    matched=set()
    for row in scene["instances"]:
        key=row["id"].rsplit("-",2)[1]
        if key not in selections and key not in ADJACENT_ASPHALT:
            continue
        if not row["active"] or not row["enabled"] or row["lodLevel"]>0:
            continue
        name,kinds=selections[key] if key in selections else (row["name"], ADJACENT_ASPHALT[key])
        if row["name"]!=name:
            raise RuntimeError(f"Unexpected source renderer for {key}")
        placement=lookup[row["id"]]
        component=actors[placement["actor"]].get_component_by_class(unreal.StaticMeshComponent)
        submesh=meshes[row["mesh"]]["submeshes"]
        slots=[(i,kinds[materials[mid]]) for i,mid in enumerate(row["materials"])
               if i<len(submesh) and submesh[i]["indexCount"] and materials.get(mid) in kinds]
        if not component or not slots or max(index for index,_ in slots)>=component.get_num_materials() or "instance" in placement:
            raise RuntimeError(f"Missing original ground slots on {name}")
        matched.add(key)
        for index,kind in slots:
            yield (component,index,kind,name)
    missing = selections.keys() | ADJACENT_ASPHALT.keys()
    if missing != matched:
        raise RuntimeError(f"Missing original winter ground renderers: {sorted(missing-matched)}")


def apply(context):
    context.assets.make_directory(DESTINATION)
    texture=load_proximity(context)
    supplied_maps = supplied.import_maps(context)
    actors={str(actor.get_name()):actor for actor in context.actors.get_all_level_actors()}
    applied=[]
    cache={}
    for component,index,kind,label in selected_slots(context,actors):
        old=component.get_material(index)
        if old is None:
            raise RuntimeError(f"Missing native input material {label} slot {index}")
        source = supplied.original(context, old)
        key=source.get_path_name(),kind
        if key not in cache:
            base = variant(context, source, "asphalt" if kind == "road" else kind, texture)
            cache[key] = supplied.variant(context, base, kind, supplied_maps, LAYER, FIELD_COORDS, texture)
        result=cache[key]
        if result!=old:
            component.modify()
            component.set_material(index,result)
        applied.append({"actor":label,"slot":index,"kind":kind,"material":result.get_path_name()})
    snowfall=sum(record["kind"]=="snow" for record in applied)
    if snowfall!=len(LAWN_SLOTS) or len(applied)<20:
        raise RuntimeError(f"Unexpected winter ground scope: {len(applied)} slots, {snowfall} lawns")
    unreal.log(f"PEREULKI_COURTYARD5_WINTER_GROUND slots={len(applied)} lawns={snowfall} proximity={texture.get_path_name()}")
    return {"slots":applied,"lawnSlots":snowfall,"snowProximity":texture.get_path_name(),
            "suppliedMaps": {kind: {role: asset.get_path_name() for role, asset in maps.items()}
                             for kind, maps in supplied_maps.items()},
            "newGeometry":0,"newDecals":0,"repairsPreserved":True}
