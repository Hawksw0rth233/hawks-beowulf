import copy
import io
import json
import wave
import math
import struct

from UnityPy.streams import EndianBinaryReader
from pathlib import Path

import UnityPy

ROOT = Path(__file__).parent
OUT = ROOT / "Staging/bundles"
GAME = Path("E:/SPT 4.1.6")
BUILTIN = GAME / "EscapeFromTarkov_Data/StreamingAssets/Windows"
LIVE = GAME / "SPT_Runtime/user/mods/Hawks-Beowulf"
CLIPS = "hawks_beowulf_clips.bundle"
BANKS = "hawks_beowulf_banks.bundle"
LOWER = "hawks_beowulf_lower.bundle"
BANK_CAB = "CAB-b0e0a0f0127a42be0300f1ee00000001"
BODY, TAIL = -4991714306265065032, -1803197882944501267


def load(path):
    env = UnityPy.load(str(path))
    return env, next(iter(env.files.values()))


def pointer(file_id, path_id):
    return {"m_FileID": file_id, "m_PathID": path_id}


def add_external(file, cab):
    entry = copy.copy(file.externals[0])
    entry.path = f"archive:/{cab}/{cab}"
    entry.guid = bytes(16)
    file.externals.append(entry)
    return len(file.externals)


env, bundle = load(BUILTIN / "assets/content/audio/banks/m4a1.bundle")
objects = list(env.objects)
container = next(obj for obj in objects if obj.type.name == "AssetBundle")
serialized = container.assets_file
names = ("fire", "indoor", "outdoor-tail", "indoor-tail")
audio = dict(zip(names, (obj for obj in objects if obj.type.name == "AudioClip")))
audio = {name: audio[name] for name in names}
lengths = {}
resource = bytearray()
item_templates = json.loads(
    (ROOT / "Staging/db/CustomItems/beowulf.json").read_text(encoding="utf-8-sig")
)
(rpm,) = (
    row["overrideProperties"]["bFirerate"]
    for row in item_templates.values()
    if "bFirerate" in row["overrideProperties"]
)
sample_rate = 44100
channels = 2
beat_samples = round(sample_rate * 60 / rpm)
donor_audio = UnityPy.load(str(BUILTIN / "assets/content/audio/weapons/m4a1.bundle"))
donor_clips = {
    obj.path_id: obj for obj in donor_audio.objects if obj.type.name == "AudioClip"
}


def read_donor(path_id):
    obj = donor_clips[path_id]
    with wave.open(io.BytesIO(next(iter(obj.read().samples.values())))) as clip:
        assert (clip.getframerate(), clip.getnchannels(), clip.getsampwidth()) == (
            sample_rate,
            channels,
            2,
        )
        samples = struct.unpack(
            f"<{clip.getnframes() * channels}h", clip.readframes(clip.getnframes())
        )
    return list(zip(samples[::2], samples[1::2]))


def pcm_bytes(frames):
    return b"".join(struct.pack("<hh", *frame) for frame in frames)


def resample(frames, step):
    result = []
    for index in range(round(len(frames) / step)):
        position = index * step
        left = min(int(position), len(frames) - 1)
        right = min(left + 1, len(frames) - 1)
        blend = position - left
        result.append(
            tuple(a + (b - a) * blend for a, b in zip(frames[left], frames[right]))
        )
    return result


def make_take(body_id, tail_id, target_dbfs):
    loop = read_donor(body_id)
    single = loop[: round(len(loop) / 16)]
    head = resample(single, len(single) / beat_samples)
    assert len(head) == beat_samples
    tail = resample(read_donor(tail_id), 0.9)
    overlap = 176
    for index in range(overlap):
        blend = (index + 1) / overlap
        head[-overlap + index] = tuple(
            a * (1 - blend) + b * blend
            for a, b in zip(head[-overlap + index], tail[index])
        )

    # Add low-mid weight and soften the sharpest high frequencies.
    shaped = []
    low = [0.0, 0.0]
    high_cut = [0.0, 0.0]
    for frame in head + tail[overlap:]:
        row = []
        for channel, sample in enumerate(frame):
            low[channel] += 0.055 * (sample - low[channel])
            high_cut[channel] += 0.48 * (sample - high_cut[channel])
            row.append(
                (0.76 * sample + 0.24 * high_cut[channel] + 0.42 * low[channel]) / 32768
            )
        shaped.append(row)
    peak = 10 ** (-0.5 / 20)
    target_power = 10 ** (target_dbfs / 10)
    low_gain, high_gain = 0.0, 32.0
    for _ in range(28):
        gain = (low_gain + high_gain) / 2
        power = sum(
            (peak * math.tanh(gain * x)) ** 2
            for frame in shaped[:beat_samples]
            for x in frame
        )
        if power / (beat_samples * channels) < target_power:
            low_gain = gain
        else:
            high_gain = gain
    return [
        tuple(round(32768 * peak * math.tanh(high_gain * x)) for x in frame)
        for frame in shaped
    ]


takes = {
    "fire": make_take(5884916497275843946, 5171948766941939339, -8.0),
    "indoor": make_take(-3247868698438782021, -4920353489360706219, -7.42),
}
pcm_by_name = {}
for body, tail in (("fire", "outdoor-tail"), ("indoor", "indoor-tail")):
    take = takes[body]
    pcm_by_name[body] = pcm_bytes(take[:beat_samples]) * 16
    pcm_by_name[tail] = pcm_bytes(take[beat_samples:])

