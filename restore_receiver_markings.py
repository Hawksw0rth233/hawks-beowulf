"""Restore original receiver markings before the final lossless 4K texture bake."""

from pathlib import Path
import argparse

import numpy as np
from PIL import Image
from scipy.ndimage import grey_closing, grey_opening
import UnityPy

NAME = "aa_50_beowulf_receiver_BaseColor"
# Reference positions on the 768px-wide contact sheet. Most marks are dark engravings.
MARKS = [
    (463, 347, 518, 408),
    (182, 377, 232, 392),
    (230, 394, 252, 411),
    (250, 378, 276, 395),
    (372, 394, 397, 410),
    (397, 409, 427, 425),
    (367, 237, 394, 259),
    (427, 237, 474, 259),
    (481, 237, 525, 259),
    (556, 237, 588, 259),
    (280, 285, 349, 306),
    (153, 310, 233, 330),
]


def restore(original, current):
    original = original.convert("L")
    assert original.size == (4096, 4096)
    result = np.array(current.convert("RGB"))
    for x0, y0, x1, y1 in MARKS:
        box = tuple(round(v * 4096 / 768) for v in (x0, y0, x1, y1))
        x, y, r, b = box
        padding = 14
        sample = np.asarray(
            original.crop((x - padding, y - padding, r + padding, b + padding)),
            dtype=np.int16,
        )
        # Estimate the local finish across each narrow stroke. Keep its full grayscale coverage.
        bright = y0 == 237
        ink = (
            sample - grey_opening(sample, size=13)
            if bright
            else sample - grey_closing(sample, size=13)
        )
        ink = ink[padding:-padding, padding:-padding]
        patch = np.clip(36 + ink, 0, 255).astype("uint8")
        result[y:b, x:r] = patch[:, :, None]
    return Image.fromarray(result)


def bake(original, source_image, bundle, destination):
    env = UnityPy.load(str(bundle))
    (obj,) = (
        o for o in env.objects if o.type.name == "Texture2D" and o.peek_name() == NAME
    )
    tex = obj.read()
    alpha = (
        tex.image.convert("RGBA")
        .getchannel("A")
        .resize((4096, 4096), Image.Resampling.BILINEAR)
    )
    packed = tex.image.convert("RGB").resize((4096, 4096), Image.Resampling.BICUBIC)
    original = Image.open(original)
    full = restore(original, packed)
    full.putalpha(alpha)
    tex.set_image(full, target_format=4, mipmap_count=11)
    tex.save()
    destination.write_bytes(next(iter(env.files.values())).save(packer="lz4"))
    check = UnityPy.load(str(destination))
    final = next(
        o.read()
        for o in check.objects
        if o.type.name == "Texture2D" and o.peek_name() == NAME
    )
    assert (
        final.m_TextureFormat == 4 and final.m_Width == 4096 and final.m_MipCount == 11
    )
    assert final.image.convert("RGBA").tobytes() == full.tobytes()
    # Compare all mip levels against the same uncompressed image pyramid used by UnityPy.
    data = final.get_image_data()
    offset = 0
    level = full
    for i in range(final.m_MipCount):
        count = level.width * level.height * 4
        assert (
            data[offset : offset + count]
            == level.transpose(Image.Transpose.FLIP_TOP_BOTTOM).tobytes()
        )
        offset += count
        level = level.resize(
            (level.width // 2, level.height // 2), Image.Resampling.BICUBIC
        )
    assert len(data) == offset
    with Image.open(source_image) as source:
        restored = restore(original, source)
        if "A" in source.getbands():
            restored.putalpha(source.getchannel("A"))
    restored.save(source_image)
    print("Verified 4096x4096 RGBA32, 11 mip levels and 12 marking regions.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("original", "source_image", "bundle", "destination"):
        parser.add_argument(name, type=Path)
    bake(**vars(parser.parse_args()))
