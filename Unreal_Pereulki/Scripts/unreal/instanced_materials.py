"""Persist static-mesh material permutations used by the imported level."""

import unreal


def ensure_instanced_material(material):
    return ensure_usage(material, unreal.MaterialUsage.MATUSAGE_INSTANCED_STATIC_MESHES)


def ensure_usage(material, usage):
    if not material or not material.get_path_name().startswith("/Game/Pereulki/"):
        return ()
    editor = unreal.MaterialEditingLibrary
    base = material
    while isinstance(base, unreal.MaterialInstanceConstant):
        base = base.get_editor_property("parent")
    if not isinstance(base, unreal.Material) or not base.get_path_name().startswith("/Game/Pereulki/"):
        raise RuntimeError(f"Cannot resolve native base material for {material.get_path_name()}")

    changed = []
    if not editor.has_material_usage(base, usage):
        editor.set_base_material_usage(base, usage, True)
        if not unreal.EditorAssetLibrary.save_loaded_asset(base, False):
            raise RuntimeError(f"Could not save {usage} flag for {base.get_path_name()}")
        changed.append(base.get_path_name())

    if isinstance(material, unreal.MaterialInstanceConstant) and editor.has_material_usage_override(material, usage):
        # Opening the level in the editor can set an unsaved override automatically.
        # Persist the parent flag and let this imported instance inherit it.
        editor.set_material_usage_override(material, usage, False)
        if not unreal.EditorAssetLibrary.save_loaded_asset(material, False):
            raise RuntimeError(f"Could not save {usage} inheritance for {material.get_path_name()}")
        changed.append(material.get_path_name())
    if not editor.has_material_usage(material, usage) and isinstance(material, unreal.MaterialInstanceConstant):
        editor.update_material_instance(material)
    if not editor.has_material_usage(material, usage):
        raise RuntimeError(f"Could not enable inherited {usage} for {material.get_path_name()}")
    return tuple(changed)
