"""Add batches from the original Unity autumn-cluster generator to the saved Street map."""

from hashlib import sha1
import json
import math
from pathlib import Path
import sys

import unreal

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "unreal"))
from import_street import MAP, PROJECT, STATIC, TRANSFER, StreetImport, make_transform
from transfer_format import matrix, read_json
from unity_material_specs import slug


TAG = "Pereulki.UnityAutumnCluster"


def add_clusters(importer, evidence, street):
    if evidence["version"] != 1 or evidence["sourceSceneSha256"] != street["sourceSceneSha256"]:
        raise ValueError("The autumn cluster export does not match the imported Unity Street revision")
    if sum(evidence["leafCounts"]) * 4 != sum(mesh["vertexCount"] for mesh in evidence["meshes"]):
        raise ValueError("The autumn cluster count does not match the source mesh vertex counts")
    importer.entries.update({mesh["id"]: mesh for mesh in evidence["meshes"]})

    manifest = read_json(TRANSFER / "Data/materials.json")
    records = {record["id"]: record for record in manifest["materials"]}
    materials = {}
    for material_id in {batch["material"] for batch in evidence["batches"]}:
        record = records[material_id]
        digest = sha1(material_id.encode("utf-8")).hexdigest()[:12]
        name = f"MI_{slug(record['name'])}_{digest}"
        material = importer.assets.load_asset(f"/Game/Pereulki/Materials/Unity/{name}")
        if not isinstance(material, unreal.MaterialInstanceConstant):
            raise RuntimeError(f"The saved original leaf material is missing: {name}")
        materials[material_id] = material

    assets = {batch["id"]: importer.get_mesh(batch["mesh"], vegetation=True) for batch in evidence["batches"]}
    old = [actor for actor in importer.actors.get_all_level_actors() if actor.actor_has_tag(TAG)]
    if old and not importer.actors.destroy_actors(old):
        raise RuntimeError("Cannot replace the previous migrated autumn cluster actors")

    # Unity expresses the threshold as relative projected height. UE static mesh components
    # use world-distance culling for the last LOD, so match this at the original camera FOV.
    camera = next((item for item in street["cameras"] if item["active"] and item["enabled"]), None)
    fov = camera["fieldOfView"] if camera else 60.0
    projection = 2 * math.tan(math.radians(fov / 2))
    for batch in evidence["batches"]:
        transform, affine = make_transform(matrix(batch["matrix"]))
        if affine:
            raise ValueError(f"The Unity leaf batch contains an unexpected affine transform: {batch['name']}")
        actor = importer.spawn_actor(unreal.StaticMeshActor, transform, batch["name"],
                                     "Природа/Скопления осенних листьев", (TAG, f"Pereulki.UnityId={batch['id']}"))
        mesh = actor.get_editor_property("static_mesh_component")
        mesh.set_mobility(STATIC)
        mesh.set_static_mesh(assets[batch["id"]])
        mesh.set_material(0, materials[batch["material"]])
        mesh.set_collision_profile_name("NoCollision")
        mesh.set_cast_shadow(False)
        mesh.set_editor_property("affect_distance_field_lighting", False)
        threshold = batch["screenRelativeTransitionHeight"]
        if threshold > 0:
            mesh.set_editor_property("ld_max_draw_distance", batch["lodSize"] * 100 / (projection * threshold))
    return len(assets)


def run():
    importer = StreetImport()
    evidence = read_json(TRANSFER / "SourceEvidence/StreetAutumnClusters.json")
    street = read_json(TRANSFER / "Data/street.json")
    if not importer.levels.load_level(MAP):
        raise RuntimeError("Cannot reopen the saved Street level")
    count = add_clusters(importer, evidence, street)
    if not importer.levels.save_current_level():
        raise RuntimeError("Could not save the leaf cluster actors in Street")
    result = {"batches": count, "leaves": dict(zip(evidence["categoryOrder"], evidence["leafCounts"])),
              "sourceSceneSha256": evidence["sourceSceneSha256"], "sourceScriptSha256": evidence["sourceScriptSha256"]}
    path = Path(PROJECT) / "Reports" / "UE5-Autumn-Clusters.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    unreal.log(f"PEREULKI_AUTUMN_CLUSTERS_IMPORTED batches={count} leaves={sum(evidence['leafCounts'])}")


if __name__ == "__main__":
    run()

