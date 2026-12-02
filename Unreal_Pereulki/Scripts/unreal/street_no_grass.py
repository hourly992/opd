"""Remove the winter street's grass renderers while preserving its ground and scenery."""

from collections import Counter
import os
from pathlib import Path
import sys

import unreal

sys.path.insert(0, str(Path(__file__).resolve().parent))
from courtyard5 import emit, hash_manifest, setup, snapshot
from transfer_format import read_json


MASK = "/Game/Pereulki/Winter/Vegetation/M_HiddenGrass"
SOURCE_PARENT = "PereulkiWinterGrassSourceParent"
GRASS_NAMES = (
    "mi_lawnblades_", "mi_lawn_hdrp_instanced_", "mi_urban_autumn_blades_",
    "mi_court_7_dry_blades_", "mi_edge_weeds_", "mi_grass_",
    # These decorative parts are authored on the same ground-cover meshes as the grass.
    "mi_meadowclover_", "mi_meadowpetal_", "mi_meadowpollen_",
)
EDITOR = unreal.MaterialEditingLibrary


def grass_material(material):
    if not isinstance(material, unreal.MaterialInstanceConstant):
        return False
    path = material.get_path_name()
    if not path.startswith("/Game/Pereulki/"):
        return False
    if material.get_name().casefold().startswith(GRASS_NAMES):
        return True
    parent = material.get_editor_property("parent")
    return (parent is not None and parent.get_name().startswith("M_Unity_foliage_")
            and EDITOR.get_material_instance_vector_parameter_value(material, "Foliage").r > .5)


def scan(context):
    grass = {}
    other_visibility = {}
    mixed = {}
    editor_only = {}
    counts = Counter()
    materials = {}

    for actor in context.actors.get_all_level_actors():
        for part in actor.get_components_by_class(unreal.StaticMeshComponent):
            if not part.get_editor_property("static_mesh"):
                continue
            key = f"{actor.get_name()}/{part.get_name()}"
            flags = []
            for index in range(part.get_num_materials()):
                material = part.get_material(index)
                path = material.get_path_name() if material else ""
                if path not in materials:
                    materials[path] = grass_material(material)
                flags.append((material, materials[path]))
            if not any(is_grass for _, is_grass in flags):
                other_visibility[key] = part.is_visible()
                continue
            if not all(is_grass for _, is_grass in flags):
                other_visibility[key] = part.is_visible()
                counts["mixed_components"] += 1
                for material, is_grass in flags:
                    if is_grass:
                        mixed[material.get_path_name()] = material
                        counts["mixed_grass_sections"] += 1
                continue
            grass[key] = part
            counts["grass_only_components"] += 1
            if isinstance(part, unreal.InstancedStaticMeshComponent):
                counts["grass_instances"] += part.get_instance_count()
            if (actor.get_class().get_name() in {"Actor", "StaticMeshActor"}
                    and actor.actor_has_tag("Pereulki.Imported")
                    and not actor.get_attached_actors()
                    and not actor.get_attach_parent_actor()
                    and part.get_collision_enabled() == unreal.CollisionEnabled.NO_COLLISION
                    and all(value == part or value == actor.get_editor_property("root_component")
                            or value.get_editor_property("is_editor_only")
                            for value in actor.get_components_by_class(unreal.ActorComponent))
                    and all(str(tag) in {"Pereulki.Imported", "Pereulki.InstanceCluster"}
                            or str(tag).startswith("Pereulki.UnityId=")
                            for tag in actor.get_editor_property("tags"))):
                editor_only[actor.get_name()] = actor

    if not grass:
        raise RuntimeError("Street has no recognizable grass components")
    return grass, mixed, editor_only, other_visibility, counts


def valid_mask(asset):
    if not isinstance(asset, unreal.Material):
        return False
    opacity = EDITOR.get_material_property_input_node(asset, unreal.MaterialProperty.MP_OPACITY_MASK)
    return (asset.get_editor_property("blend_mode") == unreal.BlendMode.BLEND_MASKED
            and asset.get_editor_property("opacity_mask_clip_value") > 0
            and isinstance(opacity, unreal.MaterialExpressionConstant) and opacity.get_editor_property("r") == 0)


