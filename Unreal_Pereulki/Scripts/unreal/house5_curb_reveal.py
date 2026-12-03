"""Update the existing House 5 ridge mesh without resaving the Street map."""

import gzip
import json
import os
from pathlib import Path
import sys

import unreal

sys.path.insert(0, str(Path(__file__).resolve().parent))
from courtyard5 import emit, hash_manifest, setup, snapshot
from courtyard5_curb_snow import STAMP, find_snow
from house5_snow_join_material import FOLDER, NAMES
from street_snow import asset_for_tile
from transfer_format import read_json


AUDIT = "House5CurbReveal"
MESH = f"{FOLDER}/SM_House5CurbRidge"
MATERIAL = f"{FOLDER}/{NAMES['body']}"
BASE = "PereulkiCurbRevealSource"


def scene_keys(context):
    return [hash_manifest(value) for value in snapshot(context)]


def curb_asset(context):
    actor = find_snow(context)
    if not actor:
        raise RuntimeError("The finished courtyard curb ridge is missing.")
    part = actor.get_component_by_class(unreal.StaticMeshComponent)
    if not part:
        raise RuntimeError("The courtyard ridge has no mesh component.")
    asset = part.get_editor_property("static_mesh")
    art = part.get_material(0)
    if (not asset or not art or asset.get_path_name().rsplit(".", 1)[0] != MESH or
        art.get_path_name().rsplit(".", 1)[0] != MATERIAL or
        art.get_editor_property("blend_mode") != unreal.BlendMode.BLEND_OPAQUE or
        part.get_collision_enabled() != unreal.CollisionEnabled.NO_COLLISION):
        raise RuntimeError("Apply the opaque 0.3.10 snow joins before adjusting the ridge.")
    return asset, art


def apply(context):
    transfer = context.project / "Transfer"
    with gzip.open(transfer / "House5SnowJoin" / "CurbReveal.json.gz", "rt", encoding="utf-8") as file:
        inputs = json.load(file)
    if inputs["source"] != read_json(transfer / "Data" / "street.json")["sourceSceneSha256"]:
        raise RuntimeError("The curb profiles were measured on a different Street map.")
    mesh, art = curb_asset(context)
    baseline = hash_manifest(inputs["baseline"])
    expected = hash_manifest(inputs["geometry"])
    existing = context.assets.get_metadata_tag(mesh, STAMP)
    if existing not in (baseline, expected) and context.assets.get_metadata_tag(mesh, BASE) != baseline:
        raise RuntimeError("The ridge no longer matches the original measured mesh.")
    state = {"scene": scene_keys(context), "geometry": expected, "source": baseline,
             "counts": inputs["metrics"]}
    mesh = asset_for_tile(context, MESH, inputs["geometry"], expected, art)
    context.assets.set_metadata_tag(mesh, BASE, baseline)
    if not context.assets.save_loaded_asset(mesh, only_if_is_dirty=False):
        raise RuntimeError("The refined curb ridge did not save.")
    check(context, state)
    return state


def check(context, state):
    mesh, _ = curb_asset(context)
    if (context.assets.get_metadata_tag(mesh, STAMP) != state["geometry"] or
        context.assets.get_metadata_tag(mesh, BASE) != state["source"] or
        scene_keys(context) != state["scene"]):
        raise RuntimeError("The saved profile or a protected Street actor changed.")


def main():
    context = setup()
    reports = context.project / "Saved" / AUDIT
    reports.mkdir(parents=True, exist_ok=True)
    baked = reports / "Applied.json"
    if os.environ.get("PEREULKI_CURB_REVEAL_VERIFY") == "1":
        state = read_json(baked)
        check(context, state)
        emit(reports / "Verified.json", state)
    else:
        state = apply(context)
        emit(baked, state)
    unreal.log(f"PEREULKI_CURB_REVEAL PASS {state['counts']}")


if __name__ == "__main__":
    main()
