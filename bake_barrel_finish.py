"""Bake the receiver finish into the bare barrel and gas block, retaining their normal maps."""

import argparse
import copy
from pathlib import Path

import UnityPy

PAYLOAD = "hawks_beowulf_meshes_matte.bundle"
PARTS = {"barrel": 602340511000000014, "gas_block": 602340511000000015}
MAPS = {
    "_MainTex": ("BaseColor", 602340511000000012, bytes((35, 35, 35, 24))),
    "_SpecMap": ("SpecMap", 602340511000000013, bytes((26, 26, 26, 255))),
}


def save(env, path):
    path.write_bytes(next(iter(env.files.values())).save(packer="lz4"))


def bake(source, output):
    output.mkdir(parents=True, exist_ok=True)
    env = UnityPy.load(str(source / PAYLOAD))
    materials = {o.peek_name(): o for o in env.objects if o.type.name == "Material"}
    receiver = materials["aa_50_beowulf_receiver"].read_typetree()
    refs = dict(receiver["m_SavedProperties"]["m_TexEnvs"])
    cab = materials["aa_50_beowulf_receiver"].assets_file
    for key, (suffix, pid, pixel) in MAPS.items():
        assert pid not in cab.objects
        original = cab.objects[refs[key]["m_Texture"]["m_PathID"]]
        clone = copy.copy(original)
        clone.path_id = pid
        cab.objects[pid] = clone
        tex = clone.read()
        assert tex.m_TextureFormat == 4 and not tex.m_StreamData.size
        tex.m_Name = "beowulf_barrel_finish_" + suffix
        tex.image_data = pixel * (len(tex.get_image_data()) // 4)
        tex.save()

    for part, pid in PARTS.items():
        original = materials["aa_50_beowulf_" + part]
        assert pid not in cab.objects
        clone = copy.copy(original)
        clone.path_id = pid
        cab.objects[pid] = clone
        mat = original.read_typetree()
        mat["m_Name"] += "_neutral"
        for key, slot in mat["m_SavedProperties"]["m_TexEnvs"]:
            if key in MAPS:
                slot["m_Texture"] = {"m_FileID": 0, "m_PathID": MAPS[key][1]}
        clone.save_typetree(mat)
        filename = f"hawks_beowulf_{part}.bundle"
        prefab = UnityPy.load(str(source / filename))
        for obj in prefab.objects:
            if obj.type.name != "MeshRenderer":
                continue
            renderer = obj.read_typetree()
            for ref in renderer["m_Materials"]:
                assert ref["m_PathID"] == original.path_id and ref["m_FileID"] > 0
                ref["m_PathID"] = pid
            obj.save_typetree(renderer)
        (header,) = (o for o in prefab.objects if o.type.name == "AssetBundle")
        meta = header.read_typetree()
        table = meta["m_PreloadTable"]
        for _, entry in meta["m_Container"]:
            index, count = entry["preloadIndex"], entry["preloadSize"]
            preload = copy.deepcopy(table[index : index + count])
            files = {
                r["m_FileID"] for r in preload if r["m_PathID"] == original.path_id
            }
            (file_id,) = files
            for ref in preload:
                if ref["m_PathID"] == original.path_id and ref["m_FileID"] == file_id:
                    ref["m_PathID"] = pid
            preload.extend(
                {"m_FileID": file_id, "m_PathID": ident}
                for _, ident, _ in MAPS.values()
            )
            entry["preloadIndex"], entry["preloadSize"] = len(table), len(preload)
            table.extend(preload)
        header.save_typetree(meta)
        save(prefab, output / filename)
    save(env, output / PAYLOAD)

    # Check the final material on every LOD and compare every pre-existing payload object.
    baked = UnityPy.load(str(output / PAYLOAD))
    objects = {o.path_id: o for o in baked.objects}
    original_env = UnityPy.load(str(source / PAYLOAD))
    assert all(
        objects[o.path_id].get_raw_data() == o.get_raw_data()
        for o in original_env.objects
    )
    for key, (_, pid, pixel) in MAPS.items():
        tex = objects[pid].read()
        reference = objects[refs[key]["m_Texture"]["m_PathID"]].read()
        assert (tex.m_Width, tex.m_Height, tex.m_MipCount, tex.m_TextureFormat) == (
            reference.m_Width,
            reference.m_Height,
            reference.m_MipCount,
            4,
        )
        raw = tex.get_image_data()
        assert raw == pixel * (len(raw) // 4)
    for part, pid in PARTS.items():
        prefab = UnityPy.load(str(output / f"hawks_beowulf_{part}.bundle"))
        bindings = [
            r
            for o in prefab.objects
            if o.type.name == "MeshRenderer"
            for r in o.read_typetree()["m_Materials"]
        ]
        assert bindings and all(r["m_PathID"] == pid for r in bindings)
        texrefs = dict(objects[pid].read_typetree()["m_SavedProperties"]["m_TexEnvs"])
        for key, (_, ident, _) in MAPS.items():
            assert texrefs[key]["m_Texture"] == {"m_FileID": 0, "m_PathID": ident}
        old = materials["aa_50_beowulf_" + part].read_typetree()
        assert (
            texrefs["_BumpMap"]
            == dict(old["m_SavedProperties"]["m_TexEnvs"])["_BumpMap"]
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    bake(args.source, args.output)
