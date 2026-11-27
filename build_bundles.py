import copy
import json
import uuid
from pathlib import Path

import UnityPy

from build_item_templates import SPT, templates

ROOT = Path(__file__).parent
ALIGNMENT = json.loads((ROOT / "assembly_alignment.json").read_text())
STAGE = ROOT / "Staging"
OUT = STAGE / "bundles"
BASE = SPT.parent / "EscapeFromTarkov_Data/StreamingAssets/Windows"
CATALOG = json.loads((BASE / "Windows.json").read_text(encoding="utf-8-sig"))
PAYLOAD = "hawks_beowulf_meshes.bundle"
payload = UnityPy.load(str(OUT / PAYLOAD))
PAYLOAD_CAB = next(
    k for k in next(iter(payload.files.values())).files if not k.endswith(".resS")
)
payload_meshes = {o.peek_name(): o for o in payload.objects if o.type.name == "Mesh"}
payload_materials = {
    o.peek_name(): o.path_id for o in payload.objects if o.type.name == "Material"
}
sources = {
    "lower": "5447a9cd4bdc2dbd208b4567",
    "upper": "55d355e64bdc2d962f8b4569",
    "barrel": "55d3632e4bdc2d972f8b4569",
    "gas_block": "56eabcd4d2720b66698b4574",
    "magazine": "5448c1d04bdc2dff2f8b4569",
}


def ptr(file_id, path_id):
    return {"m_FileID": file_id, "m_PathID": path_id}


def root_position(x, y, z):
    return {"x": x, "y": z, "z": -y}


