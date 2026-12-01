"""Use the original tree skeletons and a locally winterized set of plant materials."""

from collections import Counter
from hashlib import sha1
from pathlib import Path
import sys

import unreal

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "materials"))
from import_materials import Graph
from courtyard5_vegetation import FOCUS_CM, SHRUB_WORDS, _input, _intersects, _source_name
from instanced_materials import ensure_usage


DESTINATION = "/Game/Pereulki/Courtyard5/Winter/Vegetation"
REVISION = "Courtyard5WinterVegetation1"
EDITOR = unreal.MaterialEditingLibrary
EVERGREEN = ("spruceneedles", "pineneedles", "firneedles", "conifer", "conifer needles", "хвоя", "ель", "сосна")
GROUND_COVER = ("meadowclover", "clover", "flower", "wildflower", "клевер", "цветы")


def _leaf_path_overlaps(actor):
    points = {}
    for raw in actor.get_editor_property("tags"):
        key, separator, value = str(raw).partition("=")
        if separator and key in {"Pereulki.LeafFrom", "Pereulki.LeafTo"}:
            parts = value.split(",")
            if len(parts) != 3:
                raise RuntimeError(f"Bad authored leaf path on {actor.get_name()}")
            points[key] = tuple(float(part) for part in parts)
    if len(points) != 2:
        raise RuntimeError(f"Missing authored leaf path on {actor.get_name()}")
    start, end = points.values()
    # Include the 24 cm side-to-side flight, quad edge and transition noise margin.
    center = unreal.Vector((start[0] + end[0]) * .5, (start[1] + end[1]) * .5, 0)
    extent = unreal.Vector(abs(start[0] - end[0]) * .5 + 150, abs(start[1] - end[1]) * .5 + 150, 0)
    return _intersects(center, extent)


def _vegetation_kind(material, parent, semantic, moving):
    if moving:
        return "moving_leaf"
    parent_name = parent.get_name()
    if parent_name.startswith("M_Unity_fallen_leaves_"):
        return "fallen_leaf"
    if not (parent_name.startswith("M_Unity_foliage_") or parent_name.startswith(("M_Grass_", "M_Shrub_"))):
        return None
    grass_flag = EDITOR.get_material_instance_vector_parameter_value(material, "Foliage").r
    description = material.get_name().casefold()
    if grass_flag > .5 or any(word in description for word in GROUND_COVER):
        return "grass"
    if any(word in description.replace("_", "") for word in EVERGREEN):
        return "evergreen"
    if any(word in f"{description} {semantic}" for word in SHRUB_WORDS):
        return "shrub"
    return "deciduous"


def _winter_blend(graph):
    world = graph.node("WorldPosition",
                       world_position_shader_offset=unreal.WorldPositionIncludedOffsets.WPT_EXCLUDE_ALL_SHADER_OFFSETS)
    limits = graph.vector("House5WinterBoundsMetres", tuple(value * .01 for value in FOCUS_CM))
    influence = graph.custom("Local winter vegetation blend", 1, """
        float2 p = World.xy * .01;
        float2 edge = min(p - Bounds.xy, Bounds.zw - p);
        return smoothstep(0.0, 3.5, min(edge.x, edge.y));
    """, World=world, Bounds=limits)
    return world, influence


def _winter_alpha(graph, original, world, influence, kind):
    if kind == "shrub":
        return graph.custom("Sparse dry remnants on dormant hedges", 1, """
            float3 cell = floor(World * float3(.027,.027,.039));
            float seed = frac(sin(dot(cell,float3(133.3,219.7,51.2)))*41738.5453);
            float keep = step(saturate(Cold*.94),seed);
            return Original * keep;
        """, Original=original, Cold=influence, World=world)
    return graph.custom("Hide leaf cards and green blades only in the winter yard", 1,
                        "return Original * (1 - Cold);", Original=original, Cold=influence)


def _cold_color(graph, original, world, influence, evergreen):
    if evergreen:
        profile = """
            float gray = dot(Original.rgb, float3(.2126,.7152,.0722));
            float3 needles = lerp(gray.xxx, Original.rgb, .73) * float3(.73,.85,.82);
            float cell = frac(sin(dot(floor(World * .039),float3(123.4,47.7,76.1)))*32768.4);
            float snow = smoothstep(.62,.85,cell) * smoothstep(.28,.64,Upward.z) * .60;
            return lerp(Original.rgb, lerp(needles,float3(.59,.65,.68),snow), Cold);
        """
        normal = graph.node("PixelNormalWS")
        return graph.custom("Muted evergreen needles with patchy settled snow", 3, profile,
                            Original=original, World=world, Cold=influence, Upward=normal)
    return graph.custom("Dormant brown stems and leaf remnants", 3, """
        float luma = dot(Original.rgb,float3(.2126,.7152,.0722));
        float3 dry = clamp(luma*.66,.023,.20) * float3(1,.83,.68);
        return lerp(Original.rgb,dry,Cold);
    """, Original=original, Cold=influence)


def _asset_path(prefix, kind, source):
    path = _source_name(source)
    identity = sha1(path.encode("utf-8")).hexdigest()[:10]
    return f"{DESTINATION}/{prefix}_{kind}_{identity}"


def _verified_asset(assets, path, source):
    if not assets.does_asset_exist(path):
        return None
    value = assets.load_asset(path)
    if not value or assets.get_metadata_tag(value, REVISION) != _source_name(source):
        raise RuntimeError(f"Winter vegetation asset conflicts with the expected source: {path}")
    return value


