"""Bake the vanilla M4 receiver's sampled finish onto the Beowulf receiver atlas."""

from pathlib import Path
import copy

import numpy as np
from PIL import Image, ImageDraw
import UnityPy
from UnityPy.helpers.MeshHelper import MeshHandler
from finish_controls import masks
from restore_receiver_markings import MARKS, restore

ROOT = Path(__file__).parent
NATIVE = Path(
    "E:/SPT 4.1.6/EscapeFromTarkov_Data/StreamingAssets/Windows/assets/content/weapons/m4a1"
)
ATLAS = "aa_50_beowulf_receiver"


def frequency(values):
    colors, counts = np.unique(values, axis=0, return_counts=True)
    peak = counts.argmax()
    return colors[peak], counts[peak]


def main():
    native = UnityPy.load(str(NATIVE / "client_assets.bundle"))
    textures = {
        o.path_id: o
        for o in UnityPy.load(str(NATIVE / "textures/client_assets.bundle")).objects
    }
    donor = next(
        o
        for o in native.objects
        if o.type.name == "Material" and o.peek_name() == "weapon_colt_m4a1_556x45_LOD0"
    )
    material = donor.read_typetree()
    refs = dict(material["m_SavedProperties"]["m_TexEnvs"])
    meshes = [
        o
        for o in native.objects
        if o.type.name == "Mesh" and o.peek_name() == donor.peek_name()
    ]
    modes = {}
    for key in ("_MainTex", "_SpecMap"):
        image = (
            textures[refs[key]["m_Texture"]["m_PathID"]].read().image.convert("RGBA")
        )
        mask = Image.new("1", image.size)
        draw = ImageDraw.Draw(mask)
        for obj in meshes:
            mesh = MeshHandler(obj.read())
            mesh.process()
            uv = np.array(mesh.m_UV0) * [image.width, -image.height] + [0, image.height]
            for submesh in mesh.get_triangles():
                for triangle in submesh:
                    draw.polygon([tuple(uv[i]) for i in triangle], fill=1)
        values = np.asarray(image)[np.asarray(mask)]
        rgb, count = frequency(values[:, :3])
        alpha, _ = frequency(values[(values[:, :3] == rgb).all(axis=1), 3:4])
        modes[key] = tuple(map(int, [*rgb, *alpha]))
        print(key, modes[key], int(count), "/", len(values))

    bundle = ROOT / "Staging/bundles/hawks_beowulf_meshes_matte.bundle"
    env = UnityPy.load(bundle.read_bytes())
    obj = next(
        o for o in env.objects if o.type.name == "Material" and o.peek_name() == ATLAS
    )
    dst = obj.read_typetree()
    own = dict(dst["m_SavedProperties"]["m_TexEnvs"])

    def remap(pointer):
        ext = donor.assets_file.externals[pointer["m_FileID"] - 1].path.lower()
        idx = next(
            i
            for i, e in enumerate(obj.assets_file.externals, 1)
            if e.path.lower() == ext
        )
        return dict(m_FileID=idx, m_PathID=pointer["m_PathID"])

    dst = copy.deepcopy(material)
    dst["m_Name"] = ATLAS
    dst["m_Shader"] = remap(material["m_Shader"])
    for k, slot in dst["m_SavedProperties"]["m_TexEnvs"]:
        if k in ("_MainTex", "_SpecMap", "_BumpMap"):
            slot["m_Texture"] = own[k]["m_Texture"]
        elif slot["m_Texture"]["m_FileID"]:
            slot["m_Texture"] = remap(slot["m_Texture"])
    obj.save_typetree(dst)
    # Include the vanilla reflection cube wherever the receiver material is preloaded.
    header = next(o for o in env.objects if o.type.name == "AssetBundle")
    tree = header.read_typetree()
    table = tree["m_PreloadTable"]
    rebuilt = []
    cube = remap(refs["_Cube"]["m_Texture"])
    for _, entry in tree["m_Container"]:
        start = entry["preloadIndex"]
        group = table[start : start + entry["preloadSize"]]
        if (
            any(p["m_FileID"] == 0 and p["m_PathID"] == obj.path_id for p in group)
            and cube not in group
        ):
            group.append(cube)
        entry.update(preloadIndex=len(rebuilt), preloadSize=len(group))
        rebuilt.extend(group)
    tree["m_PreloadTable"] = rebuilt
    header.save_typetree(tree)
    expected = {}
    for key in modes:
        texobj = obj.assets_file.objects[own[key]["m_Texture"]["m_PathID"]]
        tex = texobj.read()
        old = tex.image.convert("RGBA")
        out = Image.new("RGBA", old.size, modes[key])
        if key == "_MainTex":
            source = ROOT / "Assets/materials" / ATLAS / (ATLAS + "_BaseColor.png")
            strokes = (
                np.asarray(
                    restore(
                        Image.open(source), Image.new("RGB", old.size, (36, 36, 36))
                    ),
                    dtype=np.int16,
                )
                - 36
            )
            rgba = np.array(out)
            rgba[:, :, :3] = np.clip(rgba[:, :, :3] + strokes, 0, 255)
            out = Image.fromarray(rgba)
        cover, other = masks(old.width, True)
        keep = (np.asarray(cover) > 0) & (np.asarray(other) == 0)
        out.paste(old, (0, 0), Image.fromarray(keep))
        assert np.array_equal(np.asarray(out)[keep], np.asarray(old)[keep])
        tex.set_image(out, target_format=4, mipmap_count=tex.m_MipCount)
        tex.save()
        expected[texobj.path_id] = tex.image_data
    data = next(iter(env.files.values())).save(packer="lz4")
    check = {o.path_id: o for o in UnityPy.load(data).objects}
    assert check[obj.path_id].read_typetree() == dst
    for pid, raw in expected.items():
        assert check[pid].read().get_image_data() == raw
    tmp = bundle.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(bundle)


if __name__ == "__main__":
    main()
