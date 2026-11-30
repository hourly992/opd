"""Validate the saved maps' material graphs without rewriting Unreal assets."""

import json
import os
from pathlib import Path

import unreal


def inspect_material(data, compile_shaders):
    editor = unreal.MaterialEditingLibrary
    row = {"package": str(data.package_name), "errors": []}
    material = data.get_asset()
    if not isinstance(material, unreal.Material):
        row["errors"].append("Material could not be loaded")
        return row

    expressions = editor.get_material_expressions(material)
    row["expressions"] = len(expressions)
    expected_properties = (unreal.MaterialProperty.MP_BASE_COLOR, unreal.MaterialProperty.MP_EMISSIVE_COLOR)
    if not any(editor.get_material_property_input_node(material, prop) for prop in expected_properties):
        row["errors"].append("Missing Base Color or Emissive Color output")

    active_outputs = (
        "BASE_COLOR", "EMISSIVE_COLOR", "METALLIC", "SPECULAR", "ROUGHNESS",
        "OPACITY", "OPACITY_MASK", "NORMAL", "TANGENT", "WORLD_POSITION_OFFSET",
        "SUBSURFACE_COLOR", "AMBIENT_OCCLUSION", "REFRACTION",
    )
    pending = [
        editor.get_material_property_input_node(material, getattr(unreal.MaterialProperty, f"MP_{name}"))
        for name in active_outputs
    ]
    reachable = set()
    while pending:
        node = pending.pop()
        if not node or node in reachable:
            continue
        reachable.add(node)
        pending.extend(editor.get_inputs_for_material_expression(material, node))
    row["reachableExpressions"] = len(reachable)
    for node in reachable:
        if not isinstance(node, unreal.MaterialExpressionCustom):
            continue
        expected = editor.get_material_expression_input_names(node)
        connected = editor.get_inputs_for_material_expression(material, node)
        missing = [name for index, name in enumerate(expected) if index >= len(connected) or not connected[index]]
        if missing:
            row["errors"].append(f"{node.get_editor_property('description')}: disconnected Custom inputs {', '.join(missing)}")

    if compile_shaders and not row["errors"]:
        unreal.log(f"PEREULKI_VERIFY_MATERIAL_BEGIN {row['package']}")
        statistics = editor.get_statistics(material)
        row["pixelShaderInstructions"] = statistics.get_editor_property("num_pixel_shader_instructions")
        row["vertexShaderInstructions"] = statistics.get_editor_property("num_vertex_shader_instructions")
        row["pixelTextureSamples"] = statistics.get_editor_property("num_pixel_texture_samples")
        row["samplers"] = statistics.get_editor_property("num_samplers")
        unreal.log(f"PEREULKI_VERIFY_MATERIAL_END {row['package']}")
        if not row["pixelShaderInstructions"]:
            row["errors"].append("Unreal reported no pixel shader instructions. Check the active rendering device and shader log.")
    return row


def verify():
    compile_shaders = os.environ.get("PEREULKI_COMPILE_MATERIALS") == "1"
    project = Path(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir()))
    path = project / "Reports" / "UE5-Materials-Verification.json"
    registry = unreal.AssetRegistryHelpers.get_asset_registry()
    registry.scan_paths_synchronous(["/Game/Pereulki"], True)
    assets = registry.get_assets_by_path("/Game/Pereulki", recursive=True)
    rows = []
    for data in sorted(assets, key=lambda item: str(item.package_name)):
        if str(data.asset_class_path.asset_name) != "Material":
            continue
        try:
            rows.append(inspect_material(data, compile_shaders))
        except Exception as error:
            rows.append({"package": str(data.package_name), "errors": [str(error)]})

    failures = sum(bool(row["errors"]) for row in rows)
    result = {"mode": "graph-and-shader" if compile_shaders else "saved-graph", "tested": len(rows),
              "failed": failures, "passed": bool(rows) and not failures, "materials": rows}
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_suffix(".tmp")
    pending.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    pending.replace(path)
    unreal.log(f"PEREULKI_VERIFY_MATERIALS {result['mode']} tested={len(rows)} failed={failures} report={path}")
    if not result["passed"]:
        raise RuntimeError("Saved material verification failed")


if __name__ == "__main__":
    verify()
