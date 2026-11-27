import json
from collections import defaultdict
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

ROOT = Path(__file__).parent
OUT = ROOT / "Unity/Assets/Input"
alignment = json.loads((ROOT / "assembly_alignment.json").read_text())
scale = alignment["scale"]
origins = {
    "upper": (0, -0.42 + alignment["upperForward"] / scale, -0.185),
    "barrel": (0, -0.603333, 0),
    "gas_block": (0, -2.4, 0),
    "magazine": (0, -0.523431 + alignment["magazineForward"] / scale, -0.0937),
    "bolt": (0, -0.371, -0.02),
}
parts = {
    "upper": ["Upper Receiver", "Ejection Port Cover"],
    "barrel": ["Barrel and Gas Tube", "Fixed Muzzle Device"],
    "gas_block": ["Gas Block", "Upper Receiver"],
    "bolt": ["Bolt"],
    "magazine": ["Beowulf Magazine", "Magazine Follower"],
}

# The original lower and its animated controls are in one mesh.
with bpy.data.libraries.load(
    "D:/Downloads/AA .50 Beowulf/FINAL_AA_50_beowulf_3.6.blend", link=False
) as (_, target):
    target.objects = ["aa_50_beowulf"]
lower = target.objects[0]
bpy.context.scene.collection.objects.link(lower)
bpy.context.view_layer.update()
groups = {group.index: group.name for group in lower.vertex_groups}
control_groups = {
    "trigger": "TRIGGER",
    "selector": "SELECTOR",
    "release": "MAG_RELEASE",
    "bolt_catch": "BOLT_RELEASE",
}
parents = list(range(len(lower.data.vertices)))


def root(index):
    while parents[index] != index:
        index = parents[index]
    return index


for edge in lower.data.edges:
    a, b = edge.vertices
    parents[root(a)] = root(b)
assist_root = root(14795)
assist_vertices = {v.index for v in lower.data.vertices if root(v.index) == assist_root}
assert len(assist_vertices) == 421

body_roots = {
    root(index) for index in (7315, 20454, 12909, 20514, 20533, 20629, 20698, 20781)
}
lower_vertices = defaultdict(set)
for vert in lower.data.vertices:
    if root(vert.index) in body_roots:
        lower_vertices["lower"].add(vert.index)
    for key, group in control_groups.items():
        if any(
            groups[weight.group] == group and weight.weight > 0
            for weight in vert.groups
        ):
            lower_vertices[key].add(vert.index)


def geometry(key, objects, origin, matrix=None, selected=None):
    vertices, normals, uvs = [], [], []
    surfaces = {}
    for obj in objects:
        mesh = obj.data
        normal_matrix = obj.matrix_world.to_3x3().inverted().transposed()
        mesh.calc_loop_triangles()
        for tri in mesh.loop_triangles:
            selection = assist_vertices if key == "upper" and obj == lower else selected
            if selection is not None and not all(i in selection for i in tri.vertices):
                continue
            if obj.name == "Upper Receiver":
                front_fragment = all(
                    (obj.matrix_world @ mesh.vertices[i].co).y < -2
                    for i in tri.vertices
                )
                if front_fragment != (key == "gas_block"):
                    continue
            mat = obj.material_slots[tri.material_index].material.name.removesuffix(
                ".001"
            )
            indices = surfaces.setdefault(mat, [])
            for li in reversed(tri.loops):
                v = obj.matrix_world @ mesh.vertices[mesh.loops[li].vertex_index].co
                n = (normal_matrix @ mesh.corner_normals[li].vector).normalized()
                point = (
                    Vector((-(v.x - origin[0]), v.y - origin[1], v.z - origin[2]))
                    * scale
                )
                normal = Vector((-n.x, n.y, n.z))
                if matrix is not None:
                    point = matrix @ point
                    normal = (matrix.to_3x3() @ normal).normalized()
                indices.append(len(vertices) // 3)
                vertices.extend(point)
                normals.extend(normal)
                uvs.extend(mesh.uv_layers.active.data[li].uv)
    assert surfaces, key
    data = dict(
        vertices=vertices,
        normals=normals,
        uvs=uvs,
        surfaces=[
            dict(material=mat, indices=indices) for mat, indices in surfaces.items()
        ],
    )
    (OUT / (key + ".json")).write_text(json.dumps(data))
    print(key, len(vertices) // 3, list(surfaces))


for key, names in parts.items():
    objects = [bpy.data.objects[name] for name in names]
    if key == "upper":
        objects.append(lower)
    geometry(key, objects, origins[key])
for key, selected in lower_vertices.items():
    matrix = Matrix(alignment["nodes"][key]) if key in control_groups else None
    geometry(key, [lower], alignment["lowerOrigin"], matrix, selected)
