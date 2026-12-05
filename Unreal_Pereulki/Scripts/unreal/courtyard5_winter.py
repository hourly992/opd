"""Apply and verify the winter treatment in the existing Street level."""

import importlib
import json
import os
from pathlib import Path
import sys
import traceback

import unreal

sys.path.insert(0, str(Path(__file__).resolve().parent))
from courtyard5 import MAP, emit, hash_manifest, setup, snapshot

PREFIX = "/Game/Pereulki/Courtyard5/Winter/"
MODULES = ("sky", "facades", "ground", "vegetation")
SNOW_RIBBON = "Pereulki.Courtyard5.CurbSnow"


def apply(context, report):
    before, old_materials, lighting = snapshot(context, omit_tag=SNOW_RIBBON)
    path = context.report_dir / "Applied.json"
    prior = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    protected = {name: before[name] for name in prior.get("protected_actors", before)}
    checksum = hash_manifest(protected)
    if prior and checksum != prior["geometry_hash"]:
        raise RuntimeError("The baseline actor manifest has changed since the preceding winter import")
    modules = os.environ.get("PEREULKI_WINTER_MODULES", ",".join(MODULES)).split(",")
    if not modules or any(name not in MODULES for name in modules):
        raise ValueError(f"Unknown winter module in {modules}")
    data = prior.get("modules", {})
    for name in modules:
        module = importlib.import_module("courtyard5_winter_" + name)
        data[name] = module.apply(context)
    after, materials, _ = snapshot(context, omit_tag=SNOW_RIBBON)
    modified = [name for name, value in before.items() if after.get(name) != value]
    new = {name: after[name][0] for name in set(after) - set(before)}
    if modified or any(kind != "DecalActor" for kind in new.values()):
        raise RuntimeError(f"Original geometry changed on {modified}; added actors: {new}")
    current_changes = {key: value for key, value in materials.items() if old_materials.get(key) != value}
    if any(not value.startswith(PREFIX) for value in current_changes.values()):
        raise RuntimeError("Material changes are not isolated in the winter asset folder")
    bindings = {key: value for key, value in materials.items() if value.startswith(PREFIX)}
    if not bindings or not context.levels.save_current_level():
        raise RuntimeError("Could not save the winter material overrides on Street")
    report.update(status="applied", geometry_hash=checksum, protected_actors=sorted(protected),
                  added_decals=sorted(set(prior.get("added_decals", [])) | set(new)),
                  modules=data, bindings=bindings, lighting_actors=lighting)


def verify(context, report):
    saved = json.loads((context.report_dir / "Applied.json").read_text(encoding="utf-8"))
    actors, bindings, lighting = snapshot(context, omit_tag=SNOW_RIBBON)
    originals = {name: actors[name] for name in saved["protected_actors"]}
    if saved["geometry_hash"] != hash_manifest(originals):
        raise RuntimeError("Saved actor, mesh, instance count or collision no longer matches the baseline")
    if set(actors) != set(originals) | set(saved["added_decals"]):
        raise RuntimeError("Unexpected actor inventory after reopening Street")
    if set(saved["modules"]) != set(MODULES):
        raise RuntimeError("Some winter modules have not been applied")
    for slot, path in saved["bindings"].items():
        if bindings.get(slot) != path:
            raise RuntimeError(f"Saved material binding {slot} does not match {path}")
    ground = saved["modules"]["ground"]
    prefixes = {"snow": "snow_02", "asphalt": "snow_01", "road": "asphalt_snow"}
    counts = {prefix: 0 for prefix in prefixes.values()}
    for row in ground["slots"]:
        prefix = prefixes.get(row["kind"])
        if prefix:
            if f"/Supplied/Instances/MI_{prefix}_" not in row["material"]:
                raise RuntimeError(f"Wrong supplied texture set on {row['actor']} slot {row['slot']}")
            counts[prefix] += 1
    for kind, prefix in prefixes.items():
        maps = ground["suppliedMaps"][kind]
        for role in ("Color", "NormalDX", "Roughness"):
            path = maps[role]
            texture = context.assets.load_asset(path)
            if (not isinstance(texture, unreal.Texture2D) or
                    texture.get_name() != f"T_{prefix}_{role}" or
                    texture.get_editor_property("srgb") != (role == "Color")):
                raise RuntimeError(f"Invalid saved texture {path}")
    report.update(status="verified", original_actors=len(originals),
                  added_decals=len(saved["added_decals"]), winter_bindings=len(saved["bindings"]),
                  distinct_materials=len(set(saved["bindings"].values())),
                  supplied_surface_slots=counts, verified_texture_maps=9, lighting_actors=lighting)


def main():
    context = setup()
    context.report_dir = context.project / "Saved" / "Courtyard5Winter"
    context.report_dir.mkdir(parents=True, exist_ok=True)
    checking = os.environ.get("PEREULKI_WINTER_VERIFY") == "1"
    path = context.report_dir / ("Verified.json" if checking else "Applied.json")
    report = {"status": "in_progress", "map": MAP}
    try:
        (verify if checking else apply)(context, report)
    except Exception:
        report.update(status="error", error=traceback.format_exc())
        raise
    finally:
        emit(path if report["status"] != "error" else path.with_suffix(".error.json"), report)
    unreal.log(f"PEREULKI_WINTER {report['status']} {path}")


if __name__ == "__main__":
    main()