for name, obj in audio.items():
    pcm = pcm_by_name[name]
    samples = len(pcm) // (2 * channels)
    pcm += bytes((-len(pcm)) % 32)
    fsb = struct.pack("<4s6I32x", b"FSB5", 1, 1, 8, 0, len(pcm), 2)
    fsb += struct.pack("<Q", (samples << 34) | (1 << 5) | (8 << 1)) + pcm
    data = obj.read_typetree()
    lengths[name] = samples / 44100
    data.update(
        m_Name=f"beowulf-{name}",
        m_Channels=channels,
        m_Frequency=sample_rate,
        m_Length=lengths[name],
        m_SubsoundIndex=0,
    )
    data["m_Resource"] = dict(
        m_Source=f"archive:/{BANK_CAB}/{BANK_CAB}.resource",
        m_Offset=len(resource),
        m_Size=len(fsb),
    )
    obj.save_typetree(data)
    resource.extend(fsb)

entries = []
preload = []
for obj in objects:
    if obj.path_id not in (BODY, TAIL):
        if (
            obj.type.name not in ("AssetBundle", "MonoScript")
            and obj not in audio.values()
        ):
            del serialized.objects[obj.path_id]
        continue

    bank = obj.read_typetree()
    names = (
        ("fire", "indoor") if obj.path_id == BODY else ("outdoor-tail", "indoor-tail")
    )
    bank["m_Name"] = "beowulf_body" if obj.path_id == BODY else "beowulf_tail"
    refs = [pointer(0, audio[name].path_id) for name in names]
    for environment, ref in zip(bank["Environments"], refs, strict=True):
        for distance in environment["Clips"]:
            distance["Clips"] = [ref]
    bank["BaseVolume"] = 1.0
    bank["_clipLiength"] = max(lengths[name] for name in names)
    obj.save_typetree(bank)

    local = pointer(0, obj.path_id)
    dependencies = [local, bank["m_Script"], bank["BlendOptions"], *refs]
    entries.append(
        (
            f"assets/beowulfaudio/{bank['m_Name']}.asset",
            {
                "preloadIndex": len(preload),
                "preloadSize": len(dependencies),
                "asset": local,
            },
        )
    )
    preload.extend(dependencies)

header = container.read_typetree()
header["m_Name"] = header["m_AssetBundleName"] = BANKS
header["m_Container"] = entries
header["m_PreloadTable"] = preload
blend_cab = serialized.externals[0].path.rsplit("/", 1)[-1]
header["m_Dependencies"] = [blend_cab.lower()]
container.save_typetree(header)
reader = EndianBinaryReader(bytes(resource))
reader.flags = next(
    file.flags for name, file in bundle.files.items() if name.endswith(".resource")
)
bundle.files = {BANK_CAB: serialized, BANK_CAB + ".resource": reader}
(OUT / BANKS).write_bytes(bundle.save(packer="lz4"))

decoded = {}
for obj in UnityPy.load(str(OUT / BANKS)).objects:
    if obj.type.name != "AudioClip":
        continue
    with wave.open(io.BytesIO(next(iter(obj.read().samples.values())))) as clip:
        assert clip.getframerate() == 44100 and clip.getnchannels() == channels
        decoded[obj.peek_name()] = clip.readframes(clip.getnframes())

for body, tail in (("fire", "outdoor-tail"), ("indoor", "indoor-tail")):
    head = decoded[f"beowulf-{body}"]
    release = decoded[f"beowulf-{tail}"]
    beat_bytes = beat_samples * 2 * channels
    assert head == head[:beat_bytes] * 16
    assert head[-beat_bytes:] + release == pcm_bytes(takes[body])

original = OUT / LOWER
env, bundle = load(original)
count = 0
for obj in env.objects:
    if obj.type.name != "MonoBehaviour":
        continue
    try:
        tree = obj.read_typetree()
    except Exception:
        continue
    if not {"Body", "Tail", "BodySilenced"} <= tree.keys():
        continue
    bank_ref = add_external(obj.assets_file, BANK_CAB)
    previous_body = tree["Body"]
    previous_tail = tree["Tail"]
    previous_doublet = tree["Doublet"]
    tree["Body"] = pointer(bank_ref, BODY)
    tree["Tail"] = pointer(bank_ref, TAIL)
    if tree["Doublet"]["m_PathID"]:
        tree["Doublet"] = pointer(bank_ref, BODY)
    obj.save_typetree(tree)
    lower_header = next(
        entry
        for entry in obj.assets_file.objects.values()
        if entry.type.name == "AssetBundle"
    )
    data = lower_header.read_typetree()
    data["m_Dependencies"].append(BANK_CAB.lower())
    replacements = [(previous_body, tree["Body"]), (previous_tail, tree["Tail"])]
    if previous_doublet["m_PathID"]:
        replacements.append((previous_doublet, tree["Doublet"]))
    replaced = set()
    for index, ref in enumerate(data["m_PreloadTable"]):
        for old_ref, new_ref in replacements:
            if ref == old_ref:
                data["m_PreloadTable"][index] = new_ref
                replaced.add(new_ref["m_PathID"])
                break
    assert {BODY, TAIL} <= replaced, replaced
    lower_header.save_typetree(data)
    count += 1
assert count == 1
(OUT / LOWER).write_bytes(bundle.save(packer="lz4"))

manifest = json.loads((ROOT / "Staging/bundles.json").read_text(encoding="utf-8-sig"))
rows = [row for row in manifest["manifest"] if row["key"] not in (CLIPS, BANKS)]
lower = next(row for row in rows if row["key"] == LOWER)
lower["dependencyKeys"] = list(dict.fromkeys([*lower["dependencyKeys"], BANKS]))
manifest["manifest"] = [
    {
        "key": BANKS,
        "dependencyKeys": ["assets/content/audio/blendoptions/assets.bundle"],
    },
    *rows,
]
(ROOT / "Staging/bundles.json").write_text(json.dumps(manifest, indent=2) + "\n")
print("Built native Beowulf audio banks and redirected regular firing audio.")
