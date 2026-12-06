"""Fit the two known single-panel GDOS replacements to SVR double doors."""

import math
import struct

from black_door_donor import geometry, name
from nif_io import children, clean_node, node_offsets, set_children


_LAYOUTS = {
    r'architecture\riften\riftendoor01.nif': (
        'RiftenDoor01', 'RiftenDoorL', 'RiftenDoorR', 0., -1,
        {'Door': '0a656a0e1f17e0fa687295f12c46b413d45c9c7e6d98bc7354a6316ce62d34b0',
         'Metal': 'fee50d57ea2e8a17e156ae33983dea6ee532ed3cb3b32bbd9f246cc47ad7fd80'},
    ),
    r'architecture\solitude\doors\shousedoor02.nif': (
        'SHouseDoor02', 'Door right05', 'Door LR 04', 2., 1,
        {'Cube.005': '31c452660530b298d75790a9b8afd08058d61a308f1a4baf36dacb095b61d745'},
    ),
}

# Full precision XYZ/bitangent X, half precision UV, then normal and tangent
# (three packed components plus one packed bitangent component each).
_VERTEX_DESCRIPTOR = 0x1B00000650407
_VERTEX_FORMAT = struct.Struct('<4f2e8B')
_EPSILON = 1e-5


def _transform(raw, point):
    offset = node_offsets(raw)['translation']
    translation = struct.unpack_from('<3f', raw, offset)
    rotation = struct.unpack_from('<9f', raw, offset + 12)
    scale = struct.unpack_from('<f', raw, offset + 48)[0]
    return tuple(
        scale * sum(rotation[3 * i + j] * point[j] for j in range(3))
        + translation[i] for i in range(3)
    )


def _split_shape(raw, geometry_data, world_x, seam):
    bounds, start, vertices, points, triangles, _, _ = geometry_data
    if struct.unpack_from('<Q', raw, bounds + 28)[0] != _VERTEX_DESCRIPTOR:
        raise ValueError('Unexpected GDOS vertex layout')
    distance = [world_x(point) - seam for point in points]
    new_vertices = list(vertices)
    intersections = {}

    def crossing(a, b):
        if abs(distance[a]) <= _EPSILON:
            return a
        if abs(distance[b]) <= _EPSILON:
            return b
        key = tuple(sorted((a, b)))
        if key not in intersections:
            a, b = key
            t = distance[a] / (distance[a] - distance[b])
            av = _VERTEX_FORMAT.unpack(vertices[a])
            bv = _VERTEX_FORMAT.unpack(vertices[b])
            values = [x + t * (y - x) for x, y in zip(av, bv)]
            intersections[key] = len(new_vertices)
            new_vertices.append(_VERTEX_FORMAT.pack(*values[:6], *map(round, values[6:])))
        return intersections[key]

    halves = []
    for sign in (-1, 1):
        faces = []
        for tri in triangles:
            if sign == 1 and all(abs(distance[v]) <= _EPSILON for v in tri):
                continue  # An existing coplanar face belongs to only one half.
            polygon = []
            for a, b in zip(tri, (tri[1], tri[2], tri[0])):
                inside_a = sign * distance[a] >= -_EPSILON
                inside_b = sign * distance[b] >= -_EPSILON
                if inside_a:
                    polygon.append(a)
                if inside_a != inside_b:
                    polygon.append(crossing(a, b))
            polygon = list(dict.fromkeys(polygon))
            faces.extend((polygon[0], a, b) for a, b in zip(polygon[1:], polygon[2:]))
        if not faces:
            raise ValueError('GDOS split would leave an empty leaf')
        used = sorted({v for face in faces for v in face})
        remap = {old: new for new, old in enumerate(used)}
        vertex_data = b''.join(new_vertices[i] for i in used)
        triangle_data = b''.join(struct.pack('<3H', *(remap[i] for i in face)) for face in faces)
        positions = [struct.unpack_from('<3f', new_vertices[i]) for i in used]
        if any(sign * (world_x(point) - seam) < -1e-3 for point in positions):
            raise ValueError('A GDOS leaf still crosses the collision seam')
        center = tuple((min(axis) + max(axis)) / 2 for axis in zip(*positions))
        result = bytearray(raw[:start])
        struct.pack_into('<4f', result, bounds, *center, max(math.dist(center, p) for p in positions))
        struct.pack_into('<HHI', result, bounds + 36, len(faces), len(used), len(vertex_data) + len(triangle_data))
        halves.append(result + vertex_data + triangle_data + b'\0\0\0\0')
    return halves


