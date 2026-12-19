"""Verify the two GDOS Solitude gate layouts before selecting SVR physics."""
import math
import struct

from black_door_donor import name
from gdos_double_doors import _transform
from nif_io import children, node_offsets

GATE = r'architecture\solitude\doors\sgatedoor.nif'
LEFT = 'SGateDoorLeft'
RIGHT = 'SGateDoorRight'
VARIANTS = {'DoorL.001': 'standard', 'DoorL.002': 'sliding'}
COMMON = {'MetalL.001', 'MetalR.001', 'DoorR.001', 'Wolf.001'}


def identify_gate(nif):
    kind, root = nif.blocks[0]
    if kind != 'BSFadeNode' or name(nif, root) != 'SGateDoor':
        return None
    labels = {name(nif, b) for k, b in nif.blocks if k == 'BSTriShape'}
    for panel, variant in VARIANTS.items():
        if labels == COMMON | {panel}:
            return variant
    return None


def _block(nif, index, expected):
    if not 0 <= index < len(nif.blocks) or nif.blocks[index][0] != expected:
        raise ValueError(f'Invalid gate reference to {expected} at {index}')
    return nif.blocks[index][1]


def _material(nif, shape, bounds):
    shader_id = struct.unpack_from('<i', shape, bounds + 20)[0]
    shader = _block(nif, shader_id, 'BSLightingShaderProperty')
    offset = 40 + 4 * struct.unpack_from('<I', shader, 8)[0]
    textures = _block(nif, struct.unpack_from('<i', shader, offset)[0], 'BSShaderTextureSet')
    # Cloning changes block and string indices. Compare the actual material
    # name, flags, UV scale/offset, parameters and every texture slot.
    return (name(nif, shader[4:]), shader[:4], shader[8:offset], shader[offset+4:], textures)


def _surfaces(nif, branches):
    root = nif.blocks[0][1]
    result = {}
    seen = set()
    for index in children(root):
        if index < 0 or nif.blocks[index][0] != 'NiNode':
            continue
        node = nif.blocks[index][1]
        branch = name(nif, node)
        if branch not in branches:
            continue
        if branch in seen:
            raise ValueError(f'Duplicate gate branch {branch}')
        seen.add(branch)
        for child in children(node):
            shape = _block(nif, child, 'BSTriShape')
            label = name(nif, shape)
            if label in result or label not in branches[branch]:
                raise ValueError(f'Unexpected surface {label} on {branch}')
            bounds = node_offsets(shape)['collision'] + 4
            # Vertex descriptor, vertex/UV/tangent data and triangles are
            # contiguous after the bounds and block references in SSE.
            mesh = shape[bounds+28:]
            basis = []
            for point in ((0,0,0), (1,0,0), (0,1,0), (0,0,1)):
                for transform in (shape, node, root):
                    point = _transform(transform, point)
                basis.append(point)
            result[label] = mesh, _material(nif, shape, bounds), basis
    if set(result) != set().union(*branches.values()):
        raise ValueError('Missing GDOS gate surface or moving branch')
    return result


def verify_gate(donor, output, pairs, variant):
    panel = next(key for key, value in VARIANTS.items() if value == variant)
    branches = {LEFT: {panel, 'MetalL.001'}, RIGHT: {'DoorR.001', 'MetalR.001', 'Wolf.001'}}
    if len(pairs) != 2 or {shadow for _, shadow in pairs} != set(branches):
        raise ValueError('Unknown Solitude gate leaf mapping')
    original = _surfaces(donor, branches)
    patched = _surfaces(output, {leaf: branches[shadow] for leaf, shadow in pairs})
    for label, (mesh, material, basis) in original.items():
        new_mesh, new_material, new_basis = patched[label]
        if mesh != new_mesh or material != new_material:
            raise ValueError(f'Gate geometry, UV or material mismatch on {label}')
        if not all(math.dist(a, b) < 0.0001 for a, b in zip(basis, new_basis)):
            raise ValueError(f'Gate transform mismatch on {label}')
