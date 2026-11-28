"""Apply the Beowulf metal finish only to the named metal materials."""

from pathlib import Path
import sys

import UnityPy


METALS = {
    "aa_50_beowulf_barrel",
    "aa_50_beowulf_gas_block",
    "aa_50_beowulf_barrel_neutral",
    "aa_50_beowulf_gas_block_neutral",
    "aa_50_beowulf_furniture",
}


def apply(path):
    env = UnityPy.load(path.read_bytes())
    changed = set()
    for obj in env.objects:
        if obj.type.name != "Material" or obj.peek_name() not in METALS:
            continue
        mat = obj.read_typetree()
        props = mat["m_SavedProperties"]
        if "_Glossness" not in dict(props["m_Floats"]):
            raise ValueError(f"Missing Glossness on {mat['m_Name']}")
        props["m_Floats"] = [
            (key, 3.0 if key == "_Glossness" else value)
            for key, value in props["m_Floats"]
        ]
        obj.save_typetree(mat)
        changed.add(mat["m_Name"])
    if changed != METALS:
        raise ValueError(f"Missing metal materials: {METALS - changed}")
    temp = path.with_suffix(".tmp")
    temp.write_bytes(next(iter(env.files.values())).save(packer="lz4"))
    temp.replace(path)


if __name__ == "__main__":
    apply(Path(sys.argv[1]))
