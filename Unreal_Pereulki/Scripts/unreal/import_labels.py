"""Rebuild the saved Cyrillic TextMesh signs in the Unreal Street level."""

import json
import math
import os
from pathlib import Path

import unreal


DESTINATION = "/Game/Pereulki/Labels"
LEVEL = "/Game/Pereulki/Maps/Street"
GENERATED_TAG = "Pereulki.ImportedText"
ASSETS = unreal.EditorAssetLibrary
FACTORY = unreal.AssetToolsHelpers.get_asset_tools()
MATERIALS = unreal.MaterialEditingLibrary


def make_material(images, name):
    texture_name = f"T_{name}"
    texture_path = f"{DESTINATION}/{texture_name}"
    texture = ASSETS.load_asset(texture_path) if ASSETS.does_asset_exist(texture_path) else None
    if texture is None:
        task = unreal.AssetImportTask()
        task.set_editor_property("filename", str(images / f"{name}.png"))
        task.set_editor_property("destination_path", DESTINATION)
        task.set_editor_property("destination_name", texture_name)
        task.set_editor_property("automated", True)
        task.set_editor_property("save", True)
        FACTORY.import_asset_tasks([task])
        texture = next((item for item in task.get_objects() if isinstance(item, unreal.Texture2D)), None)
        if texture is None:
            raise RuntimeError(f"Unreal could not import the original label texture {name}")

    material_name = f"M_{name}"
    material_path = f"{DESTINATION}/{material_name}"
    if ASSETS.does_asset_exist(material_path):
        return ASSETS.load_asset(material_path)
    material = FACTORY.create_asset(material_name, DESTINATION, unreal.Material, unreal.MaterialFactoryNew())
    material.set_editor_property("blend_mode", unreal.BlendMode.BLEND_MASKED)
    material.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
    material.set_editor_property("two_sided", True)
    material.set_editor_property("opacity_mask_clip_value", .25)
    sample = MATERIALS.create_material_expression(material, unreal.MaterialExpressionTextureSample, -320, 0)
    sample.set_editor_property("texture", texture)
    MATERIALS.connect_material_property(sample, "RGB", unreal.MaterialProperty.MP_EMISSIVE_COLOR)
    MATERIALS.connect_material_property(sample, "A", unreal.MaterialProperty.MP_OPACITY_MASK)
    MATERIALS.recompile_material(material)
    if not ASSETS.save_loaded_asset(material):
        raise RuntimeError(f"Unreal could not save {material_path}")
    return material


def unreal_vector(vector, scale=1.0):
    x, y, z = vector
    return unreal.Vector(z * scale, x * scale, y * scale)


def make_plane(label, material):
    path = f"{DESTINATION}/SM_{label['filename']}"
    if ASSETS.does_asset_exist(path):
        return ASSETS.load_asset(path)
    low, high = label["boundsMin"], label["boundsMax"]
    width, height = high["x"] - low["x"], high["y"] - low["y"]
    if width <= 0 or height <= 0:
        raise ValueError(f"Unity reported no measured XY glyph bounds for {label['text']}")
    matrix = label["matrix"]

    def transform(x, y, z):
        return tuple(matrix[i] * x + matrix[i + 1] * y + matrix[i + 2] * z for i in (0, 4, 8))

    plane_z = (high["z"] + low["z"]) * .5
    points = [(low["x"], low["y"]), (low["x"], high["y"]),
              (high["x"], high["y"]), (high["x"], low["y"])]
    direction = transform(0.0, 0.0, -1.0)
    length = math.sqrt(sum(value * value for value in direction))
    normal = unreal_vector([value / length for value in direction])
    mesh = unreal.new_object(unreal.DynamicMesh)
    buffers = unreal.GeometryScriptSimpleMeshBuffers()
    buffers.set_editor_property("vertices", [unreal_vector(transform(x, y, plane_z), 100.0) for x, y in points])
    buffers.set_editor_property("normals", [normal] * 4)
    buffers.set_editor_property("uv0", [unreal.Vector2D(0, 1), unreal.Vector2D(0, 0),
                                       unreal.Vector2D(1, 0), unreal.Vector2D(1, 1)])
    buffers.set_editor_property("triangles", [unreal.IntVector(0, 1, 2), unreal.IntVector(0, 2, 3)])
    unreal.GeometryScript_MeshEdits.append_buffers_to_mesh(mesh, buffers)
    options = unreal.GeometryScriptCreateNewStaticMeshAssetOptions()
    options.set_editor_property("enable_recompute_normals", False)
    options.set_editor_property("enable_recompute_tangents", True)
    options.set_editor_property("enable_collision", False)
    asset, outcome = unreal.GeometryScript_NewAssetUtils.create_new_static_mesh_asset_from_mesh(mesh, path, options)
    if asset is None:
        raise RuntimeError(f"Unable to create label mesh {path}: {outcome}")
    asset.set_material(0, material)
    if not ASSETS.save_loaded_asset(asset):
        raise RuntimeError(f"Unreal could not save {path}")
    return asset


def import_labels(transfer, actors):
    evidence = Path(transfer) / "SourceEvidence"
    labels = json.loads((evidence / "StreetLabels.json").read_text(encoding="utf-8-sig"))["labels"]
    previous = [actor for actor in actors.get_all_level_actors() if actor.actor_has_tag(GENERATED_TAG)]
    if previous and not actors.destroy_actors(previous):
        raise RuntimeError("Unreal could not replace previously imported signs")
    ASSETS.make_directory(DESTINATION)
    count = 0
    for row in labels:
        if not row["active"]:
            continue
        material = make_material(evidence / "LabelTextures", row["filename"])
        mesh = make_plane(row, material)
        matrix = row["matrix"]
        actor = actors.spawn_actor_from_class(unreal.StaticMeshActor, unreal_vector((matrix[3], matrix[7], matrix[11]), 100.0))
        if actor is None:
            raise RuntimeError(f"Could not place source sign {row['text']}")
        actor.set_actor_label(row["text"])
        actor.set_folder_path("Улица/Оригинальные надписи")
        actor.set_editor_property("tags", ["Pereulki.Imported", GENERATED_TAG])
        component = actor.static_mesh_component
        component.set_static_mesh(mesh)
        component.set_cast_shadow(False)
        component.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
        count += 1
    return count


def main():
    project = Path(__file__).resolve().parents[2]
    transfer = Path(os.environ.get("PEREULKI_TRANSFER", project / "Transfer"))
    levels = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    if not levels.load_level(LEVEL):
        raise RuntimeError(f"Unreal could not load {LEVEL}")
    count = import_labels(transfer, unreal.get_editor_subsystem(unreal.EditorActorSubsystem))
    if not levels.save_current_level():
        raise RuntimeError(f"Unreal could not save {LEVEL}")
    unreal.log(f"PEREULKI_LABELS_IMPORTED={count}")


if __name__ == "__main__":
    main()
