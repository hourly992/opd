"""Compare Unreal road and courtyard collision with raycasts from the authored Unity scene."""

import json
import math
import os
from pathlib import Path
import time

import unreal


LEVEL = "/Game/Pereulki/Maps/Street"
MAX_DELTA_CM = 2.5


def unreal_point(point):
    return unreal.Vector(point["z"] * 100.0, point["x"] * 100.0, point["y"] * 100.0)


def prepare_physics():
    """Wait for saved mesh assets to finish compilation without changing the level."""
    start = time.perf_counter()
    actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors()
    mesh_assets = {}
    for actor in actors:
        if not any(str(tag).startswith("Pereulki.UnityCollider=") for tag in actor.tags):
            continue
        for component in actor.get_components_by_class(unreal.StaticMeshComponent):
            mesh = component.get_editor_property("static_mesh")
            if mesh is not None:
                mesh_assets[mesh.get_path_name()] = mesh
    missing_shapes = []
    for path, mesh in mesh_assets.items():
        # Accessing render geometry waits for the protected static mesh render
        # data to become available. Unlike GetPhysicsTriMeshData, both getters
        # safely return zero for a package with no mesh render data.
        mesh.get_bounds()
        if mesh.get_num_triangles(0) == 0 or mesh.get_num_vertices(0) == 0:
            missing_shapes.append(path)
    if not mesh_assets:
        raise RuntimeError("No saved mesh-collider actors in the reopened Street level.")
    result = {"checkedMeshes": len(mesh_assets), "meshesWithoutRenderTriangles": missing_shapes,
              "elapsedSeconds": time.perf_counter() - start}
    unreal.log(f"PEREULKI_STREET_PHYSICS_READY inspected={len(mesh_assets)} missing={len(missing_shapes)} "
               f"seconds={result['elapsedSeconds']:.2f}")
    return result


def examine(world, probe):
    source = unreal_point(probe["position"])
    start = source + unreal.Vector(0, 0, 200)
    end = source - unreal.Vector(0, 0, 200)
    overlaps = []
    fields = None
    while True:
        hit = unreal.SystemLibrary.line_trace_single(world, start, end, unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
                                                   True, overlaps, unreal.DrawDebugTrace.NONE)
        if hit is None:
            fields = None
            break
        # Unity's Physics.Raycast excludes a collider that contains the ray origin.
        # Imported collider actors each represent one original collider.
        fields = hit.to_tuple()
        initial_overlap, actor = fields[1], fields[9]
        if not initial_overlap or actor is None or actor in overlaps:
            break
        overlaps.append(actor)
    record = {
        "originCm": [source.x, source.y, source.z],
        "sourceHit": probe["hit"],
        "sourceCollider": probe["collider"],
        "unrealHit": fields is not None,
        "passed": not probe["hit"] and fields is None,
    }
    if overlaps:
        record["ignoredInitialOverlaps"] = [actor.get_actor_label() for actor in overlaps]
    if fields is None or not probe["hit"]:
        return record
    expected = unreal_point(probe["hitPoint"])
    # UE exposes the collision fields of FHitResult through its native Blueprint break function.
    impact = fields[5]
    normal = fields[7]
    source_normal = probe["hitNormal"]
    normal_dot = normal.x * source_normal["z"] + normal.y * source_normal["x"] + normal.z * source_normal["y"]
    delta = math.dist((expected.x, expected.y, expected.z), (impact.x, impact.y, impact.z))
    record.update({
        "sourceImpactCm": [expected.x, expected.y, expected.z],
        "unrealImpactCm": [impact.x, impact.y, impact.z],
        "unrealCollider": fields[9].get_actor_label() if fields[9] else None,
        "deltaCm": delta,
        "surfaceNormalDot": normal_dot,
        "passed": delta <= MAX_DELTA_CM and normal_dot >= .95,
    })
    return record


def nav_group(world, label, probes):
    checks = [examine(world, probe) for probe in probes]
    return {
        "name": label,
        "probes": len(checks),
        "passed": sum(probe["passed"] for probe in checks),
        "maxDeltaCm": max((probe.get("deltaCm", 0.0) for probe in checks), default=0.0),
        "checks": checks,
    }


def run(world, transfer):
    source = transfer / "SourceEvidence" / "StreetNavigation.json"
    evidence = json.loads(source.read_text(encoding="utf-8-sig"))
    results = []
    for road in evidence["streetRoads"]:
        # The source builder puts four probes at each main-road junction.
        junctions = road["sourceJunctions"]
        for offset in range(0, len(junctions), 4):
            results.append(nav_group(world, f"Junction {offset // 4 + 1}", junctions[offset:offset + 4]))
        results.append(nav_group(world, "Road walking checks", road["walkingChecks"]))
        results.append(nav_group(world, "Road profile transitions", road["profileTransitions"]))
    results.append(nav_group(world, "Southern driveway seam", evidence["authoredDriveSeams"][:2]))
    results.append(nav_group(world, "Eastern driveway seam", evidence["authoredDriveSeams"][2:]))
    for index, access in enumerate(evidence["residentialAccess"], start=1):
        results.append(nav_group(world, f"Residential entry landings {index}", access["entranceLandings"]))
    for site in evidence["parkingSites"]:
        results.append(nav_group(world, site["name"], site["probes"]))
    return results


def main():
    project = Path(__file__).resolve().parents[2]
    transfer = Path(os.environ.get("PEREULKI_TRANSFER", project / "Transfer"))
    output = Path(os.environ.get("PEREULKI_NAV_REPORT", project / "Saved" / "StreetNavigationUE.json"))
    levels = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    if not levels.load_level(LEVEL):
        raise RuntimeError(f"Unreal could not load {LEVEL}")
    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    physics = prepare_physics()
    start = time.perf_counter()
    results = run(world, transfer)
    total = sum(group["probes"] for group in results)
    passed = sum(group["passed"] for group in results)
    report = {"level": LEVEL, "maxAllowedDeltaCm": MAX_DELTA_CM, "probes": total, "passed": passed,
              "traceSeconds": time.perf_counter() - start, "collisionReadiness": physics, "groups": results}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    unreal.log(f"PEREULKI_STREET_NAVIGATION {passed}/{total} source profiles, approaches and junction probes passed.")
    if passed != total:
        unreal.log_warning(f"Differences from original Unity raycasts: {output}")


if __name__ == "__main__":
    main()