def prepare_gdos_double_door(nif, original, target, pairs):
    layout = _LAYOUTS.get(original)
    if layout is None:
        return False
    root_name, donor_name, missing_name, seam, missing_side, signatures = layout
    if any(kind.endswith('Node') and name(nif, raw) == missing_name for kind, raw in nif.blocks):
        return False  # Doors that already have both moving branches use the normal path.
    root_kind, root = nif.blocks[0]
    if root_kind != 'BSFadeNode' or name(nif, root) != root_name:
        return False
    root_children = children(root)
    sources = [i for i in root_children if i >= 0 and nif.blocks[i][0] == 'NiNode'
               and name(nif, nif.blocks[i][1]) == donor_name]
    if len(sources) != 1:
        return False
    branch = nif.blocks[sources[0]][1]
    shape_indices = children(branch)
    if len(shape_indices) != len(signatures) or any(
        i < 0 or nif.blocks[i][0] != 'BSTriShape' for i in shape_indices
    ):
        return False
    shapes = {name(nif, nif.blocks[i][1]): i for i in shape_indices}
    if shapes.keys() != signatures.keys():
        return False
    geometry_data = {key: geometry(nif.blocks[i][1]) for key, i in shapes.items()}
    if any(geometry_data[key][-1] != signature for key, signature in signatures.items()):
        return False

    # Confirm the target still uses the two SVR hinge branches, on the required sides.
    # Never render an unverified donor split onto a single or swapped collider.
    moving = {shadow: leaf for leaf, shadow in pairs}
    if set(moving) != {donor_name, missing_name}:
        raise ValueError('Unexpected GDOS target hinge mapping')
    target_root = target.blocks[0][1]
    for door_name, side in ((missing_name, missing_side), (donor_name, -missing_side)):
        matches = [target.blocks[i][1] for i in children(target_root) if i >= 0
                   and target.blocks[i][0] == 'NiNode'
                   and name(target, target.blocks[i][1]) == moving[door_name]]
        if len(matches) != 1 or side * (_transform(target_root, _transform(matches[0], (0., 0., 0.)))[0] - seam) < 40:
            raise ValueError('SVR hinge pivots do not match the GDOS split')

    new_children = []
    for key, index in shapes.items():
        raw = nif.blocks[index][1]
        def transformed_x(point):
            return _transform(root, _transform(branch, _transform(raw, point)))[0]
        x_origin = transformed_x((0., 0., 0.))
        x_axis = tuple(transformed_x(tuple(float(i == j) for j in range(3))) - x_origin
                       for i in range(3))

        def world_x(point):
            return x_origin + sum(a * b for a, b in zip(x_axis, point))

        lo = min(map(world_x, geometry_data[key][3]))
        hi = max(map(world_x, geometry_data[key][3]))
        if not (lo < seam - 40 and hi > seam + 40):
            raise ValueError('GDOS donor no longer spans the expected hinge seam')
        negative, positive = _split_shape(raw, geometry_data[key], world_x, seam)
        existing, added = (positive, negative) if missing_side == -1 else (negative, positive)
        nif.blocks[index] = ('BSTriShape', existing)
        struct.pack_into('<i', added, 0, nif.string(key + ' SVR second leaf'))
        new_children.append(nif.add('BSTriShape', added))
    sibling = clean_node(branch, nif.string(missing_name), -1, new_children)
    set_children(root, root_children + [nif.add('NiNode', sibling)])
    return True
