"""Enable the missing usage flags on the exact materials referenced by Street instances."""

import json
from pathlib import Path
import sys

import unreal

sys.path.insert(0, str(Path(__file__).resolve().parent))
from instanced_materials import ensure_instanced_material


def repair():
    project = Path(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir()))
    report = project / "Reports" / "UE5-Instanced-Material-Repair.json"
    levels = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    if not levels.load_level("/Game/Pereulki/Maps/Street"):
        raise RuntimeError("Cannot open the Street level")

    materials = {}
    clusters = 0
    for actor in actors.get_all_level_actors():
        for component in actor.get_components_by_class(unreal.InstancedStaticMeshComponent):
            clusters += 1
            for slot in range(component.get_num_materials()):
                material = component.get_material(slot)
                if material and material.get_path_name().startswith("/Game/Pereulki/"):
                    materials[material.get_path_name()] = material
    if not materials:
        raise RuntimeError("No Pereulki materials found on the saved instance components")

    repaired = set()
    failures = []
    for name, material in sorted(materials.items()):
        try:
            repaired.update(ensure_instanced_material(material))
        except Exception as error:
            failures.append({"material": name, "error": str(error)})
    editor = unreal.MaterialEditingLibrary
    usage = unreal.MaterialUsage.MATUSAGE_INSTANCED_STATIC_MESHES
    remaining = [name for name, material in materials.items() if not editor.has_material_usage(material, usage)]
    result = {"clusters": clusters, "materialsChecked": len(materials), "packagesSaved": sorted(repaired),
              "missingUsage": sorted(remaining), "failures": failures, "passed": not failures and not remaining}
    report.parent.mkdir(parents=True, exist_ok=True)
    pending = report.with_suffix(".tmp")
    pending.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    pending.replace(report)
    unreal.log(f"PEREULKI_INSTANCED_MATERIALS clusters={clusters} checked={len(materials)} repaired={len(repaired)} missing={len(remaining)}")
    if not result["passed"]:
        raise RuntimeError(f"Instanced material repair failed. See {report}")


if __name__ == "__main__":
    repair()
