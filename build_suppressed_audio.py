"""Fit the four vanilla suppressed loop tracks to the current Beowulf cadence."""

import copy
import io
import json
import struct
import wave
from pathlib import Path

import numpy as np
import UnityPy
from UnityPy.streams import EndianBinaryReader

ROOT = Path(__file__).parent
STAGE = ROOT / "Staging"
GAME = Path("E:/SPT 4.1.6/EscapeFromTarkov_Data/StreamingAssets/Windows")
CAB = "CAB-16af4e5c9ee3476c8013424de90288e4"
KEY = "hawks_beowulf_suppressed.bundle"
BODY = -5927244022825591038
RATE = 44100


def frames(obj):
    with wave.open(io.BytesIO(next(iter(obj.read().samples.values())))) as wav:
        assert (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) == (
            RATE,
            2,
            2,
        )
        return np.frombuffer(wav.readframes(wav.getnframes()), "<i2").reshape(-1, 2)


def retime(audio, rpm):
    # Extend the decaying part of each report. Preserve the attack and both original edges.
    shots = []
    for i in range(16):
        shot = audio[round(i * len(audio) / 16) : round((i + 1) * len(audio) / 16)]
        target = round((i + 1) * 60 * RATE / rpm) - round(i * 60 * RATE / rpm)
        extra = target - len(shot)
        overlap = 220
        assert 0 < extra < len(shot) // 2
        candidates = range(
            max(extra + overlap, len(shot) // 2), len(shot) - overlap - 100, 8
        )

        def mismatch(pos):
            a = shot[pos : pos + overlap].astype(float)
            b = shot[pos - extra : pos - extra + overlap].astype(float)
            return np.mean((a - b) ** 2)

        pos = min(candidates, key=mismatch)
        blend = np.linspace(0, 1, overlap)[:, None]
        seam = np.rint(
            (1 - blend) * shot[pos : pos + overlap]
            + blend * shot[pos - extra : pos - extra + overlap]
        ).astype("<i2")
        result = np.concatenate([shot[:pos], seam, shot[pos - extra + overlap :]])
        assert len(result) == target and np.array_equal(
            result[: len(shot) // 2], shot[: len(shot) // 2]
        )
        assert np.array_equal(result[-100:], shot[-100:])
        shots.append(result)
    return np.concatenate(shots)


def build():
    items = json.loads((STAGE / "db/CustomItems/beowulf.json").read_bytes())
    rpm = items["64f2665a000042dc1c58e85e"]["overrideProperties"]["bFirerate"]
    native = UnityPy.load(str(GAME / "assets/content/audio/banks/m4a1.bundle"))
    sounds = {
        o.path_id: o
        for o in UnityPy.load(
            str(GAME / "assets/content/audio/weapons/m4a1.bundle")
        ).objects
        if o.type.name == "AudioClip"
    }
    body = next(o for o in native.objects if o.path_id == BODY)
    bank = body.read_typetree()
    header = next(o for o in native.objects if o.type.name == "AssetBundle")
    cab = body.assets_file
    clip_template = next(o for o in cab.objects.values() if o.type.name == "AudioClip")
    keep = {header.path_id, BODY, bank["m_Script"]["m_PathID"]}
    resource = bytearray()
    expected = {}
    refs = []
    for environment in bank["Environments"]:
        for distance in environment["Clips"]:
            for ref in distance["Clips"]:
                pid = ref["m_PathID"]
                result = retime(frames(sounds[pid]), rpm)
                expected[pid] = result
                pcm = result.tobytes()
                pcm += bytes(-len(pcm) % 32)
                fsb = struct.pack("<4s6I32x", b"FSB5", 1, 1, 8, 0, len(pcm), 2)
                fsb += (
                    struct.pack("<Q", (len(result) << 34) | (1 << 5) | (8 << 1)) + pcm
                )
                clip = copy.copy(clip_template)
                clip.path_id = pid
                data = clip.read_typetree()
                data.update(
                    m_Name="beowulf_" + sounds[pid].peek_name(),
                    m_Channels=2,
                    m_Frequency=RATE,
                    m_Length=len(result) / RATE,
                    m_SubsoundIndex=0,
                )
                data["m_Resource"] = dict(
                    m_Source=f"archive:/{CAB}/{CAB}.resource",
                    m_Offset=len(resource),
                    m_Size=len(fsb),
                )
                clip.save_typetree(data)
                resource.extend(fsb)
                cab.objects[pid] = clip
                keep.add(pid)
                ref["m_FileID"] = 0
                refs.append(ref)
    assert len(expected) == 4
    bank["m_Name"] = "beowulf_main_silenced"
    bank["_clipLiength"] = len(result) / RATE
    body.save_typetree(bank)
    ptr = dict(m_FileID=0, m_PathID=BODY)
    deps = [ptr, bank["m_Script"], bank["BlendOptions"], *refs]
    h = header.read_typetree()
    blend = cab.externals[bank["BlendOptions"]["m_FileID"] - 1].path.rsplit("/", 1)[-1]
    h.update(
        m_Name=KEY,
        m_AssetBundleName=KEY,
        m_Container=[
            (
                "assets/beowulfaudio/beowulf_main_silenced.asset",
                dict(preloadIndex=0, preloadSize=len(deps), asset=ptr),
            )
        ],
        m_PreloadTable=deps,
        m_Dependencies=[blend.lower()],
    )
    header.save_typetree(h)
    for pid in list(cab.objects):
        if pid not in keep:
            del cab.objects[pid]
    bundle = next(iter(native.files.values()))
    reader = EndianBinaryReader(bytes(resource))
    reader.flags = next(
        v.flags for k, v in bundle.files.items() if k.endswith(".resource")
    )
    bundle.files = {CAB: cab, CAB + ".resource": reader}
    data = bundle.save(packer="lz4")
    check = UnityPy.load(data)
    for o in check.objects:
        if o.type.name == "AudioClip":
            assert np.array_equal(frames(o), expected.pop(o.path_id))
    assert not expected
    (STAGE / "bundles" / KEY).write_bytes(data)
    lower = STAGE / "bundles/hawks_beowulf_lower.bundle"
    env = UnityPy.load(lower.read_bytes())
    obj = next(
        o
        for o in env.objects
        if o.type.name == "MonoBehaviour"
        and "BodySilenced" in o.serialized_type.node.dump_structure()
    )
    tree = obj.read_typetree()
    cab = obj.assets_file
    ext_path = f"archive:/{CAB}/{CAB}"
    if not any(e.path == ext_path for e in cab.externals):
        ext = copy.copy(cab.externals[0])
        ext.path = ext_path
        ext.guid = bytes(16)
        cab.externals.append(ext)
    old = tree["BodySilenced"]
    ref = dict(
        m_FileID=next(i for i, e in enumerate(cab.externals, 1) if e.path == ext_path),
        m_PathID=BODY,
    )
    tree["BodySilenced"] = ref
    obj.save_typetree(tree)
    header = next(o for o in env.objects if o.type.name == "AssetBundle")
    h = header.read_typetree()
    assert old in h["m_PreloadTable"]
    h["m_PreloadTable"] = [ref if p == old else p for p in h["m_PreloadTable"]]
    if CAB.lower() not in h["m_Dependencies"]:
        h["m_Dependencies"].append(CAB.lower())
    header.save_typetree(h)
    data = next(iter(env.files.values())).save(packer="lz4")
    check = next(o for o in UnityPy.load(data).objects if o.path_id == obj.path_id)
    assert check.read_typetree() == tree
    lower.write_bytes(data)
    file = STAGE / "bundles.json"
    manifest = json.loads(file.read_bytes())
    entries = manifest["manifest"]
    if not any(e["key"] == KEY for e in entries):
        entries.append(
            dict(
                key=KEY,
                dependencyKeys=["assets/content/audio/blendoptions/assets.bundle"],
            )
        )
    deps = next(e["dependencyKeys"] for e in entries if e["key"] == lower.name)
    if KEY not in deps:
        deps.append(KEY)
    file.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(
        f"Verified four 16-shot tracks at {rpm} RPM, {len(result)} frames each; stock tail references retained."
    )


if __name__ == "__main__":
    build()
