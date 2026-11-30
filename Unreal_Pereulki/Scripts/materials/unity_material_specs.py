"""Normalize Unity material records and identify the source shader conventions."""

from pathlib import Path
import re


GUID = re.compile(r"\bguid:\s*([0-9a-f]{32})\b", re.I)
NUMBER = re.compile(r"(?<![\w.])[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[-+]?\d+)?", re.I)
SOURCE_IMAGES = {".bmp", ".dds", ".exr", ".hdr", ".jpeg", ".jpg", ".png", ".psd", ".tga", ".tif", ".tiff"}


def keyed(values):
    if isinstance(values, dict):
        return values
    return {item["key"]: item.get("value", item) for item in values or []}


def components(value, default):
    if isinstance(value, (tuple, list)):
        return (*value, *default[len(value):])[:len(default)]
    if isinstance(value, dict):
        names = "rgba" if "r" in value else "xyzw"
        return tuple(value.get(name, fallback) for name, fallback in zip(names, default))
    return default


def slug(value):
    return re.sub(r"[^A-Za-z0-9_]+", "_", value or "").strip("_")[:48] or "UnityAsset"


def reference_id(reference):
    if isinstance(reference, str):
        return reference.replace(":", "_", 1)
    if reference.get("id"):
        return reference["id"]
    guid = reference.get("guid", "")
    local_id = reference.get("file_id", reference.get("fileID", 2100000))
    return f"{guid}_{local_id}" if guid else reference.get("path", "")


def material_kind(record):
    shader = record.get("shader_name", "").lower()
    name = record.get("name", "").lower()
    if shader == "street/glass":
        return "window"
    if shader == "street/foliage":
        return "foliage"
    if shader == "street/fallenleaves":
        return "fallen_leaves"
    if "decal" in shader or "pilot blend" in name:
        return "decal"
    if "warmledlens" in name.replace(" ", "") or "lamp lens" in name:
        return "lamp"
    if shader in {"street/texturedsurface", "street/asphalt020s", "street/woodlandground", "street/playgroundsoil"}:
        return "street_surface"
    if shader == "street/paintedbackdropcontact":
        return "backdrop_contact"
    if shader == "street/paintedbackdrop":
        return "backdrop"
    if shader in {"hidden/street/occlusion", "street/sunlitdust"}:
        return "overlay"
    if "unlit" in shader:
        return "unlit"
    return "lit"


def valid_texture(textures, *names):
    for name in names:
        ref = textures.get(name)
        if isinstance(ref, str):
            return {"path": ref, "key": name}
        if ref and (ref.get("path") or ref.get("staged_path") or ref.get("guid")):
            return {**ref, "key": name}
    return None


def texture_roles(record):
    textures = keyed(record.get("textures"))
    kind = material_kind(record)
    if kind == "window":
        return {
            "Base": valid_texture(textures, "_MainTex", "_BaseColorMap"),
            "Dirt": valid_texture(textures, "_DirtTex"),
        }
    if kind == "fallen_leaves":
        return {"Base": valid_texture(textures, "_LeafAtlas", "_MainTex", "_BaseColorMap")}
    if kind in {"street_surface", "foliage"}:
        return {
            "Base": valid_texture(textures, "_MainTex", "_BaseColorMap"),
            "Normal": valid_texture(textures, "_BumpMap", "_NormalMap"),
            "Mask": valid_texture(textures, "_MaskMap"),
            "Ground": valid_texture(textures, "_DryGroundTex", "_GrassTex"),
            "Partition": valid_texture(textures, "_CourtTurfPartition"),
        }
    if kind == "decal":
        return {
            "Base": valid_texture(textures, "_AsphaltColorMap", "_BaseColorMap", "_BaseMap", "_MainTex"),
            "Normal": valid_texture(textures, "_NormalMap", "_BumpMap"),
            "Mask": valid_texture(textures, "_AsphaltAORoughnessMap", "_MaskMap"),
        }
    return {
        "Base": valid_texture(textures, "_BaseColorMap", "_BaseMap", "_MainTex"),
        "Normal": valid_texture(textures, "_NormalMap", "_BumpMap"),
        "Mask": valid_texture(textures, "_MaskMap", "_MetallicGlossMap", "_SpecGlossMap"),
        "AO": valid_texture(textures, "_OcclusionMap"),
        "Emissive": valid_texture(textures, "_EmissiveColorMap", "_EmissionMap"),
    }


