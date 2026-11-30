"""Update saved Unity-derived static meshes to Unreal's winding convention."""

from collections import defaultdict
import json
import os
from pathlib import Path
import sys

import unreal


project = Path(os.environ["PEREULKI_ROOT"])
sys.path.insert(0, str(project / "Scripts" / "unreal"))
from import_street import MAP, TRANSFER
from transfer_format import read_json


def trace(world, point):
    center = unreal.Vector(100 * point["z"], 100 * point["x"], 100 * point["y"])
    offset = unreal.Vector(0, 0, 150)
    hit = unreal.SystemLibrary.line_trace_single(
        world, center + offset, center - offset, unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
        True, [], unreal.DrawDebugTrace.NONE,
    )
    if hit is None:
        return None
    impact, normal = hit.to_tuple()[5], hit.to_tuple()[7]
    return {"z_error_cm": abs(impact.z - center.z), "normal_z": normal.z}


def main():
    level = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    assets = unreal.get_editor_subsystem(unreal.EditorAssetSubsystem)
    if not level.load_level(MAP):
        raise RuntimeError(f"Could not load {MAP}")
    actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors()
    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    colliders = defaultdict(list)
    label_to_asset = {}
    for actor in actors:
        if not any(str(tag).startswith("Pereulki.UnityCollider=") for tag in actor.tags):
            continue
        for component in actor.get_components_by_class(unreal.StaticMeshComponent):
            mesh = component.get_editor_property("static_mesh")
            if mesh:
                name = mesh.get_path_name()
                colliders[name].append(component)
                label = actor.get_actor_label().removesuffix(" · MeshCollider")
                label_to_asset[label] = mesh
    nav = read_json(TRANSFER / "SourceEvidence" / "StreetNavigation.json")
    samples = [
        nav["streetRoads"][0]["walkingChecks"][0],
        nav["authoredDriveSeams"][0],
        nav["streetRoads"][0]["sourceJunctions"][0],
    ]
    proof_assets = {label_to_asset[sample["collider"]] for sample in samples}
    report = {"proof": [], "updated": 0, "already_current": 0, "failures": []}

    def update(mesh, save):
        name = mesh.get_path_name()
        if assets.get_metadata_tag(mesh, "PereulkiUnityWinding") == "UE58":
            report["already_current"] += 1
            return
        changed = unreal.PereulkiEditorProbe.reverse_static_mesh_facing(mesh, colliders.get(name, []))
        if not changed.startswith("reversed "):
            raise RuntimeError(f"Cannot reverse any polygons in {name}")
        assets.set_metadata_tag(mesh, "PereulkiUnityWinding", "UE58")
        if save and not assets.save_loaded_asset(mesh, only_if_is_dirty=True):
            raise RuntimeError(f"Could not save {name}")
        report["updated"] += 1

    before = [trace(world, sample["hitPoint"]) for sample in samples]
    for mesh in proof_assets:
        update(mesh, False)
        name = mesh.get_path_name()
        physics = unreal.PereulkiEditorProbe.recook_static_collision(mesh, colliders[name], False, False)
        unreal.log(f"Pereulki winding collision {physics}")
    for index, sample in enumerate(samples):
        after = trace(world, sample["hitPoint"])
        report["proof"].append({"source": sample["collider"], "before": before[index], "after": after})
        unreal.log(f"Pereulki winding proof {report['proof'][-1]}")
    passed = all(row["after"] and row["after"]["z_error_cm"] < 2.5 and row["after"]["normal_z"] > .8 for row in report["proof"])
    output = project / "Reports" / "MeshWinding.json"
    if not passed:
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        raise RuntimeError("The sample raycasts did not validate native face winding")
    if os.environ.get("PEREULKI_WINDING_PROOF_ONLY") == "1":
        return
    for mesh in proof_assets:
        assets.save_loaded_asset(mesh, only_if_is_dirty=True)
    meshes = project / "Content" / "Pereulki" / "Meshes"
    paths = [f"/Game/Pereulki/Meshes/{file.stem}" for file in sorted(meshes.glob("*.uasset"))]
    if not paths:
        raise RuntimeError(f"No source static mesh packages found in {meshes}")
    paths += [f"/Game/Pereulki/Gameplay/SM_Trashbag{kind}" for kind in ("Empty", "Half", "Full")]
    for path in paths:
        mesh = assets.load_asset(path)
        if not isinstance(mesh, unreal.StaticMesh):
            report["failures"].append({"asset": path, "error": "could not load its native mesh"})
            continue
        if mesh in proof_assets:
            continue
        try:
            update(mesh, True)
        except Exception as exception:
            report["failures"].append({"asset": mesh.get_path_name(), "error": str(exception)})
        if report["updated"] and report["updated"] % 100 == 0:
            output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            unreal.log(f"Pereulki corrected native mesh winding: {report['updated']}")
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if report["failures"]:
        raise RuntimeError(f"Mesh winding correction left {len(report['failures'])} failed assets")


if __name__ == "__main__":
    main()




