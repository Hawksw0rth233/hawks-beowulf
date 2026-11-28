"""Give the barrel and gas block separately editable EFT materials."""

import argparse
import copy
from pathlib import Path

import UnityPy

FURNITURE = "aa_50_beowulf_furniture"
PARTS = {"barrel": 602340511000000001, "gas_block": 602340511000000002}
PAYLOAD = "hawks_beowulf_meshes_matte.bundle"


def write_bundle(env, destination):
    destination.write_bytes(next(iter(env.files.values())).save(packer="lz4"))


def split_materials(source, output):
    output.mkdir(parents=True, exist_ok=True)
    payload = UnityPy.load(str(source / PAYLOAD))
    (material,) = (
        obj
        for obj in payload.objects
        if obj.type.name == "Material" and obj.peek_name() == FURNITURE
    )

    for part, path_id in PARTS.items():
        assert path_id not in material.assets_file.objects
        clone = copy.copy(material)
        clone.path_id = path_id
        data = material.read_typetree()
        data["m_Name"] = f"aa_50_beowulf_{part}"
        clone.save_typetree(data)
        material.assets_file.objects[path_id] = clone

        filename = f"hawks_beowulf_{part}.bundle"
        env = UnityPy.load(str(source / filename))
        references = set()
        for obj in env.objects:
            if obj.type.name == "MeshRenderer":
                renderer = obj.read_typetree()
                for pointer in renderer["m_Materials"]:
                    if (
                        pointer["m_PathID"] == material.path_id
                        and pointer["m_FileID"] > 0
                    ):
                        references.add(pointer["m_FileID"])
                        pointer["m_PathID"] = path_id
                obj.save_typetree(renderer)
        assert len(references) == 1, part
        (header,) = (obj for obj in env.objects if obj.type.name == "AssetBundle")
        manifest = header.read_typetree()
        for pointer in manifest["m_PreloadTable"]:
            if (
                pointer["m_PathID"] == material.path_id
                and pointer["m_FileID"] in references
            ):
                pointer["m_PathID"] = path_id
        header.save_typetree(manifest)
        write_bundle(env, output / filename)
    write_bundle(payload, output / PAYLOAD)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    options = parser.parse_args()
    split_materials(options.source, options.output)
