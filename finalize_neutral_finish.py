"""Finalize the receiver and brake atlases after compression, preserving other parts at every mip."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter
import UnityPy
from UnityPy.export.Texture2DConverter import parse_image_data


def coverage(input_dir, atlas, size):
    selected = Image.new("L", (size, size))
    protected = Image.new("L", selected.size)
    for path in input_dir.glob("*.json"):
        mesh = json.loads(path.read_text())
        vertices = np.asarray(mesh["vertices"]).reshape(-1, 3)
        uv = np.asarray(mesh["uvs"]).reshape(-1, 2) * [size, -size] + [0, size]
        for surface in mesh["surfaces"]:
            if surface["material"] != atlas:
                continue
            for triangle in np.asarray(surface["indices"]).reshape(-1, 3):
                brake = path.stem == "barrel" and vertices[triangle, 1].max() < -0.36
                target = (
                    selected if brake or path.stem in ("upper", "lower") else protected
                )
                ImageDraw.Draw(target).polygon(
                    [tuple(p) for p in uv[triangle]], fill=255
                )
    return ImageChops.subtract(
        selected.filter(ImageFilter.MaxFilter(5)), protected
    ), protected


def levels(texture):
    raw = texture.get_image_data()
    fmt = texture.m_TextureFormat
    width, height = texture.m_Width, texture.m_Height
    reader = texture.object_reader
    offset = 0
    for _ in range(texture.m_MipCount):
        if fmt == 4:
            count = width * height * 4
        else:
            count = (
                max(1, (width + 3) // 4)
                * max(1, (height + 3) // 4)
                * {10: 8, 12: 16}[fmt]
            )
        im = parse_image_data(
            raw[offset : offset + count],
            width,
            height,
            fmt,
            reader.version,
            reader.platform,
            texture.m_PlatformBlob,
            True,
        )
        yield im.convert("RGBA")
        offset += count
        width, height = max(1, width // 2), max(1, height // 2)
    assert offset == len(raw)


def digest(array):
    return hashlib.sha256(array.tobytes()).digest()


def finalize(source, destination, input_dir):
    pack = UnityPy.load(str(source))
    checks = {}
    for obj in pack.objects:
        if obj.type.name != "Texture2D":
            continue
        name = obj.peek_name()
        atlas, _, kind = name.rpartition("_")
        if atlas not in (
            "aa_50_beowulf_receiver",
            "aa_50_beowulf_furniture",
        ) or kind not in ("BaseColor", "SpecMap"):
            continue
        tex = obj.read()
        region, protected = coverage(input_dir, atlas, tex.m_Width)
        chunks = []
        checks[name] = []
        for im in levels(tex):
            pixels = np.array(im)
            mask = np.asarray(region.resize(im.size, Image.Resampling.BOX)) > 0
            other = np.asarray(protected.resize(im.size, Image.Resampling.BOX)) > 0
            mask &= ~other
            before = digest(pixels[~mask])
            alpha = digest(pixels[:, :, 3])
            gray = np.asarray(im.convert("L"))[mask]
            pixels[mask, :3] = gray[:, None]
            checks[name].append((mask, before, alpha, digest(gray)))
            chunks.append(pixels[::-1].tobytes())
        tex.image_data = b"".join(chunks)
        tex.m_TextureFormat = 4  # Unity RGBA32
        tex.m_CompleteImageSize = len(tex.image_data)
        if tex.m_StreamData:
            tex.m_StreamData.path = ""
            tex.m_StreamData.size = tex.m_StreamData.offset = 0
        tex.save()
    assert len(checks) == 4
    destination.write_bytes(next(iter(pack.files.values())).save(packer="lz4"))
    verified = set()
    for obj in UnityPy.load(str(destination)).objects:
        if obj.type.name != "Texture2D" or obj.peek_name() not in checks:
            continue
        name = obj.peek_name()
        tex = obj.read()
        assert tex.m_TextureFormat == 4
        for im, (mask, other, alpha, gray) in zip(
            levels(tex), checks[name], strict=True
        ):
            pixels = np.asarray(im)
            assert digest(pixels[~mask]) == other and digest(pixels[:, :, 3]) == alpha
            assert all(digest(pixels[mask, i]) == gray for i in range(3))
        verified.add(name)
        print(name, tex.m_MipCount, "levels verified")
    assert verified == set(checks)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("destination", type=Path)
    args = cli.parse_args()
    finalize(
        args.source, args.destination, Path(__file__).parent / "Unity/Assets/Input"
    )
