"""Install the photographed winter backdrop and reusable glass for the native menu."""

import json
import os
from pathlib import Path
import shutil
import sys

import unreal

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "materials"))
from import_materials import Graph


ASSETS = unreal.EditorAssetLibrary
FACTORY = unreal.AssetToolsHelpers.get_asset_tools()
EDITOR = unreal.MaterialEditingLibrary
FOLDER = "/Game/Pereulki/Gameplay"
PHOTO_NAME = "T_WinterMenu"
GLASS_NAME = "M_WinterMenuGlass"


def import_photo(path):
    task = unreal.AssetImportTask()
    task.set_editor_property("filename", str(path))
    task.set_editor_property("destination_path", FOLDER)
    task.set_editor_property("destination_name", PHOTO_NAME)
    for flag in ("automated", "replace_existing", "save"):
        task.set_editor_property(flag, True)
    FACTORY.import_asset_tasks([task])
    photo = ASSETS.load_asset(f"{FOLDER}/{PHOTO_NAME}")
    if not isinstance(photo, unreal.Texture2D) or photo.blueprint_get_size_x() < 1920:
        raise RuntimeError("Winter menu requires a full-resolution widescreen Street render")
    width, height = photo.blueprint_get_size_x(), photo.blueprint_get_size_y()
    if abs(width / height - 16 / 9) > 0.01:
        raise ValueError(f"Expected a 16:9 photo, found {width}x{height}")
    photo.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_EDITOR_ICON)
    photo.set_editor_property("lod_group", unreal.TextureGroup.TEXTUREGROUP_UI)
    photo.set_editor_property("mip_gen_settings", unreal.TextureMipGenSettings.TMGS_NO_MIPMAPS)
    photo.set_editor_property("never_stream", True)
    photo.set_editor_property("srgb", True)
    if not ASSETS.save_loaded_asset(photo, only_if_is_dirty=False):
        raise RuntimeError("Could not save the winter photo")
    return photo, (width, height)


