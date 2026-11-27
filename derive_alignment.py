import json
from pathlib import Path
import numpy as np
import UnityPy
from scipy.spatial.transform import Rotation

root = Path(__file__).parent
p = Path(
    r"E:/SPT 4.1.6/EscapeFromTarkov_Data/StreamingAssets/Windows/assets/content/weapons/m4a1/weapon_colt_m4a1_556x45_container.bundle"
)
objects = list(UnityPy.load(str(p)).objects)
names = {o.path_id: o.peek_name() for o in objects if o.type.name == "GameObject"}
nodes = {o.path_id: o.read_typetree() for o in objects if o.type.name == "Transform"}


def components(value, keys):
    return [value[k] for k in keys]


def world(node):
    matrix = np.eye(4)
    matrix[:3, :3] = Rotation.from_quat(
        components(node["m_LocalRotation"], "xyzw")
    ).as_matrix() @ np.diag(components(node["m_LocalScale"], "xyz"))
    matrix[:3, 3] = components(node["m_LocalPosition"], "xyz")
    parent = node["m_Father"]["m_PathID"]
    return world(nodes[parent]) @ matrix if parent else matrix


def name(node):
    return names[node["m_GameObject"]["m_PathID"]]


def weapon_frame(node):
    return (
        node
        if name(node) == "weapon"
        else weapon_frame(nodes[node["m_Father"]["m_PathID"]])
    )


targets = {
    "trigger": "trigger_LOD0",
    "selector": "selector_LOD0",
    "release": "release_LOD0",
    "bolt_catch": "bolt_catch_LOD0",
}
target_matrices = {}
for key, label in targets.items():
    matrices = []
    for node in nodes.values():
        if name(node) != label:
            continue
        try:
            frame = weapon_frame(node)
        except KeyError:
            continue
        matrices.append(np.linalg.inv(world(node)) @ world(frame))
    assert matrices, label
    reference = matrices[0]
    assert all(np.allclose(m, reference, atol=2e-4) for m in matrices), label
    target_matrices[key] = reference.tolist()

data = {
    "scale": 0.12,
    "magazineForward": 0.030,
    "upperForward": 0.0086,
    "lowerOrigin": [0, 3.09, 0.012],
    "nodes": target_matrices,
}
(root / "assembly_alignment.json").write_text(
    json.dumps(data, indent=2), encoding="utf-8"
)
