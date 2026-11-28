"""Split the final textured barrel mesh and build the removable factory brake."""

import argparse
import copy
import hashlib
import json
import struct
import uuid
from pathlib import Path

import UnityPy

PAYLOAD = "hawks_beowulf_meshes_matte.bundle"
BARREL = "hawks_beowulf_barrel.bundle"
BRAKE = "hawks_beowulf_brake.bundle"
BARREL_ID = "fc27751056a7f56e2a54cff0"
DONOR = "5caf17c9ae92150b30006be1"
MESH_ID = 602340511000000003
# WTT adds registered clones to slots that already list their donor template.
FACTORY_MUZZLES = (
    "67d41883f378a36c4706eeb7",  # AK-50 brake
    DONOR,  # ASh-12 brake
    "5caf187cae92157c28402e43",  # ASh-12 suppressor
)


def item_id(key):
    return hashlib.sha256(("team.aminus.beowulf/" + key).encode()).hexdigest()[:24]


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def save(env, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(next(iter(env.files.values())).save(packer="lz4"))


def submesh(tree, raw, start, stop, origin):
    data = copy.deepcopy(tree)
    stride = 48
    verts = bytearray(raw[stride * start : stride * stop])
    count = stop - start
    points = []
    for i in range(count):
        x, y, z = struct.unpack_from("<3f", verts, i * stride)
        points.append((x, y - origin, z))
        struct.pack_into("<f", verts, i * stride + 4, y - origin)
    mins, maxs = map(list, zip(*[(min(col), max(col)) for col in zip(*points)]))
    box = {
        key: dict(zip("xyz", vals))
        for key, vals in [
            ("m_Center", [(a + b) / 2 for a, b in zip(mins, maxs)]),
            ("m_Extent", [(b - a) / 2 for a, b in zip(mins, maxs)]),
        ]
    }
    indices = struct.unpack(
        "<%dI" % tree["m_SubMeshes"][0]["indexCount"], bytes(tree["m_IndexBuffer"])
    )
    filtered = []
    for tri in zip(*[iter(indices)] * 3):
        inside = [start <= i < stop for i in tri]
        assert all(inside) or not any(inside)
        if all(inside):
            filtered.extend(i - start for i in tri)
    assert len(filtered) == count
    data["m_VertexData"].update(m_VertexCount=count, m_DataSize=bytes(verts))
    data["m_IndexBuffer"] = struct.pack("<%dI" % count, *filtered)
    data["m_LocalAABB"] = box
    data["m_SubMeshes"][0].update(
        firstByte=0, firstVertex=0, vertexCount=count, indexCount=count, localAABB=box
    )
    return data


def split_factory_stats(items, integrated):
    """Give the factory brake AK-50 modifiers while preserving the assembled rifle."""
    reference = items["67d41883f378a36c4706eeb7"]["_props"]
    additive = ("Weight", "Recoil", "Ergonomics", "Loudness", "Accuracy", "Velocity")
    multiplicative = ("DurabilityBurnModificator", "HeatFactor", "CoolFactor")
    brake = {
        key: reference[key] for key in (*additive, *multiplicative, "ExtraSizeLeft")
    }
    barrel = {key: round(integrated.get(key, 0) - brake[key], 8) for key in additive}
    for key in multiplicative:
        barrel[key] = integrated[key] / brake[key]
    # The AK-50 brake adds no inventory cells. Keep the old footprint on the barrel.
    barrel["ExtraSizeLeft"] = integrated["ExtraSizeLeft"]
    return brake, barrel


def build(source, out, runtime):
    items = read(runtime / "SPT_Data/database/templates/items.json")
    base = runtime.parent / "EscapeFromTarkov_Data/StreamingAssets/Windows"
    env = UnityPy.load(str(source / "bundles" / PAYLOAD))
    mesh = next(
        o for o in env.objects if o.type.name == "Mesh" and o.peek_name() == "barrel"
    )
    material = next(
        o
        for o in env.objects
        if o.type.name == "Material" and o.peek_name() == "aa_50_beowulf_barrel"
    )
    tree = mesh.read_typetree()
    raw = bytes(tree["m_VertexData"]["m_DataSize"])
    # Export order is gas tube, barrel, then the original Fixed Muzzle Device object.
    assert tree["m_VertexData"]["m_VertexCount"] == 9654 and len(raw) == 9654 * 48
    split = 6594
    brake_y = [struct.unpack_from("<f", raw, i * 48 + 4)[0] for i in range(split, 9654)]
    origin = max(brake_y)
    tip = min(brake_y)
    assert -0.374 < origin < -0.372 and -0.445 < tip < -0.444
    end = -min(struct.unpack_from("<f", raw, i * 48 + 4)[0] for i in range(split))
    brake_mesh = copy.copy(mesh)
    brake_mesh.path_id = MESH_ID
    assert MESH_ID not in mesh.assets_file.objects
    mesh.assets_file.objects[MESH_ID] = brake_mesh
    brake = submesh(tree, raw, split, 9654, origin)
    brake["m_Name"] = "beowulf_tank_brake"
    brake_mesh.save_typetree(brake)
    bare = submesh(tree, raw, 0, split, 0)
    mesh.save_typetree(bare)
    cab = mesh.assets_file.name
    save(env, out / "bundles" / PAYLOAD)
    barrel = UnityPy.load(str(source / "bundles" / BARREL))
    for obj in barrel.objects:
        if obj.type.name == "MonoBehaviour":
            data = obj.read_typetree()
            if "pivotPosition" in data and "Icon" in data:
                c = bare["m_LocalAABB"]["m_Center"]
                data["pivotPosition"] = dict(x=c["x"], y=c["z"], z=-c["y"])
                obj.save_typetree(data)
        if obj.type.name == "Transform":
            data = obj.read_typetree()
            name = obj.assets_file.objects[data["m_GameObject"]["m_PathID"]].peek_name()
            if name in ("mod_muzzle", "fireport", "muzzleflash_000"):
                data["m_LocalPosition"] = dict(
                    x=0.0,
                    y=0.0,
                    z={
                        "mod_muzzle": -origin,
                        "fireport": end,
                        "muzzleflash_000": end + 0.016,
                    }[name],
                )
                obj.save_typetree(data)
    save(barrel, out / "bundles" / BARREL)
    native = items[DONOR]["_props"]["Prefab"]["path"]
    donor = UnityPy.load(str(base / native))
    bundle = next(iter(donor.files.values()))
    old = next(k for k in bundle.files if k.startswith("CAB-") and "." not in k)
    new = "CAB-" + uuid.uuid5(uuid.NAMESPACE_URL, BRAKE).hex
    asset = bundle.files[old]
    ext = copy.copy(asset.externals[0])
    ext.path = f"archive:/{cab}/{cab}"
    ext.guid = bytes(16)
    asset.externals.append(ext)

    def ref(pid):
        return {"m_FileID": len(asset.externals), "m_PathID": pid}

    refs = [ref(MESH_ID), ref(material.path_id)]
    for obj in list(donor.objects):
        kind = obj.type.name
        if kind not in (
            "MeshRenderer",
            "MeshFilter",
            "Transform",
            "AssetBundle",
            "Mesh",
            "Texture2D",
            "MonoBehaviour",
        ):
            continue
        d = obj.read_typetree()
        if kind == "MeshRenderer":
            d["m_Materials"] = [refs[1]]
        elif kind == "MeshFilter":
            d["m_Mesh"] = refs[0]
        elif kind == "Transform":
            name = asset.objects[d["m_GameObject"]["m_PathID"]].peek_name()
            if name == "muzzleflash_000":
                d["m_LocalPosition"] = dict(x=0.0, y=0.0, z=origin - tip)
            elif name.startswith("muzzleflash_"):
                d["m_LocalPosition"]["z"] = (origin - tip) * 0.55
            else:
                continue
        elif kind == "MonoBehaviour":
            if "pivotPosition" not in d or "Icon" not in d:
                continue
            center = brake["m_LocalAABB"]["m_Center"]
            d["pivotPosition"] = dict(x=center["x"], y=center["z"], z=-center["y"])
        elif kind in ("Mesh", "Texture2D"):
            stream = d.get("m_StreamData", {})
            if old not in stream.get("path", ""):
                continue
            stream["path"] = stream["path"].replace(old, new)
        else:
            d["m_Name"] = d["m_AssetBundleName"] = BRAKE
            d["m_Dependencies"].append(cab.lower())
            table = d["m_PreloadTable"]
            for i, (name, entry) in enumerate(d["m_Container"]):
                offset, count = entry["preloadIndex"], entry["preloadSize"]
                entry["preloadIndex"] = len(table)
                entry["preloadSize"] = count + 2
                table.extend(table[offset : offset + count] + refs)
                d["m_Container"][i] = (
                    name.replace(Path(native).stem, Path(BRAKE).stem),
                    entry,
                )
        obj.save_typetree(d)
    bundle.files = {k.replace(old, new): v for k, v in bundle.files.items()}
    save(donor, out / "bundles" / BRAKE)
    manifest = read(source / "bundles.json")
    deps = read(base / "Windows.json")[native]["Dependencies"]
    manifest["manifest"].append(dict(key=BRAKE, dependencyKeys=[*deps, PAYLOAD]))
    write(out / "bundles.json", manifest)
    file = Path("db/CustomItems/beowulf.json")
    db = read(source / file)
    bar = db[BARREL_ID]
    brake_id = item_id("tank_brake")
    donor_barrel = items[bar["itemTplToClone"]]["_props"]
    slot = copy.deepcopy(
        next(s for s in donor_barrel["Slots"] if s["_name"] == "mod_muzzle")
    )
    slot.update(_id=item_id("barrel/mod_muzzle"), _parent=BARREL_ID)
    slot["_props"]["filters"] = [{"Filter": [brake_id, *FACTORY_MUZZLES], "Shift": 0}]
    bar["overrideProperties"]["Slots"].append(slot)
    integrated = donor_barrel | bar["overrideProperties"]
    brake_stats, bare_stats = split_factory_stats(items, integrated)
    bar["overrideProperties"].update(bare_stats)
    bar["locales"]["en"]["description"] = (
        "A dedicated .50 Beowulf barrel with a gas tube and a mount for a detachable muzzle device."
    )
    handbook = read(runtime / "SPT_Data/database/templates/handbook.json")["Items"]
    price = next(i for i in handbook if i["Id"] == DONOR)
    db[brake_id] = dict(
        itemTplToClone=DONOR,
        addtoModSlots=True,
        modSlot=["mod_muzzle"],
        parentId=items[DONOR]["_parent"],
        handbookParentId=price["ParentId"],
        handbookPriceRoubles=price["Price"],
        fleaPriceRoubles=price["Price"],
        addtoTraders=False,
        locales={
            k: dict(name=name, shortName=short, description=desc)
            for k, name, short, desc in [
                (
                    "en",
                    "Alexander Arms .50 Beowulf Tank muzzle brake",
                    "Tank .50",
                    "A detachable twin-port muzzle brake for the Alexander Arms .50 Beowulf.",
                ),
                (
                    "ch",
                    "Alexander Arms .50 贝奥武夫 Tank 制退器",
                    "Tank .50",
                    "适用于 Alexander Arms .50 贝奥武夫的可拆卸双室枪口制退器。",
                ),
                (
                    "jp",
                    "Alexander Arms .50 Beowulf Tank マズルブレーキ",
                    "Tank .50",
                    "Alexander Arms .50 Beowulf 用の着脱式2ポートマズルブレーキ。",
                ),
            ]
        },
        overrideProperties=dict(
            Prefab=dict(path=BRAKE, rcid=""),
            ExaminedByDefault=True,
            **brake_stats,
        ),
    )
    write(out / file, db)
    preset = read(source / "beowulf-preset.json")
    preset["name"] = "Default"
    parent = next(i["id"] for i in preset["items"] if i["tpl"] == BARREL_ID)
    preset["items"].append(
        dict(
            id=item_id("preset/tank_brake"),
            tpl=brake_id,
            parent=parent,
            slot="mod_muzzle",
        )
    )
    write(out / "beowulf-preset.json", preset)


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    for arg in ("source", "out", "runtime"):
        args.add_argument(arg, type=Path)
    build(**vars(args.parse_args()))
