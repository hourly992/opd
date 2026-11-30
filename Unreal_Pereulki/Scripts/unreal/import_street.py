"""Recreate Street as editable Unreal assets and actors from the Unity transfer."""

from collections import Counter, defaultdict
import hashlib
import importlib
import json
import math
import os
from pathlib import Path
import re
import sys
import traceback
import unicodedata

import unreal

SCRIPTS = Path(__file__).resolve().parents[1]
PROJECT = Path(os.environ.get("PEREULKI_ROOT", SCRIPTS.parent))
TRANSFER = Path(os.environ.get("PEREULKI_TRANSFER", PROJECT / "Transfer"))
sys.path[:0] = [str(SCRIPTS / "unreal"), str(SCRIPTS / "materials")]

from transfer_format import (
    IDENTITY, MeshData, area_basis, decompose, is_mirrored, linear_part, local_placement,
    matrix, multiply, read_json, read_placements, transform_point, unit_vector,
    vec, vector_to_unreal,
)
from instanced_materials import ensure_instanced_material, ensure_usage


MAP = "/Game/Pereulki/Maps/Street"
DESTINATION = "/Game/Pereulki"
REPORT = Path(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_saved_dir())) / "StreetImport.json"
GENERATED = "Pereulki.Imported"
STATIC = unreal.ComponentMobility.STATIC
MOVABLE = unreal.ComponentMobility.MOVABLE


def name_for(label, identity):
    ascii_name = unicodedata.normalize("NFKD", label).encode("ascii", "ignore").decode()
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", ascii_name).strip("_")[:56]
    digest = hashlib.sha256(str(identity).encode("utf-8")).hexdigest()[:16]
    return f"{cleaned or 'Unity'}_{digest}"


def value_vector(value, factor=1):
    return unreal.Vector(*vector_to_unreal(vec(value), factor))


def make_transform(value):
    position, quaternion, scale, affine = decompose(value)
    transform = unreal.Transform()
    transform.translation = unreal.Vector(*position)
    transform.rotation = unreal.Quat(*quaternion)
    transform.scale3d = unreal.Vector(*scale)
    return transform, affine


def unreal_color(value):
    channels = [value.get(key, 1.0) for key in "rgba"] if isinstance(value, dict) else value
    return unreal.LinearColor(*channels)


def component_property(component, name, value):
    component.set_editor_property(name, value)


