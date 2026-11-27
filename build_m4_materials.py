import copy
import hashlib
import json
from pathlib import Path

import UnityPy
from PIL import Image

ROOT = Path(__file__).parent
GAME = Path("E:/SPT 4.1.6/EscapeFromTarkov_Data/StreamingAssets/Windows")
M4 = "assets/content/weapons/m4a1/client_assets.bundle"
MESHES = "hawks_beowulf_meshes.bundle"
MATERIALS = {"aa_50_beowulf_receiver", "aa_50_beowulf_furniture"}


def apply_m4_materials(source, target):
    m4 = UnityPy.load(str(GAME / M4))
    (donor,) = (
        o
        for o in m4.objects
        if o.type.name == "Material" and o.peek_name() == "weapon_colt_m4a1_556x45_LOD0"
    )
    native = donor.read_typetree()
    pack = UnityPy.load(str(source))
    (header,) = (o for o in pack.objects if o.type.name == "AssetBundle")
    header_data = header.read_typetree()
    serialized = header.assets_file
    external_indexes = {}
    for index in (1, 3):  # EFT shader and reflection cubemap.
        external = copy.copy(donor.assets_file.externals[index - 1])
        serialized.externals.append(external)
        external_indexes[index] = len(serialized.externals)
        header_data["m_Dependencies"].append(external.path.rsplit("/", 1)[-1].lower())

    preloads = {}
    for obj in list(pack.objects):
        if obj.type.name != "Material" or obj.peek_name() not in MATERIALS:
            continue
        material = obj.read_typetree()
        key = material["m_Name"]
        own = dict(material["m_SavedProperties"]["m_TexEnvs"])
        spec_source = serialized.objects[own["_MainTex"]["m_Texture"]["m_PathID"]]
        spec = copy.copy(spec_source)
        spec.path_id = int.from_bytes(
            hashlib.sha256(key.encode()).digest()[:8], "little", signed=True
        )
        assert spec.path_id not in serialized.objects
        texture = spec.read()
        texture.m_Name = key + "_SpecMap"
        texture.m_ColorSpace = 0
        with Image.open(
            ROOT / "Unity/Assets/Input" / (key + "_Roughness.png")
        ) as roughness:
            gray = roughness.convert("L").resize((1024, 1024), Image.Resampling.LANCZOS)
            gloss = gray.point(lambda value: round(190 - 75 * value / 255))
            texture.set_image(
                Image.merge(
                    "RGBA", (gloss, gloss, gloss, Image.new("L", gloss.size, 255))
                ),
                target_format=10,
                mipmap_count=9,
            )
        texture.save()
        serialized.objects[spec.path_id] = spec

        native_props = copy.deepcopy(native["m_SavedProperties"])
        texture_properties = dict(native_props["m_TexEnvs"])
        texture_properties["_MainTex"] = own["_MainTex"]
        texture_properties["_BumpMap"] = own["_BumpMap"]
        texture_properties["_SpecMap"]["m_Texture"] = {
            "m_FileID": 0,
            "m_PathID": spec.path_id,
        }
        texture_properties["_Cube"]["m_Texture"]["m_FileID"] = external_indexes[3]
        native_props["m_TexEnvs"] = list(texture_properties.items())
        material["m_SavedProperties"] = native_props
        material["m_Shader"] = {
            "m_FileID": external_indexes[1],
            "m_PathID": native["m_Shader"]["m_PathID"],
        }
        material["m_ValidKeywords"] = native["m_ValidKeywords"]
        material["m_InvalidKeywords"] = native["m_InvalidKeywords"]
        obj.save_typetree(material)
        preloads[obj.path_id] = [
            material["m_Shader"],
            texture_properties["_Cube"]["m_Texture"],
            texture_properties["_SpecMap"]["m_Texture"],
        ]

    assert len(preloads) == len(MATERIALS)
    old_table = header_data["m_PreloadTable"]
    new_table = []
    for _, entry in header_data["m_Container"]:
        start = entry["preloadIndex"]
        refs = old_table[start : start + entry["preloadSize"]]
        extras = [
            extra
            for ref in refs
            if ref["m_FileID"] == 0
            for extra in preloads.get(ref["m_PathID"], [])
        ]
        entry["preloadIndex"] = len(new_table)
        for extra in extras:
            if extra not in refs:
                refs.append(extra)
        entry["preloadSize"] = len(refs)
        new_table.extend(refs)
    header_data["m_PreloadTable"] = new_table
    header.save_typetree(header_data)
    target.write_bytes(next(iter(pack.files.values())).save(packer="lz4"))

    check = UnityPy.load(str(target))
    for obj in check.objects:
        if obj.type.name == "Material" and obj.peek_name() in MATERIALS:
            data = obj.read_typetree()
            refs = dict(data["m_SavedProperties"]["m_TexEnvs"])
            spec = obj.assets_file.objects[refs["_SpecMap"]["m_Texture"]["m_PathID"]]
            assert spec.read().image.size == (1024, 1024)
            assert data["m_Shader"]["m_PathID"] == native["m_Shader"]["m_PathID"]
            print(obj.peek_name(), "M4 shader, Beowulf albedo/normal/specular")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    apply_m4_materials(args.source, args.target)
