"""Apply or check the scoped House 5 art changes on the saved Street level."""

import hashlib
import importlib
import json
import os
from pathlib import Path
import sys
import traceback
from types import SimpleNamespace

import unreal


MAP = "/Game/Pereulki/Maps/Street"
FOLDER = "/Game/Pereulki/Courtyard5/"
COURTYARD_SNOWFALL_TAG = "Pereulki.Courtyard5.Snowfall"
STREET_SNOW_SCANS_TAG = "Pereulki.StreetSnow.Scans"
MODULES = ("courtyard5_facades", "courtyard5_surfaces", "courtyard5_vegetation")


def setup():
    project = Path(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir()))
    report_dir = project / "Saved" / "Courtyard5"
    report_dir.mkdir(parents=True, exist_ok=True)
    levels = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    if not levels.load_level(MAP):
        raise RuntimeError(f"Could not open {MAP}")
    return SimpleNamespace(
        project=project, report_dir=report_dir, levels=levels,
        actors=unreal.get_editor_subsystem(unreal.EditorActorSubsystem),
        assets=unreal.get_editor_subsystem(unreal.EditorAssetSubsystem),
    )


def material_path(material):
    return material.get_path_name() if material else ""


def vector(value):
    return [value.x + 0.0, value.y + 0.0, value.z + 0.0]


def transform_values(transform):
    q = transform.rotation
    return [vector(transform.translation), [q.x + 0.0, q.y + 0.0, q.z + 0.0, q.w + 0.0],
            vector(transform.scale3d)]


def snapshot(context, omit_tag=None, *, omit_tags=()):
    actors = {}
    bindings = {}
    lighting = {}
    for actor in context.actors.get_all_level_actors():
        if (omit_tag and actor.actor_has_tag(omit_tag)) or any(actor.actor_has_tag(tag) for tag in omit_tags):
            continue
        name = str(actor.get_name())
        kind = str(actor.get_class().get_name())
        transform = actor.get_actor_transform()
        meshes = []
        for component in actor.get_components_by_class(unreal.StaticMeshComponent):
            identifier = f"{name}/{component.get_name()}"
            mesh = component.get_editor_property("static_mesh")
            instanced = isinstance(component, unreal.InstancedStaticMeshComponent)
            meshes.append([
                str(component.get_name()), transform_values(component.get_relative_transform()),
                mesh.get_path_name() if mesh else "", str(component.get_collision_enabled()),
                component.get_instance_count() if instanced else 0,
            ])
            for index in range(component.get_num_materials()):
                bindings[f"{identifier}:{index}"] = material_path(component.get_material(index))
        if isinstance(actor, unreal.DecalActor):
            component = actor.get_component_by_class(unreal.DecalComponent)
            bindings[f"{name}/{component.get_name()}:0"] = material_path(component.get_decal_material())
        actors[name] = [kind, transform_values(transform), meshes]
        if kind in {"DirectionalLight", "SkyLight", "SkyAtmosphere", "PostProcessVolume",
                    "ExponentialHeightFog", "VolumetricCloud"}:
            lighting[name] = {"kind": kind, "label": actor.get_actor_label()}
    return actors, bindings, lighting


def emit(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def hash_manifest(actors):
    return hashlib.sha256(json.dumps(actors, sort_keys=True).encode("utf-8")).hexdigest()


def apply(context, report):
    before, original_bindings, lighting = snapshot(context)
    record = context.report_dir / "Applied.json"
    prior = json.loads(record.read_text(encoding="utf-8")) if record.exists() else {}
    original_names = prior.get("protected_actor_names", [])
    original = {name: before[name] for name in original_names} if original_names else before
    baseline_hash = hash_manifest(original)
    if original_names and baseline_hash != prior["protected_actor_hash"]:
        raise RuntimeError("The baseline actor manifest has changed since the preceding courtyard import")
    report["lighting_actors"] = lighting
    requested = os.environ.get("PEREULKI_COURTYARD5_MODULES")
    modules = tuple(requested.split(",")) if requested else MODULES
    if not modules or any(name not in MODULES for name in modules):
        raise ValueError(f"Invalid courtyard modules: {modules}")
    report["modules"] = {}
    for name in modules:
        module = importlib.import_module(name)
        report["modules"][name] = module.apply(context)
        if name == "courtyard5_vegetation":
            report["modules"][name]["lawn"] = module.apply_substrate(context)
    after, current_bindings, unused_lighting = snapshot(context)
    missing = sorted(set(before) - set(after))
    changed = sorted(name for name in set(before) & set(after) if before[name] != after[name])
    new = {name: after[name][0] for name in sorted(set(after) - set(before))}
    replacements = {
        key: {"original": original_bindings.get(key, ""), "courtyard": value}
        for key, value in current_bindings.items()
        if original_bindings.get(key) != value
    }
    scoped_bindings = {key: value for key, value in current_bindings.items() if value.startswith(FOLDER)}
    report.update(original_actors=len(original), new_actors={**prior.get("new_actors", {}), **new},
                  replaced_slots={**prior.get("replaced_slots", {}), **replacements},
                  scoped_bindings=scoped_bindings, protected_actor_hash=baseline_hash,
                  protected_actor_names=sorted(original))
    if missing or changed or any(kind != "DecalActor" for kind in new.values()):
        raise RuntimeError(f"Geometry guard failed. Missing={missing}, changed={changed}, new={new}")
    if any(not entry["courtyard"].startswith(FOLDER) for entry in replacements.values()):
        raise RuntimeError("A binding change points outside the isolated Courtyard5 asset folder")
    if not scoped_bindings or not context.levels.save_current_level():
        raise RuntimeError("Street was not saved with Courtyard5 material bindings")
    report["status"] = "applied"


def verify(context, report):
    authored = json.loads((context.report_dir / "Applied.json").read_text(encoding="utf-8"))
    if authored["status"] != "applied":
        raise RuntimeError("No complete application report to verify")
    actors, bindings, lighting = snapshot(context)
    checked = {name: actors[name] for name in authored["protected_actor_names"]}
    if hash_manifest(checked) != authored["protected_actor_hash"]:
        raise RuntimeError("A protected original actor or mesh changed on save")
    if set(actors) != set(checked) | set(authored["new_actors"]):
        raise RuntimeError("Unexpected actor inventory after reopening Street")
    for key, path in authored["scoped_bindings"].items():
        if bindings.get(key) != path:
            raise RuntimeError(f"Unsaved courtyard material {key}: {path}")
    report.update(status="verified", original_actors=len(checked),
                  added_decals=len(authored["new_actors"]), material_slots=len(authored["scoped_bindings"]),
                  distinct_materials=len(set(authored["scoped_bindings"].values())),
                  lighting_actors=lighting)


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    context = setup()
    checking = os.environ.get("PEREULKI_COURTYARD5_VERIFY") == "1"
    path = context.report_dir / ("Verified.json" if checking else "Applied.json")
    report = {"status": "in_progress", "map": MAP}
    try:
        (verify if checking else apply)(context, report)
    except Exception:
        report.update(status="error", error=traceback.format_exc())
        raise
    finally:
        emit(path if report["status"] != "error" else path.with_suffix(".error.json"), report)
    unreal.log(f"PEREULKI_COURTYARD5 {report['status']} {path}")


if __name__ == "__main__":
    main()