class StreetImport:
    def __init__(self):
        self.actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
        self.levels = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
        self.mesh_editor = unreal.get_editor_subsystem(unreal.StaticMeshEditorSubsystem)
        self.subobjects = unreal.get_engine_subsystem(unreal.SubobjectDataSubsystem)
        self.assets = unreal.get_editor_subsystem(unreal.EditorAssetSubsystem)
        self.count = Counter()
        self.issues = []
        self.entries = {}
        self.world = None
        self.meshes = {}
        self.exact_lods = {}
        self.collision_ids = set()
        self.materials = None
        self.source = {}
        self.objects = {}
        self.lamp_ids = set()
        self.litter = set()
        self.placements = {}
        bad_assets = os.environ.get("PEREULKI_REBUILD_MESHES")
        self.rebuild_assets = set(Path(bad_assets).read_text(encoding="utf-8").splitlines()) if bad_assets else set()
        self.scene_bound = [math.inf, math.inf, math.inf, -math.inf, -math.inf, -math.inf]

    def issue(self, level, code, message, **context):
        entry = {"level": level, "code": code, "message": str(message), **context}
        self.issues.append(entry)
        writer = unreal.log_error if level == "error" else unreal.log_warning
        writer(f"{code}: {message}" + (f" {context!r}" if context else ""))

    def phase(self, text):
        unreal.log(f"Pereulki: {text}")
        self.save_report("in_progress")

    def save_report(self, status):
        REPORT.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "status": status,
            "scene": self.source.get("scene"),
            "sourceSceneSha256": self.source.get("sourceSceneSha256"),
            "counts": dict(self.count),
            "boundsUnrealCm": self.scene_bound if all(map(math.isfinite, self.scene_bound)) else [],
            "issues": self.issues,
            "actors": self.placements,
        }
        temp = REPORT.with_suffix(".tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(REPORT)

    def run(self):
        self.source = read_json(TRANSFER / "Data" / "street.json")
        if self.source["version"] != 1:
            raise ValueError(f"Unsupported street manifest version {self.source['version']}")
        self.entries = {row["id"]: row for row in self.source["meshes"]}
        self.objects = {row["id"]: row for row in self.source["objects"]}
        nav_path = TRANSFER / "SourceEvidence" / "StreetNavigation.json"
        if nav_path.is_file():
            navigation = read_json(nav_path)
            self.lamp_ids = {light for network in navigation["lampNetworks"] for light in network["lamps"]}
        self.litter = set(self.source.get("cleanup", {}).get("itemObjects", []))
        self.collision_ids = {row["mesh"] for row in self.source["colliders"]
                              if row["active"] and row["enabled"] and row["mesh"]}
        for entry in self.source.get("issues", []):
            self.issue("warning", "unity_" + entry["code"], entry["message"],
                       source=entry["path"], active=entry["active"])
        for key in ("meshes", "objects", "colliders", "instances", "lights", "decals", "particles", "foliage"):
            self.count[f"source_{key}"] = len(self.source.get(key, []))
        module = os.environ.get("PEREULKI_MATERIAL_MODULE", "import_materials")
        material_importer = importlib.import_module(module).MaterialImporter
        self.materials = material_importer(os.environ.get("PEREULKI_UNITY_SOURCE", ""),
                                           self.issue, transfer_root=TRANSFER)

        self.phase("create or open Street")
        self.assets.make_directory(f"{DESTINATION}/Maps")
        if self.assets.does_asset_exist(MAP):
            if not self.levels.load_level(MAP):
                raise RuntimeError(f"Unable to open {MAP}")
            generated = [actor for actor in self.actors.get_all_level_actors() if actor.actor_has_tag(GENERATED)]
            if generated and not self.actors.destroy_actors(generated):
                raise RuntimeError("Could not clear previously imported actors")
        elif not self.levels.new_level(MAP, is_partitioned_world=False):
            raise RuntimeError(f"Unable to create {MAP}")

        self.world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
        self.setup_lods()
        self.phase("import the visible Unity meshes and renderer placements")
        self.import_renderers()
        self.levels.save_current_level()
        self.phase("import Terrain foliage and collision")
        self.import_foliage()
        self.import_colliders()
        self.levels.save_current_level()
        self.phase("preserve spawn and import the original lighting anchors")
        self.import_spawn()
        self.import_lights()
        self.import_decals()
        self.import_particle_anchors()
        self.import_weather()
        from import_labels import import_labels
        self.count["text_labels"] = import_labels(TRANSFER, self.actors)
        self.materials.import_standalone()
        from import_gameplay import import_gameplay
        self.count["gameplay_asset_groups"] = len(import_gameplay(self.source, TRANSFER, self.materials, self.issue))
        autumn_source = TRANSFER / "SourceEvidence" / "StreetAutumnClusters.json"
        if autumn_source.is_file():
            sys.path.insert(0, str(SCRIPTS / "export"))
            from import_autumn_clusters import add_clusters
            self.count["runtime_autumn_leaf_batches"] = add_clusters(self, read_json(autumn_source), self.source)
        if not self.levels.save_current_level():
            raise RuntimeError(f"Unreal could not save {MAP}")
        if not self.assets.save_directory(DESTINATION, only_if_is_dirty=True, recursive=True):
            self.issue("error", "save_assets", "One or more assets could not be saved")
        self.save_report("imported_with_errors" if any(i["level"] == "error" for i in self.issues) else "imported")
        unreal.log(f"Pereulki: import saved with {dict(self.count)}")

    def set_actor(self, actor, label, folder, extra_tags=()):
        if actor is None:
            raise RuntimeError(f"Failed to spawn {label}")
        actor.set_actor_label(label)
        actor.set_folder_path(folder[:950])
        actor.set_editor_property("tags", [GENERATED, *extra_tags])
        return actor

    def spawn_actor(self, actor_class, transform, label, folder, tags=()):
        position = transform.translation
        actor = self.actors.spawn_actor_from_class(actor_class, position, transform.rotation.rotator())
        actor = self.set_actor(actor, label, folder, tags)
        actor.set_actor_scale3d(transform.scale3d)
        return actor

    def asset_materials(self, ids):
        return [self.materials.resolve(mid) if mid else None for mid in ids]

    def make_dynamic(self, mesh_id, bake, pane_seeds):
        entry = self.entries[mesh_id]
        data = MeshData(entry, TRANSFER / entry["file"])
        mirrored = False
        vertices, normals = data.vertices, data.normals
        if bake is not None:
            areas = area_basis(bake)
            mirrored = is_mirrored(bake, areas)
            sign = -1.0 if mirrored else 1.0
            vertices = [transform_point(bake, position) for position in vertices]
            normals = [unit_vector(tuple(axis * sign for axis in transform_point(areas, normal, True)))
                       for normal in normals]
        dynamic = unreal.new_object(unreal.DynamicMesh)
        uvs = list(data.uvs)
        if pane_seeds and not uvs[7] and uvs[0] and len(uvs[0][0]) > 2:
            uvs[7] = [(uv[2], 0.0) for uv in uvs[0]]
        last_channel = max((i for i, uv in enumerate(uvs) if uv), default=0)
        unreal.GeometryScript_UVs.set_num_uv_sets(dynamic, last_channel + 1)
        for submesh, (topology, index_list) in enumerate(data.submeshes):
            if topology == "Quads":
                index_list = [index for a, b, c, d in zip(*[iter(index_list)] * 4) for index in (a, b, c, a, c, d)]
            elif topology != "Triangles":
                self.issue("warning", "mesh_topology", f"Unsupported topology {topology}", mesh=entry["name"])
                continue
            if index_list and max(index_list) >= len(vertices):
                raise ValueError(f"{entry['name']} contains invalid vertex indices")
            # MeshDescription uses clockwise front faces in UE space.
            # The Unity (Z,X,Y) axis permutation preserves the determinant.
            triangles = [(a, b, c) if mirrored else (a, c, b)
                         for a, b, c in zip(index_list[::3], index_list[1::3], index_list[2::3])
                         if a != b and b != c and c != a]
            if not triangles:
                continue
            # Geometry Script appends the buffer for each material section.
            # Only send that section's vertices so unused copies never accumulate.
            indices, remapped = self.section_indices(triangles)
            buffer = unreal.GeometryScriptSimpleMeshBuffers(
                vertices=[value_vector(vertices[index], 100.0) for index in indices],
                triangles=[unreal.IntVector(a, b, c) for a, b, c in remapped],
            )
            if normals:
                buffer.set_editor_property("normals", [value_vector(normals[index]) for index in indices])
            if data.colors:
                buffer.set_editor_property("vertex_colors", [
                    unreal.LinearColor(*(channel / 255.0 for channel in data.colors[index])) for index in indices
                ])
            for channel, values in enumerate(uvs[:last_channel + 1]):
                if values:
                    coords = [unreal.Vector2D(values[index][0], 1.0 - values[index][1]
                                              if len(values[index]) > 1 else 0.0) for index in indices]
                else:
                    coords = [unreal.Vector2D(0, 0)] * len(indices)
                buffer.set_editor_property(f"uv{channel}", coords)
            unreal.GeometryScript_MeshEdits.append_buffers_to_mesh(dynamic, buffer, material_id=submesh,
                                                                    defer_change_notifications=True)
        if dynamic.get_triangle_count() == 0:
            raise ValueError(f"No triangulated surfaces in {entry['name']}")
        return dynamic

    def section_indices(self, triangles):
        indices = []
        vertices = {}
        faces = []
        edge_counts = Counter()
        face_ids = set()
        for triangle in triangles:
            a, b, c = triangle
            edges = tuple(tuple(sorted(pair)) for pair in ((a, b), (b, c), (c, a)))
            face = tuple(sorted(triangle))
            # UE's DynamicMesh admits at most two faces per edge. A detached
            # triangle keeps the source surface and corner attributes.
            if face in face_ids or any(edge_counts[edge] == 2 for edge in edges):
                offset = len(indices)
                indices.extend(triangle)
                faces.append((offset, offset + 1, offset + 2))
                self.count["source_triangles_detached_to_preserve_nonmanifold_surfaces"] += 1
                continue
            face_ids.add(face)
            edge_counts.update(edges)
            positions = []
            for index in triangle:
                if index not in vertices:
                    vertices[index] = len(indices)
                    indices.append(index)
                positions.append(vertices[index])
            faces.append(tuple(positions))
        return indices, faces

    def get_mesh(self, mesh_id, bake=None, lod_set=(), vegetation=False, pane_seeds=False):
        if not mesh_id:
            return None
        key = (mesh_id, bake, lod_set, vegetation, pane_seeds, "sections")
        if key in self.meshes:
            return self.meshes[key]
        entry = self.entries[mesh_id]
        slug = f"SM_{name_for(entry['name'], key)}"
        if slug in self.rebuild_assets:
            slug += "_Preserved"
        path = f"{DESTINATION}/Meshes/{slug}"
        if self.assets.does_asset_exist(path):
            asset = self.assets.load_asset(path)
            self.count["reused_mesh_assets"] += 1
        else:
            options = unreal.GeometryScriptCreateNewStaticMeshAssetOptions()
            options.set_editor_property("enable_recompute_normals", not entry["hasNormals"])
            options.set_editor_property("enable_recompute_tangents", True)
            options.set_editor_property("enable_collision", mesh_id in self.collision_ids)
            if mesh_id in self.collision_ids:
                options.set_editor_property("collision_mode", unreal.CollisionTraceFlag.CTF_USE_COMPLEX_AS_SIMPLE)
            triangle_count = sum(row["indexCount"] for row in entry["submeshes"]) // 3
            if triangle_count >= 12000 and not vegetation and not lod_set and mesh_id not in self.collision_ids:
                options.set_editor_property("enable_nanite", True)
                settings = options.get_editor_property("nanite_settings")
                settings.set_editor_property("enabled", True)
                options.set_editor_property("nanite_settings", settings)
                self.count["nanite_mesh_assets"] += 1
            dynamic = self.make_dynamic(mesh_id, bake, pane_seeds)
            if lod_set:
                lower = [self.make_dynamic(lod_id, bake, pane_seeds) for lod_id, _ in lod_set]
                asset, outcome = unreal.GeometryScript_NewAssetUtils.create_new_static_mesh_asset_from_mesh_lods(
                    [dynamic, *lower], path, options)
            else:
                asset, outcome = unreal.GeometryScript_NewAssetUtils.create_new_static_mesh_asset_from_mesh(
                    dynamic, path, options)
            if asset is None:
                raise RuntimeError(f"Static mesh conversion failed ({outcome}) for {entry['name']}")
            if lod_set:
                if self.mesh_editor is not None:
                    self.mesh_editor.set_lod_screen_sizes(asset, [1.0, *(size for _, size in lod_set)])
                else:
                    self.count["lod_assets_with_unreal_thresholds"] += 1
                self.count["source_lod_mesh_assets"] += 1
            self.assets.set_metadata_tag(asset, "PereulkiUnityWinding", "UE58")
            self.assets.save_loaded_asset(asset, only_if_is_dirty=True)
            self.count["created_mesh_assets"] += 1
            if self.count["created_mesh_assets"] % 100 == 0:
                unreal.log(f"Pereulki: {self.count['created_mesh_assets']} native mesh assets saved")
                unreal.SystemLibrary.collect_garbage()
        self.meshes[key] = asset
        return asset

    def setup_lods(self):
        rows = defaultdict(list)
        for row in self.source["instances"]:
            if row["active"] and row["enabled"] and row["lodGroup"]:
                rows[row["lodGroup"]].append(row)
        for group in self.source.get("lodGroups", []):
            levels = group.get("levels", [])
            by_level = defaultdict(list)
            for row in rows[group["id"]]:
                by_level[row["lodLevel"]].append(row)
            valid = group["enabled"] and len(by_level[0]) == 1 and len(levels) > 1
            if valid:
                primary = by_level[0][0]
                lower = []
                for index, level in enumerate(levels[1:], start=1):
                    if len(by_level[index]) != 1:
                        break
                    other = by_level[index][0]
                    if other["matrix"] != primary["matrix"] or other["materials"] != primary["materials"]:
                        break
                    lower.append((other["mesh"], levels[index - 1]["transitionHeight"]))
                if len(lower) == len(levels) - 1:
                    self.exact_lods[primary["id"]] = tuple(lower)
                    self.count["matching_source_lod_groups"] += 1
                    continue
            if group["enabled"] and group["active"] and len(levels) > 1:
                self.count["source_lod_groups_represented_by_lod0"] += 1

    def materials_for_component(self, component, ids):
        material_slots = component.get_num_materials()
        mesh = component.get_editor_property("static_mesh")
        use_nanite = mesh and mesh.get_editor_property("nanite_settings").get_editor_property("enabled")
        is_instanced = isinstance(component, unreal.InstancedStaticMeshComponent)
        for index, material in enumerate(self.asset_materials(ids[:material_slots])):
            if material:
                if is_instanced:
                    ensure_instanced_material(material)
                if use_nanite:
                    ensure_usage(material, unreal.MaterialUsage.MATUSAGE_NANITE)
                component.set_material(index, material)
        if len(ids) > material_slots:
            self.count["extra_renderer_material_slots"] += len(ids) - material_slots

    def set_render_options(self, component, material_ids, shadow, *, collide=False):
        self.materials_for_component(component, material_ids)
        component.set_cast_shadow(shadow != "Off")
        if shadow == "ShadowsOnly":
            component.set_editor_property("render_in_main_pass", False)
        elif shadow == "TwoSided":
            component.set_editor_property("cast_shadow_as_two_sided", True)
        component.set_collision_profile_name("BlockAll" if collide else "NoCollision")

    def make_cluster(self, asset, transforms, label, folder, material_ids, shadow, cull=0):
        actor = self.actors.spawn_actor_from_class(unreal.Actor, unreal.Vector(), unreal.Rotator())
        actor = self.set_actor(actor, label, folder, ("Pereulki.InstanceCluster",))
        roots = self.subobjects.k2_gather_subobject_data_for_instance(actor)
        params = unreal.AddNewSubobjectParams(parent_handle=roots[0],
                                                new_class=unreal.HierarchicalInstancedStaticMeshComponent)
        handle, reason = self.subobjects.add_new_subobject(params)
        if not unreal.SubobjectDataBlueprintFunctionLibrary.is_handle_valid(handle):
            raise RuntimeError(f"Cannot create HISM component for {label}: {reason}")
        data = self.subobjects.k2_find_subobject_data_from_handle(handle)
        component = unreal.SubobjectDataBlueprintFunctionLibrary.get_object(data)
        root = actor.get_editor_property("root_component")
        if root is not None:
            root.set_mobility(STATIC)
        component.set_mobility(STATIC)
        component.set_static_mesh(asset)
        self.set_render_options(component, material_ids, shadow)
        if cull > 0:
            component.set_cull_distances(int(cull * 0.8), int(cull))
            component.set_world_position_offset_disable_distance(int(cull))
            component.set_editor_property("affect_distance_field_lighting", False)
        component.add_instances(transforms, False, True, False)
        self.count["hism_clusters"] += 1
        return actor

    def renderer_folder(self, row, prefix="Геометрия Unity"):
        parts = row["path"].split("/")[:-1]
        return "/".join([prefix, *parts[:5]])

    def include_bounds(self, row):
        center = vector_to_unreal(vec(row["boundsCenter"]), 100)
        size = vector_to_unreal(vec(row["boundsSize"]), 50)
        for index in range(3):
            self.scene_bound[index] = min(self.scene_bound[index], center[index] - size[index])
            self.scene_bound[index + 3] = max(self.scene_bound[index + 3], center[index] + size[index])

    def import_renderers(self):
        grouped = defaultdict(list)
        for row in self.source["instances"]:
            if not (row["active"] and row["enabled"]) or row["forceRenderingOff"]:
                self.count["disabled_renderers_kept_in_manifest"] += 1
                continue
            if row["lodLevel"] > 0:
                self.count["lower_lod_renderers_kept_in_manifest"] += 1
                continue
            entry = self.entries.get(row["mesh"])
            if entry and not any(part["indexCount"] for part in entry["submeshes"]):
                self.count["authored_empty_source_renderers"] += 1
                continue
            try:
                self.prepare_renderer(row, grouped)
            except Exception as exception:
                self.issue("error", "renderer_prepare", exception, source=row["path"], sourceId=row["id"])
        for key, rows in grouped.items():
            asset, ids, shadow, folder, tags = key
            if len(rows) >= 3 and not tags:
                try:
                    actor = self.make_cluster(asset, [transform for _, transform in rows],
                                              f"{rows[0][0]['name']} × {len(rows)}", folder, ids, shadow)
                    actor_id = str(actor.get_name())
                    for index, (row, _) in enumerate(rows):
                        self.placements[row["id"]] = {"actor": actor_id, "instance": index}
                    self.count["migrated_visible_renderers"] += len(rows)
                    continue
                except Exception as exception:
                    self.issue("warning", "cluster_fallback", exception, source=rows[0][0]["path"])
            for row, transform in rows:
                try:
                    self.import_single_renderer(row, transform, asset, ids, shadow, folder, tags)
                except Exception as exception:
                    self.issue("error", "renderer_spawn", exception, source=row["path"], sourceId=row["id"])

    def prepare_renderer(self, row, grouped):
        affine = matrix(row["matrix"])
        transform, bake_transform = make_transform(affine)
        bake = linear_part(affine) if bake_transform else None
        if bake_transform:
            self.count["exact_baked_affine_renderers"] += 1
        ids = tuple(row["materials"])
        tags = []
        if row["objectId"] in self.litter:
            tags += ["Pereulki.Litter", f"Pereulki.ItemId={row['name']}"]
        if any(self.materials.is_window(mid) for mid in ids if mid):
            tags.append("Pereulki.NightWindow")
        if any(self.materials.is_lamp(mid) for mid in ids if mid):
            tags.append("Pereulki.NightLampMesh")
        lods = self.exact_lods.get(row["id"], ())
        is_vegetation = bool(row["lodGroup"]) or any(
            word in row["path"].casefold() for word in ("дерев", "трава", "куст", "foliage", "grass")
        )
        asset = self.get_mesh(row["mesh"], bake, lods, vegetation=is_vegetation,
                              pane_seeds="Pereulki.NightWindow" in tags)
        if asset is None:
            raise ValueError("Renderer has no exported mesh")
        folder = self.renderer_folder(row)
        self.include_bounds(row)
        group = (asset, ids, row["shadowCasting"], folder, tuple(tags))
        grouped[group].append((row, transform))

    def import_single_renderer(self, row, transform, asset, ids, shadow, folder, tags):
        actor = self.spawn_actor(unreal.StaticMeshActor, transform, row["name"], folder,
                                 (*tags, f"Pereulki.UnityId={row['id']}"))
        component = actor.get_editor_property("static_mesh_component")
        component.set_mobility(STATIC)
        component.set_static_mesh(asset)
        self.set_render_options(component, ids, shadow, collide=False)
        if "Pereulki.Litter" in tags:
            self.attach_litter_collision(actor, component)
        self.placements[row["id"]] = {"actor": str(actor.get_name())}
        self.count["migrated_visible_renderers"] += 1

    def attach_litter_collision(self, actor, component):
        component.set_collision_enabled(unreal.CollisionEnabled.QUERY_ONLY)
        component.set_collision_response_to_all_channels(unreal.CollisionResponseType.ECR_IGNORE)
        component.set_collision_response_to_channel(unreal.CollisionChannel.ECC_VISIBILITY,
                                                     unreal.CollisionResponseType.ECR_BLOCK)
        box = unreal.BoxComponent
        roots = self.subobjects.k2_gather_subobject_data_for_instance(actor)
        handle, reason = self.subobjects.add_new_subobject(
            unreal.AddNewSubobjectParams(parent_handle=roots[-1], new_class=box))
        if not unreal.SubobjectDataBlueprintFunctionLibrary.is_handle_valid(handle):
            raise RuntimeError(f"Cannot attach original litter collider: {reason}")
        data = self.subobjects.k2_find_subobject_data_from_handle(handle)
        shape = unreal.SubobjectDataBlueprintFunctionLibrary.get_object(data)
        source_id = next((tag.split("=", 1)[1] for tag in map(str, actor.tags)
                          if tag.startswith("Pereulki.UnityId=")), None)
        source = next((row for row in self.source["instances"] if row["id"] == source_id), None)
        match = next((row for row in self.source["colliders"]
                      if source and row["objectId"] == source["objectId"] and row["type"] == "BoxCollider"), None)
        if match:
            shape.set_relative_location(value_vector(match["center"], 100), False, True)
            shape.set_box_extent(value_vector(match["size"], 50))
        else:
            shape.set_box_extent(unreal.Vector(12, 12, 12))
        shape.set_collision_enabled(unreal.CollisionEnabled.QUERY_ONLY)
        shape.set_collision_response_to_all_channels(unreal.CollisionResponseType.ECR_IGNORE)
        shape.set_collision_response_to_channel(unreal.CollisionChannel.ECC_VISIBILITY,
                                                unreal.CollisionResponseType.ECR_BLOCK)
        self.count["interactable_litter"] += 1

    def import_foliage(self):
        for row in self.source.get("foliage", []):
            if not (row["active"] and row["enabled"]):
                self.count["disabled_foliage_kept_in_manifest"] += row["count"]
                continue
            try:
                placements = list(read_placements(TRANSFER / row["file"], row["count"]))
                if not placements:
                    continue
                tile = matrix(row["matrix"])
                for part in row["parts"]:
                    prefab = matrix(part["matrix"])
                    transforms = self.foliage_transforms(placements, tile, prefab)
                    asset = self.get_mesh(part["mesh"], vegetation=True)
                    self.make_cluster(asset, transforms, f"{row['name']} · {part['name']} × {len(transforms)}",
                                      self.renderer_folder(row, "Растительность Terrain"),
                                      tuple(part["materials"]), part["shadowCasting"],
                                      row["drawDistance"] * 100.0)
                    self.count["terrain_foliage_mesh_instances"] += len(transforms)
                self.count["terrain_foliage_placements"] += len(placements)
            except Exception as exception:
                self.issue("error", "terrain_foliage", exception, source=row["path"], sourceId=row["id"])

    def foliage_transforms(self, placements, tile, prefab):
        if linear_part(tile) == IDENTITY and prefab == IDENTITY:
            transforms = []
            for x, y, z, yaw, width, height in placements:
                transform = unreal.Transform()
                transform.translation = unreal.Vector((z + tile[11]) * 100, (x + tile[3]) * 100, (y + tile[7]) * 100)
                transform.rotation = unreal.Quat(0, 0, math.sin(yaw / 2), math.cos(yaw / 2))
                transform.scale3d = unreal.Vector(width, width, height)
                transforms.append(transform)
            return transforms
        transforms = []
        for placement in placements:
            transform, needs_bake = make_transform(multiply(multiply(tile, local_placement(*placement)), prefab))
            if needs_bake:
                raise ValueError("A Terrain detail placement has non-representable affine shear")
            transforms.append(transform)
        return transforms

    def import_colliders(self):
        for row in self.source["colliders"]:
            if not (row["active"] and row["enabled"]):
                self.count["disabled_colliders_kept_in_manifest"] += 1
                continue
            if row["type"] == "CharacterController" or row["objectId"] in self.litter:
                continue
            entry = self.entries.get(row["mesh"])
            if entry and not any(part["indexCount"] for part in entry["submeshes"]):
                self.count["authored_empty_source_colliders"] += 1
                continue
            try:
                self.import_collider(row)
            except Exception as exception:
                self.issue("error", "collider", exception, source=row["path"], sourceId=row["id"])

    def import_collider(self, row):
        source_type = row["type"]
        original = matrix(row["matrix"])
        transform, bake = make_transform(original)
        label = f"{row['name']} · {source_type}"
        folder = self.renderer_folder(row, "Коллизии Unity")
        tags = (f"Pereulki.UnityCollider={row['id']}",)
        if source_type == "MeshCollider" and row["mesh"]:
            asset = self.get_mesh(row["mesh"], linear_part(original) if bake else None)
            actor = self.spawn_actor(unreal.StaticMeshActor, transform, label, folder, tags)
            shape = actor.get_editor_property("static_mesh_component")
            shape.set_static_mesh(asset)
            shape.set_mobility(STATIC)
            shape.set_cast_shadow(False)
            if row["convex"]:
                self.count["convex_source_colliders_using_triangle_surface"] += 1
        elif source_type in ("BoxCollider", "SphereCollider", "CapsuleCollider"):
            classes = {"BoxCollider": unreal.TriggerBox, "SphereCollider": unreal.TriggerSphere,
                       "CapsuleCollider": unreal.TriggerCapsule}
            center = transform_point(original, vec(row["center"]))
            transform.translation = value_vector(center, 100)
            if bake:
                self.issue("warning", "affine_primitive_collider", "Primitive collision uses Unity bounds for affine object",
                           source=row["path"])
                transform.translation = value_vector(row["boundsCenter"], 100)
            if source_type == "CapsuleCollider":
                if row["direction"] != 1:
                    local_axis = (1, 0, 0) if row["direction"] == 0 else (0, 0, 1)
                    direction = value_vector(unit_vector(transform_point(original, local_axis, True)))
                    transform.rotation = unreal.MathLibrary.make_rot_from_z(direction).quaternion()
            actor = self.spawn_actor(classes[source_type], transform, label, folder, tags)
            shape = actor.get_editor_property("collision_component")
            if source_type == "BoxCollider":
                shape.set_box_extent(value_vector(row["boundsSize" if bake else "size"], 50))
            elif source_type == "SphereCollider":
                shape.set_sphere_radius(row["radius"] * 100)
            else:
                shape.set_capsule_size(row["radius"] * 100, max(row["radius"], row["height"] * 0.5) * 100)
        elif source_type == "TerrainCollider":
            self.count["terrain_colliders_requiring_height_surface"] += 1
            return
        else:
            self.issue("error", "collider_type", f"Unmapped collider: {source_type}", source=row["path"])
            return
        actor.set_actor_hidden_in_game(True)
        shape.set_visibility(False)
        shape.set_collision_profile_name("OverlapAll" if row["trigger"] else "BlockAll")
        shape.set_editor_property("generate_overlap_events", row["trigger"])
        self.count["migrated_colliders"] += 1

    def import_spawn(self):
        cleanup = self.source.get("cleanup", {})
        anchor = self.objects.get(cleanup.get("arrivalObject")) or self.objects.get(cleanup.get("playerObject"))
        if anchor is None:
            self.issue("error", "player_spawn_source", "Unity first-person start was not located")
            return
        controller = next((row for row in self.source["colliders"] if
                           row["objectId"] == cleanup.get("playerObject")
                           and row["type"] == "CharacterController"), None)
        transform, _ = make_transform(matrix(anchor["matrix"]))
        center = vec(controller["center"])[1] if controller else 0.92
        transform.translation += unreal.Vector(0, 0, center * 100)
        transform.scale3d = unreal.Vector(1, 1, 1)
        rotation = transform.rotation.rotator()
        transform.rotation = unreal.Rotator(pitch=0, yaw=rotation.yaw, roll=0).quaternion()
        self.spawn_actor(unreal.PlayerStart, transform, anchor["name"], "Игровые системы",
                         ("Pereulki.PlayerStart",))
        self.count["source_player_starts"] += 1

    def import_lights(self):
        actor_types = {"Directional": (unreal.DirectionalLight, unreal.DirectionalLightComponent),
                       "Point": (unreal.PointLight, unreal.PointLightComponent),
                       "Spot": (unreal.SpotLight, unreal.SpotLightComponent),
                       "Rectangle": (unreal.RectLight, unreal.RectLightComponent),
                       "Area": (unreal.RectLight, unreal.RectLightComponent)}
        sun = moon = None
        source_cycle = self.source.get("dayNight", {})
        for row in self.source["lights"]:
            if not row["active"]:
                self.count["inactive_lights_kept_in_manifest"] += 1
                continue
            pair = actor_types.get(row["type"])
            if pair is None:
                self.issue("warning", "unsupported_light", row["type"], source=row["path"])
                continue
            try:
                folded = row["path"].casefold()
                tag = ""
                if row["type"] == "Directional":
                    if row["id"] == source_cycle.get("sunLight"):
                        tag = "Pereulki.Sun"
                    elif row["id"] == source_cycle.get("moonLight"):
                        tag = "Pereulki.Moon"
                    else:
                        tag = "Pereulki.DayFill"
                elif any(token in folded for token in ("окн", "window")):
                    tag = "Pereulki.WindowLight"
                elif (row["id"] in self.lamp_ids or row["id"] in source_cycle.get("entranceLights", []) or
                      any(token in folded for token in ("ламп", "фонар", "courtyard", "lamp", "light", "свет"))):
                    tag = "Pereulki.NightLamp"
                transform, _ = make_transform(matrix(row["matrix"]))
                transform.scale3d = unreal.Vector(1, 1, 1)
                tags = [f"Pereulki.UnityLight={row['id']}"]
                if tag:
                    tags.append(tag)
                light = self.spawn_actor(pair[0], transform, row["name"], "Освещение/Источники Unity", tags)
                component = light.get_component_by_class(pair[1])
                component.set_mobility(MOVABLE)
                component.set_light_color(unreal_color(row["color"]), srgb=False)
                if row["useColorTemperature"]:
                    component.set_temperature(row["colorTemperature"])
                    component.set_use_temperature(True)
                component.set_cast_shadows(row["shadowType"] != "None")
                component.set_volumetric_scattering_intensity(
                    min(1.0, row["volumetricDimmer"]) if row["affectsVolumetrics"] else 0.0)
                intensity = max(0.0, float(row["intensity"]) * float(row["lightDimmer"]))
                if row["type"] != "Directional":
                    unit_table = {"Lumen": unreal.LightUnits.LUMENS, "Candela": unreal.LightUnits.CANDELAS,
                                  "Lux": unreal.LightUnits.CANDELAS, "Nit": unreal.LightUnits.LUMENS,
                                  "Ev100": unreal.LightUnits.CANDELAS}
                    component.set_editor_property("intensity_units",
                                                  unit_table.get(row["unit"], unreal.LightUnits.LUMENS))
                    component.set_attenuation_radius(max(1, float(row["range"]) * 100))
                if row["type"] == "Spot":
                    component.set_outer_cone_angle(min(88.0, row["spotAngle"] * 0.5))
                    component.set_inner_cone_angle(min(87.5, row["innerSpotAngle"] * 0.5))
                elif row["type"] in ("Rectangle", "Area"):
                    component.set_source_width(max(1.0, row["areaSize"][0] * 100))
                    component.set_source_height(max(1.0, row["areaSize"][1] * 100))
                if tag == "Pereulki.Sun" and sun is None:
                    sun = light
                elif tag == "Pereulki.Moon" and moon is None:
                    moon = light
                component.set_intensity(intensity)
                if tag in ("Pereulki.NightLamp", "Pereulki.WindowLight"):
                    component.set_visibility(False)
                elif tag == "Pereulki.DayFill":
                    component.set_visibility(False)
                elif not row["enabled"] and tag not in ("Pereulki.Sun", "Pereulki.Moon"):
                    component.set_visibility(False)
                self.count["source_light_actors"] += 1
                self.count[f"lights_{tag.removeprefix('Pereulki.') or 'other'}"] += 1
            except Exception as exception:
                self.issue("error", "light", exception, source=row["path"], sourceId=row["id"])
        self.setup_atmosphere(sun, moon)

    def environment_actor(self, kind, label, tag="", position=None, rotation=None):
        actor = self.actors.spawn_actor_from_class(kind, position or unreal.Vector(), rotation or unreal.Rotator())
        return self.set_actor(actor, label, "Освещение/Атмосфера UE", (tag,) if tag else ())

    def setup_atmosphere(self, sun, moon):
        if sun is None:
            sun = self.environment_actor(unreal.DirectionalLight, "Солнце", "Pereulki.Sun")
        if moon is None:
            moon = self.environment_actor(unreal.DirectionalLight, "Луна", "Pereulki.Moon")
        sun_comp = sun.get_component_by_class(unreal.DirectionalLightComponent)
        moon_comp = moon.get_component_by_class(unreal.DirectionalLightComponent)
        for index, light in enumerate((sun_comp, moon_comp)):
            light.set_mobility(MOVABLE)
            component_property(light, "atmosphere_sun_light", True)
            component_property(light, "atmosphere_sun_light_index", index)
            light.set_forward_shading_priority(20 if index == 0 else 10)
        sun.set_actor_rotation(unreal.Rotator(pitch=-24, yaw=30, roll=0), False)
        sun_comp.set_intensity(27500)
        moon.set_actor_rotation(unreal.Rotator(pitch=-33, yaw=-140, roll=0), False)
        moon_comp.set_intensity(0)
        self.environment_actor(unreal.SkyAtmosphere, "Небо")
        sky = self.environment_actor(unreal.SkyLight, "Отражённый свет неба", "Pereulki.Sky")
        sky_comp = sky.get_component_by_class(unreal.SkyLightComponent)
        sky_comp.set_mobility(MOVABLE)
        sky_comp.set_real_time_capture(True)
        sky_comp.set_intensity(1.0)
        fog_actor = self.environment_actor(unreal.ExponentialHeightFog, "Осенний туман", "Pereulki.Fog",
                                           unreal.Vector(0, 0, -65))
        fog = fog_actor.get_component_by_class(unreal.ExponentialHeightFogComponent)
        fog.set_fog_density(0.022)
        fog.set_fog_height_falloff(0.20)
        fog.set_start_distance(800.0)
        fog.set_fog_max_opacity(0.48)
        fog.set_volumetric_fog(True)
        fog.set_volumetric_fog_distance(14000.0)
        volume = self.environment_actor(unreal.PostProcessVolume, "Экспозиция осенней улицы")
        volume.set_editor_property("unbound", True)
        settings = volume.get_editor_property("settings")
        settings.set_editor_property("override_auto_exposure_bias", True)
        settings.set_editor_property("auto_exposure_bias", -0.12)
        volume.set_editor_property("settings", settings)
        material = self.materials.create_star_material()
        if material:
            stars = self.environment_actor(unreal.StaticMeshActor, "Звёздное небо Unity", "Pereulki.Stars")
            stars.set_actor_scale3d(unreal.Vector(4000, 4000, 4000))
            shell = stars.get_editor_property("static_mesh_component")
            shell.set_static_mesh(self.assets.load_asset("/Engine/BasicShapes/Sphere"))
            shell.set_mobility(MOVABLE)
            shell.set_material(0, material)
            shell.set_cast_shadow(False)
            shell.set_collision_profile_name("NoCollision")
            shell.set_editor_property("affect_distance_field_lighting", False)

    def import_decals(self):
        for row in self.source["decals"]:
            if not (row["active"] and row["enabled"]):
                continue
            try:
                material = self.materials.resolve(row["material"])
                if material is None:
                    raise ValueError("Decal material missing")
                transform, bake = make_transform(matrix(row["matrix"]))
                center = transform_point(matrix(row["matrix"]), vec(row["pivot"]))
                transform.translation = value_vector(center, 100)
                if row["scaleMode"] != "InheritFromHierarchy":
                    transform.scale3d = unreal.Vector(1, 1, 1)
                actor = self.spawn_actor(unreal.DecalActor, transform, row["name"],
                                         self.renderer_folder(row, "Декали Unity"), ("Pereulki.Decal",))
                decal = actor.get_editor_property("decal")
                decal.set_decal_material(material)
                decal.set_editor_property("decal_size", value_vector(row["size"], 50))
                decal.set_fade_screen_size(0.001)
                self.count["migrated_decals"] += 1
                if bake:
                    self.count["affine_decals_approximated"] += 1
            except Exception as exception:
                self.issue("error", "decal", exception, source=row["path"])

    def import_particle_anchors(self):
        for row in self.source.get("particles", []):
            if not (row["active"] and row["emissionEnabled"] and row["rendererEnabled"]):
                continue
            transform, _ = make_transform(matrix(row["matrix"]))
            tags = ("Pereulki.ParticleAnchor", f"Pereulki.UnityParticles={row['id']}")
            if any(token in row["path"].casefold() for token in ("лист", "leaf", "leav")):
                tags = (*tags, "Pereulki.FallingLeaves")
            actor_class = unreal.TargetPoint
            self.spawn_actor(actor_class, transform, row["name"], "Эффекты Unity", tags)
            self.count["particle_anchor_actors"] += 1

    def import_weather(self):
        path = TRANSFER / "SourceEvidence" / "StreetWeather.json"
        if not path.is_file():
            self.issue("warning", "weather_source_missing", f"Missing supplemental source {path.name}")
            return
        weather = read_json(path)
        renderers = {row["id"]: row for row in self.source["instances"]}
        for group_index, group in enumerate(weather["leafGroups"]):
            if not group["enabled"]:
                continue
            for index, leaf in enumerate(group["paths"]):
                source_id = leaf["rendererId"]
                if not source_id:
                    continue
                try:
                    self.import_leaf(group, group_index, index, leaf, renderers[source_id])
                except Exception as exception:
                    self.issue("error", "weather_leaf", exception, sourceId=source_id)
        for district in weather["districts"]:
            for place in district["sites"]:
                for key, tag in (("crown", "Pereulki.BirdSite"), ("foliage", "Pereulki.RustleSite")):
                    position = value_vector(place[key], 100)
                    actor = self.actors.spawn_actor_from_class(unreal.TargetPoint, position, unreal.Rotator())
                    self.set_actor(actor, district["name"], "Эффекты Unity/Звуковые точки", (tag,))
                    self.count["weather_sound_sites"] += 1

    def import_leaf(self, group, group_index, index, leaf, renderer):
        transform, _ = make_transform(matrix(renderer["matrix"]))
        transform.translation = value_vector(leaf["from"], 100)
        start = vector_to_unreal(vec(leaf["from"]), 100)
        end = vector_to_unreal(vec(leaf["to"]), 100)
        params = (leaf["period"], leaf["phase"], leaf["flightTime"], leaf["scale"],
                  group["viewDistance"] * 100, group["maximumVisibleFallingLeaves"])
        tags = ["Pereulki.Leaf", f"Pereulki.LeafGroup={group_index}", f"Pereulki.LeafIndex={index}"]
        for kind, values in (("LeafFrom", start), ("LeafTo", end), ("LeafParams", params)):
            tags.append(f"Pereulki.{kind}=" + ",".join(f"{value:.8g}" for value in values))
        asset = self.get_mesh(renderer["mesh"], vegetation=True)
        actor = self.spawn_actor(unreal.StaticMeshActor, transform, renderer["name"],
                                 "Эффекты Unity/Летящие листья", tags)
        component = actor.get_editor_property("static_mesh_component")
        component.set_mobility(MOVABLE)
        component.set_static_mesh(asset)
        self.set_render_options(component, renderer["materials"], "Off")
        actor.set_actor_hidden_in_game(True)
        self.count["weather_leaf_actors"] += 1


if __name__ == "__main__":
    importer = StreetImport()
    try:
        importer.run()
    except Exception:
        importer.issue("error", "import_aborted", traceback.format_exc())
        importer.save_report("failed")
        raise


