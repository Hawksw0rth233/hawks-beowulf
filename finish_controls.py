"""Finish the releases separately and restore the port cover from the original asset."""

import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
import UnityPy

ROOT = Path(__file__).parent
ATLAS = "aa_50_beowulf_receiver"
# Export order: 4,403 upper triangles, 10,552 port cover triangles, forward assist.
COVER_START = 4403 * 3
COVER_END = COVER_START + 10552 * 3


def masks(size, cover_only):
    selected, protected = (Image.new("L", (size, size)) for _ in range(2))
    brushes = [ImageDraw.Draw(protected), ImageDraw.Draw(selected)]
    for file in (ROOT / "Unity/Assets/Input").glob("*.json"):
        mesh = json.loads(file.read_bytes())
        uv = np.asarray(mesh["uvs"]).reshape(-1, 2) * [size, -size] + [0, size]
        for surface in mesh["surfaces"]:
            if surface["material"] != ATLAS:
                continue
            for tri in np.asarray(surface["indices"]).reshape(-1, 3):
                is_cover = file.stem == "upper" and COVER_START <= tri[0] < COVER_END
                pick = (
                    is_cover if cover_only else file.stem in ("release", "bolt_catch")
                )
                brushes[int(pick)].polygon([tuple(v) for v in uv[tri]], fill=255)
    return selected.filter(ImageFilter.MaxFilter(5)), protected


def bake(path):
    env = UnityPy.load(path.read_bytes())
    expected = {}
    for obj in env.objects:
        if obj.type.name != "Texture2D":
            continue
        value = {ATLAS + "_BaseColor": 35, ATLAS + "_SpecMap": 26}.get(obj.peek_name())
        if value is None:
            continue
        tex = obj.read()
        assert tex.m_TextureFormat == 4 and not tex.m_StreamData.size
        region, protected = masks(tex.m_Width, False)
        cover, others = masks(tex.m_Width, True)
        source_dir = ROOT / "Assets/materials" / ATLAS
        if obj.peek_name().endswith("_BaseColor"):
            source = Image.open(source_dir / (ATLAS + "_BaseColor.png")).convert("RGB")
        else:
            with Image.open(source_dir / (ATLAS + "_Roughness.png")) as rough:
                roughness = np.asarray(rough, dtype=np.float32) / 65535
                source = Image.fromarray(
                    np.rint(48 - 24 * roughness).astype(np.uint8)
                ).convert("RGB")
        raw = bytearray(tex.get_image_data())
        offset = 0
        w, h = tex.m_Width, tex.m_Height
        for _ in range(tex.m_MipCount):
            shape = (w, h)
            mask = (np.asarray(region.resize(shape, Image.Resampling.BOX)) > 0) & (
                np.asarray(protected.resize(shape, Image.Resampling.BOX)) == 0
            )
            count = w * h * 4
            pixels = np.frombuffer(raw, np.uint8, count=count, offset=offset).reshape(
                h, w, 4
            )[::-1]
            if offset == 0:
                print(
                    obj.peek_name(),
                    "selected",
                    mask.sum(),
                    "changed",
                    np.any(pixels[mask, :3] != value, axis=1).sum(),
                )
                assert mask.any()
            cover_mask = (np.asarray(cover.resize(shape, Image.Resampling.BOX)) > 0) & (
                np.asarray(others.resize(shape, Image.Resampling.BOX)) == 0
            )
            original = np.asarray(source.resize(shape, Image.Resampling.LANCZOS))
            if offset == 0:
                print(
                    "cover texels",
                    cover_mask.sum(),
                    "original RGB range",
                    original[cover_mask].min(),
                    original[cover_mask].max(),
                )
                assert (
                    cover_mask.any()
                    and original[cover_mask].max() > original[cover_mask].min()
                )
            pixels[mask, :3] = value
            pixels[cover_mask, :3] = original[cover_mask]
            offset += count
            w, h = max(1, w // 2), max(1, h // 2)
        assert offset == len(raw)
        tex.image_data = bytes(raw)
        tex.save()
        expected[obj.path_id] = tex.image_data
    assert len(expected) == 2
    result = next(iter(env.files.values())).save(packer="lz4")
    for obj in UnityPy.load(result).objects:
        if obj.path_id in expected:
            assert obj.read().get_image_data() == expected[obj.path_id]
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(result)
    tmp.replace(path)


if __name__ == "__main__":
    bake(ROOT / "Staging/bundles/hawks_beowulf_meshes_matte.bundle")
