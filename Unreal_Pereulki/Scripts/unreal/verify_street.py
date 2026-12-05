"""Reopen the saved Street package and check it against the Unity manifest."""

from collections import Counter
import json
import math
from pathlib import Path
import sys
import traceback

import unreal

sys.path.insert(0, str(Path(__file__).resolve().parent))
from import_street import GENERATED, MAP, PROJECT, REPORT, TRANSFER, make_transform, value_vector
from transfer_format import matrix, read_json, vec, vector_to_unreal
from validate_street_navigation import examine, prepare_physics


def xyz(value):
    return value.x, value.y, value.z


def actual_transform(actor, index):
    if index is None:
        return actor.get_actor_transform()
    shapes = actor.get_components_by_class(unreal.HierarchicalInstancedStaticMeshComponent)
    if len(shapes) != 1:
        raise ValueError(f"Expected a saved HISM component on {actor.get_actor_label()}")
    transform = shapes[0].get_instance_transform(index, world_space=True)
    if transform is None:
        raise ValueError(f"Missing saved HISM instance {index} on {actor.get_actor_label()}")
    return transform


def compare_positions(source, imported, actors, result):
    empty_mesh_ids = {
        entry["id"] for entry in source["meshes"]
        if not any(part["indexCount"] for part in entry["submeshes"])
    }
    expected = [row for row in source["instances"]
                if row["active"] and row["enabled"] and not row["forceRenderingOff"] and row["lodLevel"] <= 0
                and row["mesh"] not in empty_mesh_ids]
    stats = result["counts"]
    stats["expected_visible_renderers"] = len(expected)
    issues = result["issues"]
    max_position = max_scale = max_angle = 0.0
    for row in expected:
        loc = imported["actors"].get(row["id"])
        if not loc:
            issues.append({"code": "missing_visible_renderer", "source": row["path"]})
            continue
        try:
            actual = actual_transform(actors[loc["actor"]], loc.get("instance"))
            wanted, affine = make_transform(matrix(row["matrix"]))
            distance = math.dist(xyz(actual.translation), xyz(wanted.translation))
            max_position = max(max_position, distance)
            if not affine:
                differences = math.dist(xyz(actual.scale3d), xyz(wanted.scale3d))
                max_scale = max(max_scale, differences)
                q0, q1 = actual.rotation, wanted.rotation
                dot = abs(q0.x*q1.x + q0.y*q1.y + q0.z*q1.z + q0.w*q1.w)
                angle = math.degrees(2 * math.acos(min(1.0, dot)))
                max_angle = max(max_angle, angle)
                if differences > 0.002 or angle > 0.15:
                    issues.append({"code": "orientation_mismatch", "source": row["path"],
                                   "rotationDegrees": angle, "scaleDelta": differences})
            if distance > 0.25:
                issues.append({"code": "position_mismatch", "source": row["path"], "distanceCm": distance})
            stats["checked_visible_renderer_transforms"] += 1
        except Exception as exception:
            issues.append({"code": "missing_saved_mesh_component", "source": row["path"], "detail": str(exception)})
    result["maxTransformError"] = {"positionCm": max_position, "scale": max_scale, "rotationDegrees": max_angle}


def check_route_points(world, result):
    navigation = TRANSFER / "SourceEvidence" / "StreetNavigation.json"
    if not navigation.is_file():
        return
    network = read_json(navigation)
    groups = {
        "junctions": network["authoredDriveSeams"],
        "street": [probe for road in network["streetRoads"] for probe in road["walkingChecks"]],
        "parking": [probe for parking in network["parkingSites"] for probe in parking["probes"]],
    }
    result["routeSamples"] = {}
    for group, probes in groups.items():
        samples = []
        for probe in probes:
            if not probe["hit"]:
                continue
            checked = examine(world, probe)
            samples.append(checked)
        result["routeSamples"][group] = samples
        result["counts"][f"{group}_source_hits"] = len(samples)
        result["counts"][f"{group}_unreal_hits"] = sum(sample["unrealHit"] for sample in samples)


def verify():
    result = {"status": "in_progress", "counts": Counter(), "issues": []}
    destination = REPORT.with_name("StreetVerify.json")
    try:
        source = read_json(TRANSFER / "Data" / "street.json")
        import_path = REPORT if REPORT.is_file() else PROJECT / "Reports" / "StreetImport.json"
        imported = read_json(import_path)
        levels = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
        if not levels.load_level(MAP):
            raise RuntimeError(f"Could not reopen {MAP}")
        actor_subsystem = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
        actors = {str(actor.get_name()): actor for actor in actor_subsystem.get_all_level_actors()}
        counts = result["counts"]
        counts["saved_actors"] = len(actors)
        counts["saved_generated_actors"] = sum(actor.actor_has_tag(GENERATED) for actor in actors.values())
        mesh_assets = set()
        for actor in actors.values():
            for component in actor.get_components_by_class(unreal.StaticMeshComponent):
                mesh = component.get_editor_property("static_mesh")
                if mesh and mesh.get_path_name().startswith("/Game/Pereulki/"):
                    mesh_assets.add(mesh)
            if actor.actor_has_tag("Pereulki.InstanceCluster"):
                shapes = actor.get_components_by_class(unreal.HierarchicalInstancedStaticMeshComponent)
                if len(shapes) != 1:
                    result["issues"].append({"code": "hism_component_missing", "actor": actor.get_actor_label()})
                    continue
                counts["saved_hism_components"] += 1
                if str(actor.get_folder_path()).startswith("Растительность Terrain"):
                    counts["saved_grass_instances"] += shapes[0].get_instance_count()
            for tag in ("PlayerStart", "Litter", "Sun", "Moon", "Sky", "Fog", "NightLamp", "NightWindow",
                        "Decal", "Stars", "Leaf", "BirdSite", "RustleSite", "UnityAutumnCluster"):
                if actor.actor_has_tag(f"Pereulki.{tag}"):
                    counts[f"saved_{tag}"] += 1
        counts["native_mesh_assets_referenced_in_street"] = len(mesh_assets)
        counts["native_mesh_assets_using_nanite"] = sum(
            mesh.get_editor_property("nanite_settings").get_editor_property("enabled")
            for mesh in mesh_assets
        )
        autumn = TRANSFER / "SourceEvidence" / "StreetAutumnClusters.json"
        if autumn.is_file():
            data = read_json(autumn)
            counts["source_runtime_autumn_leaves"] = sum(data["leafCounts"])
            if counts["saved_UnityAutumnCluster"] != len(data["batches"]):
                result["issues"].append({"code": "incorrect_autumn_batch_count"})
        compare_positions(source, imported, actors, result)
        if counts["saved_PlayerStart"] != 1:
            result["issues"].append({"code": "bad_player_start_count"})
        expected_litter = len(source["cleanup"]["itemObjects"])
        if counts["saved_Litter"] != expected_litter:
            result["issues"].append({"code": "bad_litter_count", "expected": expected_litter})
        if counts["saved_grass_instances"] != imported["counts"].get("terrain_foliage_mesh_instances", 0):
            result["issues"].append({"code": "bad_saved_foliage_count"})
        world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
        prepare_physics()
        check_route_points(world, result)
        result["status"] = "verified_with_errors" if result["issues"] else "verified"
    except Exception:
        result["status"] = "failed"
        result["issues"].append({"code": "verification_crashed", "detail": traceback.format_exc()})
    finally:
        destination.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        unreal.log(f"Pereulki saved map verification: {result['status']} {dict(result['counts'])}")
    if result["status"] == "failed":
        raise RuntimeError(f"Saved map verification failed, see {destination}")


if __name__ == "__main__":
    verify()