def make_bundle(key, template_id):
    native = templates[template_id]["_props"]["Prefab"]["path"]
    destination = f"hawks_beowulf_{key}.bundle"
    env = UnityPy.load(str(BASE / native))
    bundle = next(iter(env.files.values()))
    cab = next(name for name in bundle.files if not name.endswith(".resS"))
    new_cab = "CAB-" + uuid.uuid5(uuid.NAMESPACE_URL, destination).hex
    serialized = bundle.files[cab]
    external = copy.copy(serialized.externals[0])
    external.path = f"archive:/{PAYLOAD_CAB}/{PAYLOAD_CAB}"
    external.guid = bytes(16)
    serialized.externals.append(external)
    file_id = len(serialized.externals)
    objects = list(env.objects)
    names = {o.path_id: o.peek_name() for o in objects if o.type.name == "GameObject"}
    mesh = payload_meshes[key]
    lower_parts = {
        "weapon_colt_m4a1_556x45": "lower",
        "weapon_colt_m4a1_556x45_bolt": "bolt",
        "trigger": "trigger",
        "selector": "selector",
        "release": "release",
        "bolt_catch": "bolt_catch",
    }
    bindings = {}

    def bind(part):
        if part not in bindings:
            mat_names = (
                (STAGE / f"{part}-materials.txt")
                .read_text(encoding="utf-8-sig")
                .splitlines()
            )
            bindings[part] = (
                ptr(file_id, payload_meshes[part].path_id),
                [ptr(file_id, payload_materials[name]) for name in mat_names],
            )
        return bindings[part]

    changed = {}
    for obj in objects:
        if obj.type.name != "MeshFilter":
            continue
        data = obj.read_typetree()
        go = data["m_GameObject"]["m_PathID"]
        part = key
        if key == "lower":
            part = lower_parts.get(names[go].split("_LOD")[0])
            if part is None:
                continue
        data["m_Mesh"], changed[go] = bind(part)
        obj.save_typetree(data)
    assert changed, key
    if key == "lower":
        assert set(bindings) == set(lower_parts.values()), sorted(bindings)
    preload = []
    for mesh_ptr, materials in bindings.values():
        for reference in (mesh_ptr, *materials):
            if reference not in preload:
                preload.append(reference)
    transforms = {}
    for obj in objects:
        kind = obj.type.name
        if kind == "MeshRenderer":
            data = obj.read_typetree()
            if data["m_GameObject"]["m_PathID"] in changed:
                data["m_Materials"] = changed[data["m_GameObject"]["m_PathID"]]
                obj.save_typetree(data)
        elif kind == "Transform":
            data = obj.read_typetree()
            name = names[data["m_GameObject"]["m_PathID"]]
            transforms[name] = (obj, data)
        elif kind == "AssetBundle":
            data = obj.read_typetree()
            data["m_Name"] = data["m_AssetBundleName"] = destination
            data["m_Dependencies"].append(PAYLOAD_CAB.lower())
            container = []
            for name, entry in data["m_Container"]:
                index = entry["preloadIndex"]
                count = entry["preloadSize"]
                table = data["m_PreloadTable"]
                additions = preload
                entry["preloadIndex"] = len(table)
                entry["preloadSize"] += len(additions)
                table.extend(table[index : index + count] + additions)
                container.append(
                    (name.replace(Path(native).stem, Path(destination).stem), entry)
                )
            data["m_Container"] = container
            obj.save_typetree(data)
        elif kind == "MonoBehaviour" and key != "lower":
            try:
                data = obj.read_typetree()
            except (ValueError, AttributeError):
                continue
            if "pivotPosition" in data and "Icon" in data:
                center = mesh.read_typetree()["m_LocalAABB"]["m_Center"]
                data["pivotPosition"] = root_position(
                    center["x"], center["y"], center["z"]
                )
                obj.save_typetree(data)
        elif kind in {"AudioClip", "Texture2D", "Mesh"}:
            data = obj.read_typetree()
            stream = data.get("m_StreamData", data.get("m_Resource", {}))
            field = "m_Source" if kind == "AudioClip" else "path"
            if cab in stream.get(field, ""):
                stream[field] = stream[field].replace(cab, new_cab)
                obj.save_typetree(data)

    def position(name, value):
        obj, data = transforms[name]
        data["m_LocalPosition"] = value
        obj.save_typetree(data)

    if key == "upper":
        for name in ("mod_barrel", "mod_scope", "shellport"):
            current = transforms[name][1]["m_LocalPosition"].copy()
            current["y"] -= ALIGNMENT["upperForward"]
            position(name, current)
    if key == "barrel":
        position("mod_gas_block", root_position(0, (-2.4 + 0.603333) * 0.12, 0))
        depth = mesh.read_typetree()["m_LocalAABB"]
        muzzle = -depth["m_Center"]["y"] + depth["m_Extent"]["y"]
        position("fireport", {"x": 0, "y": 0, "z": muzzle})
        position("muzzleflash_000", {"x": 0, "y": 0, "z": muzzle + 0.016})
    if key == "magazine":
        for index, (x, y, z) in enumerate(ALIGNMENT["magazineCartridgeBases"], 1):
            position(f"patron_{index:03d}", {"x": x, "y": y, "z": z})
        # The donor exposes three display transforms; keep only the two authored locations.
        third, third_data = transforms["patron_003"]
        parent_id = third_data["m_Father"]["m_PathID"]
        parent, parent_data = next(
            pair for pair in transforms.values() if pair[0].path_id == parent_id
        )
        parent_data["m_Children"] = [
            child
            for child in parent_data["m_Children"]
            if child["m_PathID"] != third.path_id
        ]
        parent.save_typetree(parent_data)
        third_data["m_Father"] = ptr(0, 0)
        third.save_typetree(third_data)
    bundle.files = {
        name.replace(cab, new_cab): value for name, value in bundle.files.items()
    }
    target = OUT / destination
    target.write_bytes(bundle.save(packer="lz4"))
    check = UnityPy.load(str(target))
    assert sum(
        o.read_typetree()["m_Mesh"]["m_FileID"] == file_id
        for o in check.objects
        if o.type.name == "MeshFilter"
    ) == len(changed)
    print(destination, len(changed), "mesh bindings")
    return {
        "key": destination,
        "dependencyKeys": [*CATALOG[native]["Dependencies"], PAYLOAD],
    }


if __name__ == "__main__":
    manifest = {
        "manifest": [{"key": PAYLOAD, "dependencyKeys": ["shaders", "cubemaps"]}]
    }
    manifest["manifest"].extend(make_bundle(key, tpl) for key, tpl in sources.items())
    (STAGE / "bundles.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