def make_glass(photo):
    asset = ASSETS.load_asset(f"{FOLDER}/{GLASS_NAME}") if ASSETS.does_asset_exist(f"{FOLDER}/{GLASS_NAME}") else (
        FACTORY.create_asset(GLASS_NAME, FOLDER, unreal.Material, unreal.MaterialFactoryNew())
    )
    if not asset:
        raise RuntimeError("Could not create the winter menu material")
    EDITOR.delete_all_material_expressions(asset)
    asset.set_editor_property("material_domain", unreal.MaterialDomain.MD_UI)
    asset.set_editor_property("blend_mode", unreal.BlendMode.BLEND_TRANSLUCENT)
    graph = Graph(asset, defer_outputs=True)
    backdrop = graph.node("TextureObjectParameter", parameter_name="Backdrop", texture=photo,
                          sampler_type=unreal.MaterialSamplerType.SAMPLERTYPE_COLOR)
    pixel = graph.custom("Photograph, frosted glass and rounded edge", 4, """
        float2 View = max(Viewport.xy, 1.0);
        float aspect = (View.x / View.y) * (9.0 / 16.0);
        float2 Crop = min(float2(aspect, 1.0 / aspect), 1.0);
        float2 full = PhotoMode > 0.5 ? UV :
            Panel.xy + UV * (Panel.zw + 26.0 / View) - 13.0 / View;

        float2 photoUV = (saturate(full) - 0.5) * Crop + 0.5;
        float3 photo = Texture2DSample(Backdrop, BackdropSampler, photoUV).rgb;
        float side = pow(saturate(1.0 - full.x / 0.69), 1.55);
        float vignette = smoothstep(0.28, 0.76, length((full - 0.49) * float2(0.94, 1.1)));
        float veil = 0.025 + 0.14 * side + 0.08 * vignette;
        if (PhotoMode > 0.5)
        {
            return float4(photo * (1.0 - veil), 1.0);
        }

        float2 size = max(Panel.zw * View, 1.0);
        float2 center = (full - Panel.xy) * View - size * 0.5;
        float radius = min(Surface.x, min(size.x, size.y) * 0.5);
        float2 edge = abs(center) - size * 0.5 + radius;
        float distance = length(max(edge, 0.0)) + min(max(edge.x, edge.y), 0.0) - radius;
        float aa = max(0.62, fwidth(distance) * 0.55);
        float inside = 1.0 - smoothstep(-aa, aa, distance);
        float2 shadowEdge = abs(center - float2(0.0, 5.0)) - size * 0.5 + radius;
        float shadowDistance = length(max(shadowEdge, 0.0)) +
            min(max(shadowEdge.x, shadowEdge.y), 0.0) - radius;
        float shadow = 0.20 * exp(-max(shadowDistance, 0.0) * 0.28);
        float2 local = saturate(center / size + 0.5);
        float depth = max(-distance, 0.0);
        float2 refract = (local - 0.5) * (2.7 * exp(-depth * 0.18)) / View * Crop;
        float2 uv = photoUV + refract;
        float2 feather = clamp(radius * 0.30, 2.05, 7.5) / View * Crop;

        float3 blurred = 0.17 * Texture2DSample(Backdrop, BackdropSampler, uv).rgb;
        blurred += 0.098 * (
            Texture2DSample(Backdrop, BackdropSampler, uv + feather * float2(1, 0)).rgb +
            Texture2DSample(Backdrop, BackdropSampler, uv - feather * float2(1, 0)).rgb +
            Texture2DSample(Backdrop, BackdropSampler, uv + feather * float2(0, 1)).rgb +
            Texture2DSample(Backdrop, BackdropSampler, uv - feather * float2(0, 1)).rgb);
        blurred += 0.075 * (
            Texture2DSample(Backdrop, BackdropSampler, uv + feather * float2(1.65, 1.65)).rgb +
            Texture2DSample(Backdrop, BackdropSampler, uv + feather * float2(-1.65, -1.65)).rgb +
            Texture2DSample(Backdrop, BackdropSampler, uv + feather * float2(1.65, -1.65)).rgb +
            Texture2DSample(Backdrop, BackdropSampler, uv + feather * float2(-1.65, 1.65)).rgb);
        blurred += 0.0345 * (
            Texture2DSample(Backdrop, BackdropSampler, uv + feather * float2(3, 0)).rgb +
            Texture2DSample(Backdrop, BackdropSampler, uv - feather * float2(3, 0)).rgb +
            Texture2DSample(Backdrop, BackdropSampler, uv + feather * float2(0, 3)).rgb +
            Texture2DSample(Backdrop, BackdropSampler, uv - feather * float2(0, 3)).rgb);

        float clear = lerp(0.49, 1.0, Surface.y) * exp(-depth * 0.24);
        float3 throughGlass = lerp(blurred, photo, clear) * (1.0 - veil);
        float3 tint = Tint.rgb * lerp(1.025 - 0.20 * local.y, 1.0, Surface.y);
        float3 surface = lerp(throughGlass, tint, Tint.a);
        float luma = dot(surface, float3(0.2126, 0.7152, 0.0722));
        float reflection = saturate((0.225 - luma) / 0.37) *
            (1.0 - smoothstep(0.34, 0.76, local.x)) * Surface.z * Surface.y;
        surface = lerp(surface, float3(0.49, 0.47, 0.43), reflection);
        float top = (1.0 - local.y) * (0.78 + 0.22 * (1.0 - local.x));
        float rim = exp(-abs(distance + 0.65) * 0.83);
        float gleam = pow(1.0 - local.y, 13.0) * smoothstep(0.03, 0.65, 1.0 - local.x);
        float3 warm = float3(1.0, 0.79, 0.57);
        surface = lerp(surface, warm, rim * (0.17 + 0.37 * top + 0.15 * Surface.w));
        surface += warm * (0.021 * gleam + 0.035 * Surface.w);
        // Preserve the original button treatment when Slate writes to an sRGB target.
        float3 ui = saturate(surface);
        float3 linearSurface = lerp(ui / 12.92, pow((ui + 0.055) / 1.055, 2.4), step(0.04045, ui));
        surface = lerp(surface, linearSurface, Surface.y);
        float alpha = inside + shadow * (1.0 - inside);
        float3 colour = lerp(float3(0.010, 0.006, 0.003), surface, inside / max(0.001, alpha));
        return float4(colour, alpha * lerp(1.0, 0.83, Surface.y));
    """, UV=graph.node("TextureCoordinate"), Backdrop=backdrop,
        Viewport=graph.vector("Viewport", (2560, 1440, 0, 1)),
        Panel=graph.vector("Panel", (.079, .365, .217, .054)),
        Surface=graph.vector("Surface", (25.44, 1, 0, 0)),
        Tint=graph.vector("Tint", (.033, .10, .022, .44)),
        PhotoMode=graph.scalar("PhotoMode", 0))
    alpha = graph.node("ComponentMask", r=False, g=False, b=False, a=True)
    graph.link(pixel, alpha, "")
    vertex_alpha = (graph.node("VertexColor"), "A")
    graph.output(pixel, "EMISSIVE_COLOR")
    graph.output(graph.binary("Multiply", alpha, vertex_alpha), "OPACITY")
    graph.connect_outputs()
    EDITOR.recompile_material(asset)
    if not ASSETS.save_loaded_asset(asset, only_if_is_dirty=False):
        raise RuntimeError("Could not save the winter menu glass material")
    return asset


def main():
    source_fonts = Path(os.environ["PEREULKI_ROOT"]) / "Art/MenuFonts"
    photo_path = Path(os.environ["PEREULKI_MENU_PHOTO"])
    report = Path(os.environ["PEREULKI_MENU_REPORT"])
    fonts = [source_fonts / name for name in ("Caveat-Bold.ttf", "Caveat-OFL.txt", "PTSans.ttf", "PTSans-OFL.txt")]
    for path in (photo_path, *fonts):
        if not path.is_file():
            raise FileNotFoundError(path)
    destination = Path(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_content_dir())) / "Pereulki/Data/Menu"
    destination.mkdir(parents=True, exist_ok=True)
    for source in fonts:
        shutil.copyfile(source, destination / source.name)
    photo, resolution = import_photo(photo_path)
    glass = make_glass(photo)
    report.write_text(json.dumps({
        "status": "imported",
        "counts": {"fonts": 2, "material": 1, "photo": 1},
        "resolution": resolution,
        "photo": photo.get_path_name(),
        "glass": glass.get_path_name(),
    }, indent=2) + "\n", encoding="utf-8")
    unreal.log(f"PEREULKI_MENU imported winter photograph {resolution[0]}x{resolution[1]} and original fonts")


if __name__ == "__main__":
    main()
