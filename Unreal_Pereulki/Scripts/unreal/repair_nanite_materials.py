"""Persist the Native Nanite shader permutation of the selected Street meshes."""

import json
from pathlib import Path
import sys

import unreal

sys.path.insert(0, str(Path(__file__).resolve().parent))
from instanced_materials import ensure_usage


def run():
    project = Path(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir()))
    levels = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    if not levels.load_level("/Game/Pereulki/Maps/Street"):
        raise RuntimeError("Could not reopen the saved Street level")
    materials = {}
    meshes = set()
    for actor in actors.get_all_level_actors():
        for component in actor.get_components_by_class(unreal.StaticMeshComponent):
            mesh = component.get_editor_property("static_mesh")
            if not mesh or not mesh.get_editor_property("nanite_settings").get_editor_property("enabled"):
                continue
            meshes.add(mesh.get_path_name())
            for slot in range(component.get_num_materials()):
                material = component.get_material(slot)
                if material and material.get_path_name().startswith("/Game/Pereulki/"):
                    materials[material.get_path_name()] = material
    if not meshes or not materials:
        raise RuntimeError("The level contains no migrated Nanite geometry or materials")
    usage = unreal.MaterialUsage.MATUSAGE_NANITE
    repaired = set()
    for material in materials.values():
        repaired.update(ensure_usage(material, usage))
    result = {"meshes": sorted(meshes), "materialsChecked": len(materials), "packagesSaved": sorted(repaired)}
    (project / "Reports" / "Nanite-Verification.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    unreal.log(f"PEREULKI_NANITE_MATERIALS meshes={len(meshes)} materials={len(materials)} packages={len(repaired)}")


if __name__ == "__main__":
    run()