class UnityAssetIndex:
    def __init__(self, project):
        self.project = Path(project) if project else None
        self.guids = None

    def lookup(self, guid):
        if not self.project:
            return None
        if self.guids is None:
            self.guids = {}
            for meta in (self.project / "Assets").rglob("*.meta"):
                try:
                    with meta.open(encoding="utf-8-sig", errors="replace") as stream:
                        match = GUID.search(stream.read(512))
                except OSError:
                    continue
                if match:
                    self.guids[match[1]] = meta.with_suffix("")
        return self.guids.get(guid)

    def record(self, reference):
        reference = {"id": reference_id(reference)} if isinstance(reference, str) else reference
        asset_id = reference_id(reference)
        guid = reference.get("guid", asset_id.split("_", 1)[0])
        path = reference.get("path") or (asset_id if "/" in asset_id else "")
        path = self.project / path if path and self.project else self.lookup(guid)
        if not path or path.suffix.lower() != ".mat" or not path.is_file():
            return None
        raw = path.read_text(encoding="utf-8-sig", errors="replace").split("\n--- !u!114", 1)[0]
        name = re.search(r"^  m_Name:\s*(.*?)\s*$", raw, re.M)
        shader = re.search(r"^  m_Shader:\s*([^\n]*)", raw, re.M)
        shader_guid = GUID.search(shader[1]) if shader else None
        shader_path = self.lookup(shader_guid[1]) if shader_guid else None
        shader_name = "HDRP/Lit"
        if shader_path and shader_path.suffix == ".shader":
            definition = re.search(r'^\s*Shader\s+"([^"]+)"', shader_path.read_text(encoding="utf-8-sig", errors="replace"), re.M)
            if definition:
                shader_name = definition[1]
        if shader_path and shader_path.suffix == ".shadergraph":
            shader_name = f"Shader Graphs/{shader_path.stem}"
        texture_block = raw.split("    m_TexEnvs:", 1)[-1].split("    m_Ints:", 1)[0].split("    m_Floats:", 1)[0]
        textures = {}
        for match in re.finditer(r"^    - (\w+):\s*\n(.*?)(?=^    - |\Z)", texture_block, re.M | re.S):
            key = match[1]
            data = match[2]
            tex_guid = GUID.search(data)
            if not tex_guid:
                continue
            scale = re.search(r"m_Scale: ([^\n]+)", data)
            offset = re.search(r"m_Offset: ([^\n]+)", data)
            tex_path = self.lookup(tex_guid[1])
            textures[key] = {"id": tex_guid[1], "guid": tex_guid[1],
                             "path": tex_path.relative_to(self.project).as_posix() if tex_path else "",
                             "scale": [float(x) for x in NUMBER.findall(scale[1])] if scale else (1, 1),
                             "offset": [float(x) for x in NUMBER.findall(offset[1])] if offset else (0, 0)}

        floats = raw.split("    m_Floats:", 1)[-1].split("    m_Colors:", 1)[0]
        colors = raw.split("    m_Colors:", 1)[-1].split("  m_BuildTextureStacks:", 1)[0]
        return {"id": asset_id, "path": path.relative_to(self.project).as_posix(),
                "name": name[1].strip('"\'') if name else path.stem,
                "shader_name": shader_name, "textures": textures,
                "floats": {m[1]: float(m[2]) for m in re.finditer(r"^    - (\w+):\s*([-+\d.eE]+)\s*$", floats, re.M)},
                "colors": {m[1]: [float(x) for x in NUMBER.findall(m[2])] for m in re.finditer(r"^    - (\w+):\s*\{([^{}]+)\}\s*$", colors, re.M)}}
