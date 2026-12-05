"""Import source textures and editable Unreal PBR materials for the Pereulki map."""

from hashlib import sha1
import json
from pathlib import Path

import unreal

from unity_material_specs import SOURCE_IMAGES, UnityAssetIndex, components, keyed, material_kind, reference_id, slug, texture_roles


EDITOR = unreal.MaterialEditingLibrary
ASSETS = unreal.EditorAssetLibrary
FACTORY = unreal.AssetToolsHelpers.get_asset_tools()


class Graph:
    def __init__(self, asset, *, defer_outputs=False):
        self.asset = asset
        self.count = 0
        self.pending_outputs = [] if defer_outputs else None

    def node(self, name, **properties):
        self.count += 1
        expression_type = getattr(unreal, "MaterialExpression" + name)
        expression = EDITOR.create_material_expression(self.asset, expression_type, -1450 + (self.count % 5) * 240,
                                                       (self.count // 5) * 230)
        if not expression:
            raise RuntimeError(f"Unable to create material expression {name}")
        for key, value in properties.items():
            expression.set_editor_property(key, value)
        return expression

    @staticmethod
    def link(source, target, input_name):
        source, output_name = source if isinstance(source, tuple) else (source, "")
        if not EDITOR.connect_material_expressions(source, output_name, target, input_name):
            raise RuntimeError(f"Could not connect {source.get_name()}.{output_name} to {target.get_name()}.{input_name}")

    def output(self, source, property_name):
        if self.pending_outputs is not None:
            self.pending_outputs.append((source, property_name))
            return
        self._connect_output(source, property_name)

    @staticmethod
    def _connect_output(source, property_name):
        source, output_name = source if isinstance(source, tuple) else (source, "")
        if not EDITOR.connect_material_property(source, output_name, getattr(unreal.MaterialProperty, "MP_" + property_name)):
            raise RuntimeError(f"Unable to connect material output {property_name}")

    def connect_outputs(self):
        # Connecting nodes can request a preview compile. Expose the material outputs only
        # after all Custom nodes and their inputs have been built.
        for source, property_name in self.pending_outputs:
            self._connect_output(source, property_name)
        self.pending_outputs = None

    def scalar(self, name, value):
        return self.node("ScalarParameter", parameter_name=name, default_value=value)

    def vector(self, name, value):
        return self.node("VectorParameter", parameter_name=name, default_value=unreal.LinearColor(*value)), "RGBA"

    def binary(self, operation, left, right):
        node = self.node(operation)
        self.link(left, node, "A")
        self.link(right, node, "B")
        return node

    def custom(self, title, dimensions, source, **inputs):
        declarations = []
        for name in inputs:
            declaration = unreal.CustomInput()
            declaration.set_editor_property("input_name", name)
            declarations.append(declaration)
        result = self.node("Custom", description=title, code=source, inputs=declarations,
                           output_type=getattr(unreal.CustomMaterialOutputType, f"CMOT_FLOAT{dimensions}"))
        for name, expression in inputs.items():
            self.link(expression, result, name)
        return result

    def tex(self, role, texture, coordinates, sampler):
        result = self.node("TextureSampleParameter2D", parameter_name=role, texture=texture, sampler_type=sampler)
        for input_name in ("UVs", "Coordinates", ""):
            if EDITOR.connect_material_expressions(coordinates, "", result, input_name):
                break
        else:
            raise RuntimeError(f"Could not connect coordinates for {role}")
        return result

    def transform(self, node, source, destination):
        result = self.node("Transform",
                           transform_source_type=getattr(unreal.MaterialVectorCoordTransformSource, "TRANSFORMSOURCE_" + source),
                           transform_type=getattr(unreal.MaterialVectorCoordTransform, "TRANSFORM_" + destination))
        self.link(node, result, "")
        return result


class MaterialImporter:
    def __init__(self, unity_project_root=None, diagnostics=None, destination="/Game/Pereulki", *, transfer_root=None):
        self.source = UnityAssetIndex(unity_project_root)
        self.transfer = Path(transfer_root) if transfer_root else None
        self.report = diagnostics or (lambda level, code, message, **ctx: unreal.log_warning(f"{code}: {message} {ctx}"))
        self.destination = destination.rstrip("/")
        self.records = {}
        self.standalone = {}
        self.instances = {}
        self.textures = {}
        self.masters = {}
        self.failures = set()
        if self.transfer:
            path = self.transfer / "Data" / "materials.json"
            if path.is_file():
                manifest = json.loads(path.read_text(encoding="utf-8-sig"))
                self.records = {item["id"]: item for item in manifest.get("materials", [])}
                self.standalone = {item["id"]: item for item in manifest.get("standalone", [])}
            else:
                self.report("warning", "materials_manifest_missing", "Unity material manifest could not be found", path=str(path))

    def record(self, reference):
        if not reference:
            return None
        if isinstance(reference, dict) and ("shader_name" in reference or "textures" in reference):
            return reference
        asset_id = reference_id(reference)
        if asset_id not in self.records:
            result = self.source.record(reference)
            if result:
                self.records[asset_id] = result
        return self.records.get(asset_id)

    def is_window(self, reference):
        return material_kind(self.record(reference) or {}) == "window"

    def is_lamp(self, reference):
        return material_kind(self.record(reference) or {}) == "lamp"

    def is_decal(self, reference):
        return material_kind(self.record(reference) or {}) == "decal"

    def uses_animated_vertices(self, reference):
        return material_kind(self.record(reference) or {}) == "foliage"

    def import_standalone(self):
        return {asset_id: self.resolve_texture(record, "HDR" if asset_id.startswith("night_") else "Base", asset_id)
                for asset_id, record in self.standalone.items()}

    def _texture_path(self, record):
        if self.transfer and record.get("staged_path"):
            path = self.transfer / record["staged_path"]
            if path.is_file():
                return path
        if self.source.project and record.get("path"):
            path = self.source.project / record["path"]
            if path.is_file() and path.suffix.lower() in SOURCE_IMAGES:
                return path
        if record.get("guid"):
            path = self.source.lookup(record["guid"])
            if path and path.is_file() and path.suffix.lower() in SOURCE_IMAGES:
                return path
        return None

    def resolve_texture(self, reference, role="Base", standalone_name=None):
        if not reference:
            return None
        record = {"path": reference} if isinstance(reference, str) else reference
        key = (record.get("id") or record.get("path") or record.get("guid") or "", role)
        if key in self.textures:
            return self.textures[key]
        path = self._texture_path(record)
        if not path:
            if key not in self.failures:
                self.failures.add(key)
                self.report("warning", "texture_source_unavailable", record.get("error") or "No compatible original image found",
                            texture=key[0], source=record.get("path", ""), role=role)
            self.textures[key] = None
            return None
        folder = self.destination + "/Textures"
        digest = sha1(f"{key[0]}:{role}".encode("utf-8")).hexdigest()[:10]
        stem = Path(record.get("path") or path).stem
        asset_name = "T_" + (standalone_name or f"{slug(stem)}_{role}_{digest}")
        package = f"{folder}/{asset_name}"
        texture = ASSETS.load_asset(package) if ASSETS.does_asset_exist(package) else None
        if texture is None:
            task = unreal.AssetImportTask()
            task.set_editor_property("filename", str(path))
            task.set_editor_property("destination_path", folder)
            task.set_editor_property("destination_name", asset_name)
            task.set_editor_property("factory", unreal.TextureFactory())
            task.set_editor_property("automated", True)
            task.set_editor_property("replace_existing", False)
            task.set_editor_property("save", False)
            FACTORY.import_asset_tasks([task])
            texture = next((item for item in task.get_objects() if isinstance(item, unreal.Texture2D)), None)
            if texture is None:
                self.report("error", "texture_import_failed", "Unreal did not create a Texture2D", path=str(path), role=role)
                self.textures[key] = None
                return None
        srgb = role in {"Base", "Ground", "Emissive"} and record.get("srgb", True)
        if role == "Normal":
            compression = unreal.TextureCompressionSettings.TC_NORMALMAP
            texture.set_editor_property("flip_green_channel", not bool(record.get("flip_green", False)))
        elif role == "HDR":
            compression = unreal.TextureCompressionSettings.TC_HDR_COMPRESSED
        elif srgb:
            compression = unreal.TextureCompressionSettings.TC_DEFAULT
        else:
            compression = unreal.TextureCompressionSettings.TC_MASKS
        texture.set_editor_property("compression_settings", compression)
        texture.set_editor_property("srgb", srgb)
        for axis, unreal_axis in (("u", "x"), ("v", "y")):
            address = {"clamp": "TA_CLAMP", "mirror": "TA_MIRROR", "mirroronce": "TA_MIRROR"}.get(
                (record.get(f"wrap_{axis}") or "repeat").lower(), "TA_WRAP")
            texture.set_editor_property(f"address_{unreal_axis}", getattr(unreal.TextureAddress, address))
        ASSETS.save_loaded_asset(texture, False)
        self.textures[key] = texture
        return texture

    def resolve(self, reference):
        if not reference:
            return None
        asset_id = reference_id(reference)
        if asset_id in self.instances:
            return self.instances[asset_id]
        record = self.record(reference)
        if record is None:
            self.report("warning", "material_source_unavailable", "Source material is absent from the transfer manifest and Unity assets",
                        material=asset_id)
            self.instances[asset_id] = None
            return None
        try:
            result = self._resolve(record, asset_id)
        except Exception as error:
            self.report("error", "material_graph_failed", str(error), material=asset_id, name=record.get("name"),
                        shader=record.get("shader_name"))
            result = None
        self.instances[asset_id] = result
        return result

    def _resolve(self, record, asset_id):
        kind = material_kind(record)
        render_queue = record.get("render_queue", 0)
        shader_name = record.get("shader_name", "").lower()
        floats = keyed(record.get("floats"))
        colors = keyed(record.get("colors"))
        keywords = set(record.get("shader_keywords") or [])
        texture_refs = texture_roles(record)
        textures = {role: texture for role, ref in texture_refs.items() if (texture := self.resolve_texture(ref, role))}
        world_uv = kind == "street_surface" and (shader_name in {"street/asphalt020s", "street/woodlandground"}
                     or (shader_name == "street/texturedsurface" and floats.get("_UseUV", 0) <= .5))
        if kind == "decal" and "_AsphaltColorMap" == (texture_refs.get("Base") or {}).get("key"):
            world_uv = True
        masked = kind == "fallen_leaves" or "_ALPHATEST_ON" in keywords or floats.get("_AlphaCutoffEnable", 0) > .5 or floats.get("_AlphaClip", 0) > .5
        translucent = (kind in {"overlay", "backdrop_contact"} or floats.get("_SurfaceType", 0) > .5 or
                       floats.get("_Surface", 0) > .5 or render_queue >= 3000)
        translucent = translucent and kind not in {"foliage", "fallen_leaves", "window", "decal"}
        two_sided = bool(record.get("double_sided")) or floats.get("_DoubleSidedEnable", 0) > .5 or kind in {"foliage", "fallen_leaves", "overlay", "backdrop_contact"}
        mask_kind = "street" if kind == "street_surface" or (texture_refs.get("Mask") or {}).get("key") == "_AsphaltAORoughnessMap" else "hdrp"
        if (texture_refs.get("Mask") or {}).get("key") in {"_MetallicGlossMap", "_SpecGlossMap"}:
            mask_kind = "standard"
        sampler_signature = tuple(sorted((role, bool(texture.get_editor_property("srgb"))) for role, texture in textures.items()))
        signature = (kind, world_uv, masked, translucent, two_sided, mask_kind, sampler_signature)
        master = self._master(signature, textures)
        name = f"MI_{slug(record.get('name'))}_{sha1(asset_id.encode('utf-8')).hexdigest()[:12]}"
        folder = self.destination + "/Materials/Unity"
        path = f"{folder}/{name}"
        instance = ASSETS.load_asset(path) if ASSETS.does_asset_exist(path) else FACTORY.create_asset(
            name, folder, unreal.MaterialInstanceConstant, unreal.MaterialInstanceConstantFactoryNew())
        if not instance:
            raise RuntimeError("Unable to create MaterialInstanceConstant")
        EDITOR.set_material_instance_parent(instance, master)
        for role, texture in textures.items():
            EDITOR.set_material_instance_texture_parameter_value(instance, role, texture)
            ref = texture_refs[role]
            scale = components(ref.get("scale"), (1.0, 1.0))
            offset = components(ref.get("offset"), (0.0, 0.0))
            self._vector(instance, role + "UV", (scale[0], scale[1], offset[0], 1.0 - scale[1] - offset[1]))

        tint_keys = ("_Color", "_BaseColor") if shader_name.startswith("street/") else ("_BaseColor", "_Color")
        tint = next((components(colors[key], (1, 1, 1, 1)) for key in tint_keys if key in colors), (1, 1, 1, 1))
        if kind == "decal":
            tint = components(colors.get("_AsphaltToneGain", colors.get("_BaseColor")), tint)
        elif shader_name == "street/asphalt020s":
            gain = components(colors.get("_ToneGain"), (1, 1, 1, 1))
            tint = tuple(a * b for a, b in zip(tint, gain))
        if kind in {"window", "fallen_leaves"}:
            tint = (1.0, 1.0, 1.0, 1.0)
        self._vector(instance, "Tint", tint)
        self._vector(instance, "PBR", (self._roughness(kind, floats), floats.get("_Metallic", 0), tint[3],
                                       floats.get("_AlphaCutoff", floats.get("_Cutoff", .45))))
        normal_scale = floats.get("_BumpStrength", floats.get("_NormalScale", floats.get("_BumpScale", 1)))
        self._vector(instance, "NormalAndRoughness", (normal_scale, floats.get("_RoughnessScale", 1),
                                                       floats.get("_RoughnessBias", 0), floats.get("_OcclusionStrength", 1)))
        self._vector(instance, "RoughnessAORemap", (floats.get("_SmoothnessRemapMin", 0), floats.get("_SmoothnessRemapMax", 1),
                                                    floats.get("_AORemapMin", 0), floats.get("_AORemapMax", 1)))
        self._vector(instance, "MetallicRemap", (floats.get("_MetallicRemapMin", 0), floats.get("_MetallicRemapMax", 1),
                                                 floats.get("_GlossMapScale", 1), 0))
        tile = components(colors.get("_AsphaltTileMeters", colors.get("_TileMeters")), (2.7, 2.7, 0, 0))
        self._vector(instance, "WorldTiling", (max(.05, tile[0]), max(.05, tile[1]), floats.get("_UVRotation", 0), 0))
        self._vector(instance, "CourtTurfBounds", components(colors.get("_CourtTurfBounds"), (0, 0, 1, 1)))
        self._vector(instance, "PilotAxis", components(colors.get("_PilotAxis"), (0, 0, 0, 1)))
        self._vector(instance, "PilotDimensions", components(colors.get("_PilotDimensions"), (1, 1, .25, .12)))
        EDITOR.set_material_instance_scalar_parameter_value(instance, "TurfVariation", floats.get("_CourtTurfVariation", 0))
        EDITOR.set_material_instance_scalar_parameter_value(instance, "OpacityStrength", floats.get("_DecalBlend", floats.get("_FinishStrength", 1)))
        self._vector(instance, "AlbedoMean", components(colors.get("_AlbedoMean"), (.5, .5, .5, 1)))
        self._vector(instance, "SurfaceFinish", (floats.get("_AlbedoContrast", 1), floats.get("_Saturation", 1),
                                                  floats.get("_Weathering", 0), floats.get("_Colorize", 0)))
        self._vector(instance, "Foliage", (floats.get("_Grass", 0), floats.get("_AutumnAmount", 0),
                                            floats.get("_AutumnCrownVariation", 0), floats.get("_MeadowKeep", 1)))
        self._vector(instance, "AutumnGold", components(colors.get("_AutumnGold"), (.8, .53, .08, 1)))
        self._vector(instance, "AutumnCopper", components(colors.get("_AutumnCopper"), (.68, .23, .06, 1)))
        self._vector(instance, "Wind", (floats.get("_WindStrength", .065) * 100, floats.get("_WindStemHeight", 1.5),
                                         floats.get("_WindHeightScale", .23), floats.get("_Grass", 0)))
        self._vector(instance, "Window", (floats.get("_Interior", .65), floats.get("_InteriorDetail", .2),
                                           floats.get("_Variant", 0), floats.get("_ReflectionStrength", 1)))
        emission = components(colors.get("_EmissiveColor", colors.get("_EmissionColor")), (0, 0, 0, 1))
        if kind == "lamp" and max(emission[:3]) <= .0001:
            emission = (10.0, 4.5, 1.6, 1)
        self._vector(instance, "EmissiveColor", tuple(min(60.0, component) for component in emission))
        EDITOR.update_material_instance(instance)
        ASSETS.save_loaded_asset(instance, False)
        return instance

    @staticmethod
    def _roughness(kind, floats):
        if kind in {"foliage", "fallen_leaves"}:
            return .87
        if kind == "window":
            return .14
        if kind == "backdrop":
            return .92
        return max(.04, min(1.0, 1.0 - floats.get("_Smoothness", floats.get("_Glossiness", .4))))

    @staticmethod
    def _vector(instance, name, value):
        EDITOR.set_material_instance_vector_parameter_value(instance, name, unreal.LinearColor(*value))

    def _master(self, signature, textures):
        if signature in self.masters:
            return self.masters[signature]
        kind, world_uv, masked, translucent, two_sided, mask_kind, samplers = signature
        digest = sha1(str(signature).encode("utf-8")).hexdigest()[:10]
        name = f"M_Unity_{kind}_{digest}"
        folder = self.destination + "/Materials/Masters"
        path = f"{folder}/{name}"
        asset = ASSETS.load_asset(path) if ASSETS.does_asset_exist(path) else None
        if asset is None:
            asset = FACTORY.create_asset(name, folder, unreal.Material, unreal.MaterialFactoryNew())
        if not asset:
            raise RuntimeError("Unable to create material master")
        # Rebuild so reruns can repair a graph interrupted by its previous import.
        EDITOR.delete_all_material_expressions(asset)
        blend = "BLEND_OPAQUE"
        if kind == "decal" or translucent:
            blend = "BLEND_TRANSLUCENT"
        elif masked:
            blend = "BLEND_MASKED"
        asset.set_editor_property("blend_mode", getattr(unreal.BlendMode, blend))
        asset.set_editor_property("two_sided", two_sided)
        if kind == "decal":
            asset.set_editor_property("material_domain", unreal.MaterialDomain.MD_DEFERRED_DECAL)
        if kind in {"unlit", "overlay", "backdrop_contact"}:
            asset.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
        if kind == "foliage":
            asset.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_TWO_SIDED_FOLIAGE)
        if translucent and kind in {"lit", "lamp"}:
            asset.set_editor_property("translucency_lighting_mode", unreal.TranslucencyLightingMode.TLM_SURFACE)
        graph = Graph(asset, defer_outputs=True)
        self._build_graph(graph, textures, signature)
        graph.connect_outputs()
        EDITOR.recompile_material(asset)
        ASSETS.save_loaded_asset(asset, False)
        self.masters[signature] = asset
        return asset

    @staticmethod
    def _build_graph(graph, textures, signature):
        kind, world_uv, masked, translucent, two_sided, mask_kind, sampler_types = signature
        sampler_types = dict(sampler_types)
        parameters = unreal.MaterialSamplerType
        tex_coord = graph.node("TextureCoordinate")
        world = graph.node("WorldPosition", world_position_shader_offset=unreal.WorldPositionIncludedOffsets.WPT_EXCLUDE_ALL_SHADER_OFFSETS)
        tint = graph.vector("Tint", (1, 1, 1, 1))
        pbr = graph.vector("PBR", (.62, 0, 1, .45))
        normal_roughness = graph.vector("NormalAndRoughness", (1, 1, 0, 1))
        white = graph.node("Constant4Vector", constant=unreal.LinearColor(1, 1, 1, 1))
        position = graph.custom("Unity world position in metres", 3, "return Pos.yzx * .01;", Pos=world)
        flat = graph.node("Constant3Vector", constant=unreal.LinearColor(0, 0, 1, 1))
        tile = graph.vector("WorldTiling", (2.7, 2.7, 0, 0))
        projected_normal = None
        if world_uv and kind == "decal":
            coordinates = graph.custom("Original asphalt pilot world tile", 2, "return float2(P.x/Tile.x, 1+P.z/Tile.y);",
                                       P=position, Tile=tile)
        elif world_uv:
            projected_normal = graph.transform(flat, "TANGENT", "WORLD")
            coordinates = graph.custom("Continuous original world projection", 2, """
                float3 n = normalize(N.yzx);
                float3 t = abs(n.y) > .95 ? float3(1,0,0) : normalize(cross(float3(0,1,0), n));
                float3 b = normalize(cross(n,t));
                float2 raw = float2(dot(P,t), dot(P,b)) / max(Tile.xy, .05);
                if (Tile.z > .5) raw = float2(raw.y, -raw.x);
                return float2(raw.x, 1-raw.y);
            """, P=position, N=projected_normal, Tile=tile)
        else:
            coordinates = tex_coord

        def sample(role, supplied_uv=None):
            if role not in textures:
                return None
            if supplied_uv is None and not world_uv:
                supplied_uv = graph.custom("Imported UV scale and offset", 2, "return UV * Mapping.xy + Mapping.zw;",
                                           UV=coordinates, Mapping=graph.vector(role + "UV", (1, 1, 0, 0)))
            sampler = (parameters.SAMPLERTYPE_NORMAL if role == "Normal" else
                       parameters.SAMPLERTYPE_COLOR if sampler_types[role] else parameters.SAMPLERTYPE_MASKS)
            return graph.tex(role, textures[role], supplied_uv or coordinates, sampler)

        if kind == "window":
            MaterialImporter._build_window(graph, tex_coord, position, sample, textures)
            return

        base = sample("Base")
        rgba = (base, "RGBA") if base is not None else white
        mask = sample("Mask")
        if kind in {"backdrop", "backdrop_contact"}:
            vertices = graph.node("VertexColor")
            surface_color = vertices
            if kind == "backdrop_contact":
                rgba = graph.custom("Original contact vertex opacity", 4, "return float4(Color.rgb, Alpha);",
                                    Color=vertices, Alpha=(vertices, "A"))
        elif kind in {"foliage", "fallen_leaves"}:
            vertices = graph.node("VertexColor")
            if kind == "foliage":
                foliage = graph.vector("Foliage", (0, 0, 0, 1))
                surface_color = graph.custom("Source autumn palette and crown variation", 3, """
                    float2 p = P.xz * .052;
                    float v = sin(p.x * 2.1 + sin(p.y * 2.8)) * .19 + sin(p.y * 2.9 + p.x * 1.4) * .14 + .5;
                    float3 crown = P * float3(.18, .097, .18);
                    float cluster = sin(crown.x * 4.7 + crown.y * 2.9 + sin(crown.z * 3.1)) * .25 + .5;
                    v = lerp(v, cluster, Foliage.z);
                    float3 palette = lerp(Gold.rgb, Copper.rgb, smoothstep(.32, .76, v));
                    float3 autumn = palette * lerp(.62, 1.18, saturate(dot(Image.rgb, float3(.2126,.7152,.0722))*2.2));
                    float3 color = lerp(Image.rgb * Tint.rgb * Vertex.rgb, autumn * lerp(1, Vertex.rgb, .26), Foliage.y);
                    if (Foliage.x > .5) color *= lerp(float3(.74,.81,.59), float3(1.11,1.12,1.01), saturate(1-UV.y));
                    return color;
                """, Image=rgba, Vertex=vertices, Tint=tint, P=position, Foliage=foliage,
                    Gold=graph.vector("AutumnGold", (.8, .53, .08, 1)), Copper=graph.vector("AutumnCopper", (.68, .23, .06, 1)),
                    UV=tex_coord)
            else:
                surface_color = graph.custom("Source atlas foliage veins", 3, """
                    float x = abs(frac(UV.x * 3) - .5);
                    float stem = 1 - smoothstep(.008, .025, x);
                    float phase = ((1-UV.y)-.5-x*.73)*5;
                    float branches = (1-smoothstep(.035,.075,abs(frac(phase+.5)-.5))) * (1-smoothstep(.21,.46,x));
                    return Vertex.rgb * (.90 - .21 * stem - .12 * branches);
                """, Vertex=vertices, UV=tex_coord)
        elif kind == "street_surface":
            ground = sample("Ground", graph.custom("Ground mottling scale", 2, "return float2(P.x, -P.z)*.91;", P=position)) if "Ground" in textures else None
            surface_color = graph.custom("Source surface color and weathered variation", 3, """
                float3 base = max(0, lerp(Mean.rgb, Image.rgb, Finish.x));
                float gray = dot(base, float3(.2126,.7152,.0722));
                base = lerp(gray.xxx, base, Finish.y) * Tint.rgb;
                base = lerp(base, Tint.rgb*lerp(.74,1.16,saturate(gray*3)), Finish.w);
                float patch = sin(P.x*.827 + sin(P.z*1.239)*2.144)*.14 + sin(P.z*.617+P.x*.231)*.1;
                float weather = saturate((1-Data.r)*.24 + (.27 + patch) * lerp(.65,1.0,dot(Ground.rgb,float3(.21,.72,.07))));
                return base * (1-Finish.z*weather);
            """, Image=rgba, Mean=graph.vector("AlbedoMean", (.5, .5, .5, 1)), Tint=tint, P=position,
                Finish=graph.vector("SurfaceFinish", (1, 1, 0, 0)),
                Data=(mask, "RGBA") if mask is not None else white,
                Ground=(ground, "RGB") if ground is not None else white)
            if "Partition" in textures:
                yard_uv = graph.custom("Source turf mask bounds", 2, "float2 uv=(P.xz-Bounds.xy)*Bounds.zw; return float2(uv.x,1-uv.y);",
                                       P=position, Bounds=graph.vector("CourtTurfBounds", (0, 0, 1, 1)))
                growth = sample("Partition", yard_uv)
                surface_color = graph.custom("Original turf wear, growth and exposed soil", 3, """
                    float3 verdant=lerp(float3(.53,.69,.52),float3(1.20,1.29,1.00),Growth.r);
                    float3 mown=lerp(Base*verdant,Base*float3(1.48,1,.58),Growth.b*.62);
                    float3 soil=lerp(float3(.086,.063,.043),float3(.21,.16,.104),saturate(dot(Ground.rgb,float3(.2126,.7152,.0722))*1.6));
                    return lerp(Base,lerp(mown,soil,Growth.g*.84),Strength);
                """, Base=surface_color, Growth=(growth, "RGB"), Ground=(ground, "RGB") if ground is not None else white,
                    Strength=graph.scalar("TurfVariation", 0))
        else:
            surface_color = graph.custom("Textured source color", 3, "return Image.rgb * Tint.rgb;", Image=rgba, Tint=tint)

        if kind in {"unlit", "overlay", "backdrop_contact"}:
            graph.output(surface_color, "EMISSIVE_COLOR")
        else:
            graph.output(surface_color, "BASE_COLOR")

        if masked:
            if kind == "foliage":
                alpha = graph.custom("Source foliage and procedural grass silhouettes", 1, """
                    float coverage=1;
                    if (Foliage.x>.5 && Foliage.x<1.5) {
                        float2 uv=float2(UV.x,1-UV.y);
                        float edge=.003;
                        #if PIXELSHADER
                        edge=max(.001,fwidth(uv.x));
                        #endif
                        coverage=0;
                        [unroll] for (int blade=0; blade<6; blade++) {
                            float seed=frac(sin(blade*17.13+4.1)*43758.5453);
                            float t=uv.y/(.62+seed*.38);
                            float root=(blade+.5)/6;
                            float curve=(seed-.5)*t*t*.22;
                            float width=.018*(1-saturate(t));
                            coverage=max(coverage,saturate((width-abs(uv.x-root-curve))/edge+.5)*step(t,1));
                        }
                    }
                    return Image.a*PBR.z*coverage-PBR.w+.3333;
                """, Image=rgba, PBR=pbr, UV=tex_coord, Foliage=foliage)
            else:
                alpha = graph.custom("Unity cutoff with retained source alpha", 1, "return (Image.a * PBR.z) - PBR.w + 0.3333;",
                                     Image=rgba, PBR=pbr)
            graph.output(alpha, "OPACITY_MASK")
        if translucent or kind == "decal":
            strength = graph.scalar("OpacityStrength", 1)
            if kind == "decal" and world_uv:
                alpha = graph.custom("Original road pilot boundaries and paint exclusion", 1, """
                    float2 p=P.xz-Axis.xy;
                    float station=dot(p,Axis.zw);
                    float offset=dot(p,float2(Axis.w,-Axis.z));
                    float ends=smoothstep(0,Dimensions.z,min(station,Dimensions.x-station));
                    float sides=smoothstep(.015,Dimensions.w,.5*Dimensions.y-abs(offset));
                    return ends*sides*smoothstep(.15,.38,abs(offset))*saturate(Strength);
                """, P=position, Strength=strength, Axis=graph.vector("PilotAxis", (0, 0, 0, 1)),
                    Dimensions=graph.vector("PilotDimensions", (1, 1, .25, .12)))
            else:
                alpha = graph.custom("Source translucent opacity", 1, "return saturate(Image.a * PBR.z * Strength);",
                                     Image=rgba, PBR=pbr, Strength=strength)
            graph.output(alpha, "OPACITY")

        if kind not in {"unlit", "overlay", "backdrop_contact"}:
            if mask is None:
                if kind != "decal":
                    graph.output((pbr[0], "R"), "ROUGHNESS")
                if kind not in {"foliage", "fallen_leaves", "decal"}:
                    graph.output((pbr[0], "G"), "METALLIC")
            else:
                rgba_mask = (mask, "RGBA")
                remap = graph.vector("RoughnessAORemap", (0, 1, 0, 1))
                metal_remap = graph.vector("MetallicRemap", (0, 1, 1, 0))
                pbr_code = {
                    "street": "return float3(clamp(Mask.g * Settings.y + Settings.z,.08,.98), lerp(1,Mask.r,Settings.w), 0);",
                    "standard": "return float3(1-saturate(Mask.a*Metal.z), 1, saturate(Mask.r));",
                    "hdrp": "return float3(1-saturate(lerp(Remap.x, Remap.y, Mask.a)), saturate(lerp(Remap.z, Remap.w, Mask.g)), saturate(lerp(Metal.x, Metal.y, Mask.r)));"
                }[mask_kind]
                unpack = graph.custom("Packed Unity material channels", 3, pbr_code, Mask=rgba_mask,
                                      Settings=normal_roughness, Remap=remap, Metal=metal_remap)
                for name, channel in [("ROUGHNESS", "x"), ("AMBIENT_OCCLUSION", "y"), ("METALLIC", "z")]:
                    if name != "ROUGHNESS" and kind == "decal":
                        continue
                    single = graph.custom(name.title().replace("_", " "), 1, f"return Packed.{channel};", Packed=unpack)
                    graph.output(single, name)
            normal = sample("Normal")
            if normal is not None:
                if world_uv and kind != "decal":
                    normal_map = graph.custom("Project source tangent normal to world", 3, """
                        float3 n = normalize(N.yzx);
                        float3 t = abs(n.y) > .95 ? float3(1,0,0) : normalize(cross(float3(0,1,0),n));
                        float3 b = normalize(cross(n,t));
                        float2 xy = Sample.xy * float2(1,-1) * Settings.x;
                        if (Tile.z > .5) xy = float2(-xy.y, xy.x);
                        return normalize(t*xy.x + b*xy.y + n*Sample.z).zxy;
                    """, N=projected_normal, Sample=normal, Settings=normal_roughness, Tile=tile)
                    normal_map = graph.transform(normal_map, "WORLD", "TANGENT")
                else:
                    normal_map = graph.custom("Source normal strength", 3, "return normalize(lerp(float3(0,0,1), Sample, Settings.x));",
                                              Sample=normal, Settings=normal_roughness)
                graph.output(normal_map, "NORMAL")
            ao = sample("AO")
            if ao is not None and mask is None:
                graph.output((ao, "G"), "AMBIENT_OCCLUSION")

        emissive = sample("Emissive")
        if kind in {"lit", "lamp"}:
            light_tint = graph.vector("EmissiveColor", (0, 0, 0, 1))
            night = graph.scalar("NightBlend", 0) if kind == "lamp" else graph.node("Constant", r=1)
            emission = graph.custom("Source emissive with dusk fade", 3, "return Color.rgb * Image.rgb * Fade;",
                                    Color=light_tint, Image=emissive if emissive is not None else white, Fade=night)
            graph.output(emission, "EMISSIVE_COLOR")

        if kind == "foliage":
            graph.output(graph.binary("Multiply", surface_color, graph.node("Constant", r=.43)), "SUBSURFACE_COLOR")
            wind = graph.custom("Rooted district breeze", 3, """
                float tip = saturate(1-UV.y);
                float weight = Wind.w > .5 ? pow(tip,1.7) : saturate((Local.z*.01-Wind.y)*Wind.z);
                float wave = sin(Time*1.8 + dot(P.xz,float2(.311,.225))) * .64 + sin(Time*3.04 + dot(P.xz,float2(.733,-.541))) * .29;
                float offset = wave * Wind.x * weight * .82;
                return float3(.57,.82,0) * offset + float3(0,0,Wind.w>=1.5 ? 4.5*tip*tip : 0);
            """, P=position, UV=tex_coord, Local=graph.node("PreSkinnedPosition"), Time=graph.node("Time"),
                Wind=graph.vector("Wind", (6.5, 1.5, .23, 0)))
            graph.output(wind, "WORLD_POSITION_OFFSET")

    @staticmethod
    def _build_window(graph, tex_coord, position, sample, textures):
        settings = graph.vector("Window", (.65, .2, 0, 1))
        seed_hint = graph.node("TextureCoordinate", coordinate_index=7)
        seed = graph.custom("Stable authored pane occupancy", 1, """
            if (Hint.y > .5 && abs(Hint.x) > .000001) return floor(frac(Hint.x)*65536+.5)/65536;
            float2 uv=float2(UV.x,1-UV.y);
            float3 origin=P;
            #if PIXELSHADER
            float2 dx=ddx(uv),dy=ddy(uv);
            float3 dpdx=ddx(P),dpdy=ddy(P);
            float det=dx.x*dy.y-dx.y*dy.x;
            if(abs(det)>.00000001) origin=P-(dpdx*dy.y-dpdy*dx.y)*(uv.x/det)-(dpdy*dx.x-dpdx*dy.x)*(uv.y/det);
            #endif
            return dot(floor(origin*4+.13),float3(.173,.317,.427));
        """, P=position, UV=tex_coord, Hint=seed_hint)
        atlas_uv = graph.custom("Original room atlas and pane parallax", 2, """
            float seed=frac(floor(frac(PaneSeed+Settings.z*.173)*256+.37)/256);
            float variant=floor(seed*15.99);
            float2 roomUV=clamp(float2(UV.x,1-UV.y)-.055*View.xy/max(.50,abs(View.z)),.035,.965);
            float curtains=frac(sin((seed*31+2)*127.13+7.17)*43758.5453);
            roomUV.x=lerp(lerp(.30,.70,roomUV.x),roomUV.x,step(.8,curtains));
            float2 atlas=(float2(fmod(variant,4),floor(variant/4))+roomUV)/4;
            return float2(atlas.x,1-atlas.y);
        """, UV=tex_coord, PaneSeed=seed, Settings=settings,
            View=graph.transform(graph.node("CameraVectorWS"), "WORLD", "TANGENT"))
        room = sample("Base", atlas_uv)
        room = (room, "RGB") if room is not None else graph.node("Constant3Vector", constant=unreal.LinearColor(.22, .23, .24, 1))
        base = graph.custom("Subdued original window interiors", 3, """
            float recess=lerp(.69,1,smoothstep(.04,.32,1-UV.y));
            float3 room=lerp(float3(.22,.23,.24), Room, lerp(.35,.70,saturate(Settings.y)))*recess;
            return lerp(float3(.055,.073,.085),room*.62,saturate(Settings.x*1.55));
        """, UV=tex_coord, Room=room, Settings=settings)
        graph.output(base, "BASE_COLOR")
        glass = graph.scalar("GlassRoughness", .14)
        if "Dirt" in textures:
            dirt_uv = graph.custom("World-scale glass dirt", 2, "return P.xy*.73;", P=position)
            dirt = sample("Dirt", dirt_uv)
            glass = graph.custom("Weathered glass roughness", 1, "return Roughness+Dirt*.08;", Roughness=glass, Dirt=(dirt, "R"))
        graph.output(glass, "ROUGHNESS")
        glow = graph.custom("Warm occupied windows after dusk", 3, """
            float seed=frac(floor(frac(PaneSeed+Settings.z*.173)*256+.37)/256);
            float selected=step(.75,frac(sin((PaneSeed*53+11)*127.13+7.17)*43758.5453));
            float warmth=frac(sin((seed*29+17)*127.13+7.17)*43758.5453);
            float power=lerp(2.3,11.5,frac(sin((seed*41+23)*127.13+7.17)*43758.5453));
            float edge=min(min(UV.x,1-UV.x),min(UV.y,1-UV.y));
            float curtain=lerp(.60,1.15,saturate(dot(Room,float3(.2126,.7152,.0722))*2.5));
            return lerp(float3(1,.46,.20),float3(1,.80,.56),warmth)*power*curtain*smoothstep(0,.024,edge)*selected*saturate(Fade);
        """, UV=tex_coord, PaneSeed=seed, Settings=settings, Room=room, Fade=graph.scalar("NightBlend", 0))
        graph.output(glow, "EMISSIVE_COLOR")

    def create_star_material(self):
        source = self.standalone.get("night_milky_way") or self.standalone.get("night_stars")
        texture = self.resolve_texture(source, "HDR", source.get("id")) if source else None
        if texture is None:
            return None
        folder = self.destination + "/Materials"
        name = "M_SourceNightSky"
        path = f"{folder}/{name}"
        asset = ASSETS.load_asset(path) if ASSETS.does_asset_exist(path) else FACTORY.create_asset(
            name, folder, unreal.Material, unreal.MaterialFactoryNew())
        if asset is None:
            return None
        EDITOR.delete_all_material_expressions(asset)
        asset.set_editor_property("blend_mode", unreal.BlendMode.BLEND_ADDITIVE)
        asset.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
        asset.set_editor_property("two_sided", True)
        asset.set_editor_property("disable_depth_test", False)
        asset.set_editor_property("use_translucency_vertex_fog", False)
        graph = Graph(asset, defer_outputs=True)
        direction = graph.node("CameraVectorWS")
        coordinates = graph.custom("Source panorama longitude and latitude", 2, """
            float3 d = normalize(-View.yzx);
            return float2(atan2(d.z,d.x)*.159154943+.5, .5-asin(clamp(d.y,-1,1))*.318309886);
        """, View=direction)
        sky = graph.tex("SourceNightSky", texture, coordinates, unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR)
        light = graph.custom("Starfield and subtle night sky tint", 3, """
            float horizon=smoothstep(.015,.19,normalize(-View).z);
            float3 sky=max(0,Color-float3(.061,.135,.34));
            return sky * pow(saturate(Fade),2) * horizon * Gain;
        """, Color=(sky, "RGB"), View=direction, Fade=graph.scalar("NightBlend", 0), Gain=graph.scalar("NightSkyGain", .45))
        graph.output(light, "EMISSIVE_COLOR")
        graph.output(graph.node("Constant", r=1.0), "OPACITY")
        graph.connect_outputs()
        EDITOR.recompile_material(asset)
        ASSETS.save_loaded_asset(asset, False)
        return asset