def _save(assets, variant, source):
    assets.set_metadata_tag(variant, REVISION, _source_name(source))
    if not assets.save_loaded_asset(variant, False):
        raise RuntimeError(f"Could not save {variant.get_path_name()}")


def _make_master(assets, source, kind):
    path = _asset_path("M", kind, source)
    cached = _verified_asset(assets, path, source)
    if cached:
        return cached
    master = assets.duplicate_asset(_source_name(source), path)
    if not master:
        raise RuntimeError(f"Could not duplicate source vegetation master {_source_name(source)}")

    graph = Graph(master, defer_outputs=True)
    world, influence = _winter_blend(graph)
    if kind != "evergreen":
        alpha = _input(master, "OPACITY_MASK")
        if not alpha:
            alpha = graph.node("Constant", r=1.0)
        master.set_editor_property("blend_mode", unreal.BlendMode.BLEND_MASKED)
        graph.output(_winter_alpha(graph, alpha, world, influence, kind), "OPACITY_MASK")
    if kind in {"shrub", "evergreen"}:
        for channel in ("BASE_COLOR", "SUBSURFACE_COLOR"):
            original = _input(master, channel)
            if original:
                graph.output(_cold_color(graph, original, world, influence, kind == "evergreen"), channel)
    graph.connect_outputs()
    EDITOR.recompile_material(master)
    _save(assets, master, source)
    return master


def _make_variant(assets, source, parent, kind, masters):
    if source == parent:
        return _make_master(assets, parent, kind)
    path = _asset_path("MI", kind, source)
    cached = _verified_asset(assets, path, source)
    if cached:
        return cached
    master_key = _source_name(parent), kind
    if master_key not in masters:
        masters[master_key] = _make_master(assets, parent, kind)
    instance = assets.duplicate_asset(_source_name(source), path)
    if not instance:
        raise RuntimeError(f"Could not duplicate foliage instance {_source_name(source)}")
    EDITOR.set_material_instance_parent(instance, masters[master_key])
    EDITOR.update_material_instance(instance)
    _save(assets, instance, source)
    return instance


def apply(context):
    """Apply House 5 winter leaf and grass material overrides to the open map."""
    assets = context.assets
    assets.make_directory(DESTINATION)
    masters = {}
    variants = {}
    usage_checked = set()
    records = []
    counts = Counter()
    for actor in context.actors.get_all_level_actors():
        if not actor.actor_has_tag("Pereulki.Imported"):
            continue
        moving = actor.actor_has_tag("Pereulki.Leaf")
        if moving:
            if not _leaf_path_overlaps(actor):
                continue
        elif not _intersects(*actor.get_actor_bounds(False)):
            continue

        label = actor.get_actor_label()
        folder = str(actor.get_folder_path())
        for component in actor.get_components_by_class(unreal.StaticMeshComponent):
            mesh = component.get_editor_property("static_mesh")
            if mesh is None:
                continue
            semantic = f"{label} {folder} {mesh.get_name()}".casefold()
            instanced = isinstance(component, unreal.InstancedStaticMeshComponent)
            nanite = mesh.get_editor_property("nanite_settings").get_editor_property("enabled")
            for slot in range(component.get_num_materials()):
                source = component.get_material(slot)
                if source is None or not source.get_path_name().startswith("/Game/Pereulki/"):
                    continue
                source_path = _source_name(source)
                if source_path.startswith(DESTINATION + "/"):
                    prefix = source.get_name().split("_", 1)[1]
                    kind = "moving_leaf" if moving else prefix.rsplit("_", 1)[0]
                    counts[kind] += 1
                    records.append({"actor": label, "slot": slot, "kind": kind, "material": source_path})
                    continue
                parent = source.get_editor_property("parent") if isinstance(source, unreal.MaterialInstanceConstant) else source
                if not isinstance(parent, unreal.Material):
                    continue
                kind = _vegetation_kind(source, parent, semantic, moving)
                if kind is None:
                    continue
                # Skittering, falling and static leaves share the same source material
                # and the same visual mask, though they are tracked separately in QA.
                profile = "fallen_leaf" if kind == "moving_leaf" else kind
                identity = source_path, profile
                if identity not in variants:
                    variants[identity] = _make_variant(assets, source, parent, profile, masters)
                variant = variants[identity]
                for flag, required in ((unreal.MaterialUsage.MATUSAGE_INSTANCED_STATIC_MESHES, instanced),
                                       (unreal.MaterialUsage.MATUSAGE_NANITE, nanite)):
                    key = variant.get_path_name(), flag
                    if required and key not in usage_checked:
                        ensure_usage(variant, flag)
                        usage_checked.add(key)
                component.modify()
                component.set_material(slot, variant)
                records.append({"actor": label, "mesh": mesh.get_name(), "slot": slot, "kind": kind,
                                "source": source_path, "material": _source_name(variant), "instanced": instanced})
                counts[kind] += 1

    required = {"grass", "deciduous", "evergreen", "fallen_leaf", "moving_leaf"}
    if not required.issubset(counts):
        raise RuntimeError(f"No native winter bindings found for {sorted(required - counts.keys())}")
    return {"focus_cm": FOCUS_CM, "border_blend_cm": 350, "slots": records, "counts": dict(counts),
            "material_variants": len({row["material"] for row in records}),
            "geometry_changed": False, "collision_changed": False, "weather_actor_tags_changed": False}