def hide_mixed_sections(context, materials):
    asset = context.assets.load_asset(MASK) if context.assets.does_asset_exist(MASK) else None
    if not asset:
        folder, name = MASK.rsplit("/", 1)
        context.assets.make_directory(folder)
        asset = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
            name, folder, unreal.Material, unreal.MaterialFactoryNew())
        if not asset:
            raise RuntimeError("Could not create the masked winter grass material")
        asset.set_editor_property("blend_mode", unreal.BlendMode.BLEND_MASKED)
        asset.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
        opacity = EDITOR.create_material_expression(asset, unreal.MaterialExpressionConstant, -320, 0)
        opacity.set_editor_property("r", 0)
        if not EDITOR.connect_material_property(opacity, "", unreal.MaterialProperty.MP_OPACITY_MASK):
            raise RuntimeError("Could not connect the invisible grass mask")
        EDITOR.set_base_material_usage(asset, unreal.MaterialUsage.MATUSAGE_INSTANCED_STATIC_MESHES, True)
        EDITOR.recompile_material(asset)
        if not context.assets.save_loaded_asset(asset, False):
            raise RuntimeError("Could not save the winter grass mask")
    if not valid_mask(asset):
        raise RuntimeError(f"Unexpected material at {MASK}")

    # Keep the bindings and non-grass slots of these mixed meshes exactly as authored.
    for material in materials.values():
        parent = material.get_editor_property("parent")
        if parent == asset:
            continue
        material.modify()
        context.assets.set_metadata_tag(material, SOURCE_PARENT, parent.get_path_name())
        EDITOR.set_material_instance_parent(material, asset)
        EDITOR.update_material_instance(material)
        if not context.assets.save_loaded_asset(material, False):
            raise RuntimeError(f"Could not save {material.get_path_name()}")


def fingerprint(context, other_visibility):
    actors, materials, lighting = snapshot(context)
    return {
        "actor_count": len(actors),
        "actors_sha256": hash_manifest(actors),
        "material_bindings_sha256": hash_manifest(materials),
        "lighting_sha256": hash_manifest(lighting),
        "non_grass_visibility_sha256": hash_manifest(other_visibility),
    }


def main():
    context = setup()
    report_dir = context.project / "Saved" / "StreetNoGrass"
    report_dir.mkdir(exist_ok=True)
    checking = os.getenv("PEREULKI_GRASS_VERIFY") == "1"
    grass, mixed, editor_only, other, counts = scan(context)
    baseline = fingerprint(context, other)
    if checking:
        applied = read_json(report_dir / "Applied.json")
        if baseline != applied["scene"]:
            raise RuntimeError("Street layout, material bindings or non-grass visibility differ from the saved baseline")
    else:
        if mixed:
            hide_mixed_sections(context, mixed)
        for part in grass.values():
            if part.is_visible():
                part.modify()
                part.set_visibility(False, False)
        for actor in editor_only.values():
            if not actor.get_editor_property("is_editor_only_actor"):
                actor.modify()
                actor.set_editor_property("is_editor_only_actor", True)
        if not context.levels.save_current_level():
            raise RuntimeError("Could not save Street with its grass hidden")
        if baseline != fingerprint(context, scan(context)[3]):
            raise RuntimeError("An unrelated Street object, binding or visibility changed")

    visible = [key for key, part in grass.items() if part.is_visible()]
    unmasked = [name for name, material in mixed.items() if not valid_mask(material.get_editor_property("parent"))]
    cook_failures = [name for name, actor in editor_only.items() if not actor.get_editor_property("is_editor_only_actor")]
    if visible or unmasked or cook_failures:
        raise RuntimeError(f"Grass still visible/cookable: {visible[:5]}, {unmasked[:5]}, {cook_failures[:5]}")
    counts.update({"editor_only_actors": len(editor_only), "mixed_materials": len(mixed), "visible_grass_components": 0})
    result = {
        "status": "verified" if checking else "applied",
        "scene": baseline,
        "counts": dict(counts),
        "mixed_grass_materials": sorted(mixed),
    }
    emit(report_dir / ("Verified.json" if checking else "Applied.json"), result)
    unreal.log(f"PEREULKI_STREET_NO_GRASS {result['status']} {result['counts']}")


if __name__ == "__main__":
    main()
