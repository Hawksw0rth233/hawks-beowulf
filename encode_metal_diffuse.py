"""Encode the metal diffuse maps with the alpha range of the donor EFT material."""

import sys
from pathlib import Path

import UnityPy
from PIL import Image, ImageStat

DONOR_PATH = "assets/content/items/mods/pistol grips/pistolgrip_ar15_magpul_moe_mesh"
NAMES = {"aa_50_beowulf_receiver_BaseColor", "aa_50_beowulf_furniture_BaseColor"}


def convert(source, target, game_assets):
    donor = UnityPy.load(str(game_assets / DONOR_PATH))
    diffuse = next(
        obj.read()
        for obj in donor.objects
        if obj.type.name == "Texture2D"
        and obj.peek_name() == "pistolgrip_ar15_magpul_moe_LOD0_diff"
    )
    neutral_alpha = round(ImageStat.Stat(diffuse.image.getchannel("A")).mean[0])
    pack = UnityPy.load(str(source))
    changed = set()
    for obj in pack.objects:
        if obj.type.name != "Texture2D" or obj.peek_name() not in NAMES:
            continue
        texture = obj.read()
        image = texture.image.convert("RGBA")
        image.putalpha(Image.new("L", image.size, neutral_alpha))
        texture.set_image(
            image,
            target_format=diffuse.m_TextureFormat,
            mipmap_count=texture.m_MipCount,
        )
        texture.save()
        changed.add(texture.m_Name)
    assert changed == NAMES
    target.write_bytes(next(iter(pack.files.values())).save(packer="lz4"))
    for obj in UnityPy.load(str(target)).objects:
        if obj.type.name == "Texture2D" and obj.peek_name() in NAMES:
            texture = obj.read()
            assert texture.m_TextureFormat == diffuse.m_TextureFormat
            alpha = texture.image.getchannel("A").getextrema()
            assert alpha == (neutral_alpha, neutral_alpha), alpha
            print(texture.m_Name, texture.m_TextureFormat, alpha)


if __name__ == "__main__":
    convert(*(Path(arg) for arg in sys.argv[1:]))
