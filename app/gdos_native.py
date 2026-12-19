"""GDOS meshes that should retain their own Skyrim animation and collision."""
from pathlib import Path
import struct

from black_door_donor import name
from nif_io import children, node_offsets

_MECHANISMS = {
    r'dungeons\dwemer\door\dwemerlargedoor01.nif': ('DwemerLargeDoor01', 'DwemerLargeDoor'),
    r'dungeons\dwemer\door\dwemerlargedoorload01.nif': ('DwemerLargeDoorLoad01', 'DwemerLargeDoorLoad'),
}

NATIVE_ONLY_PATHS = (
    r'dungeons\imperial\door\impwooddoorcaveload01.nif',
    r'arthmoor\opencitiesskyrim\architecture\markarth\ocsmrkdoorfrontgate.nif',
    r'arthmoor\opencitiesskyrim\architecture\riften\ocriftengate01new.nif',
    r'arthmoor\opencitiesskyrim\architecture\solitude\ocssoldoorfrontgate.nif',
    r'arthmoor\opencitiesskyrim\architecture\whiterun\ocswhiterunmaingatenew.nif',
    r'arthmoor\opencitiesskyrim\architecture\windhelm\ocswhdoorfrontgate.nif',
)

SETTINGS = Path('SKSE/Plugins/SVRPhysicalDoors.GDOS.ini')


def mechanism_key(nif, original):
    profile = _MECHANISMS.get(original)
    if profile is None:
        return None
    expected_root, key = profile
    kind, raw = nif.blocks[0]
    if kind != 'BSFadeNode' or name(nif, raw) != expected_root:
        return None
    manager = struct.unpack_from('<i', raw, node_offsets(raw)['controller'])[0]
    if manager <= 0 or nif.blocks[manager][0] != 'NiControllerManager':
        return None
    nodes = {name(nif, nif.blocks[index][1]) for index in children(raw)
             if index >= 0 and nif.blocks[index][0] == 'NiNode'}
    required = {'NodeDoor', 'NodeFrame', 'NodeLeverFront'}
    required.update(f'NodeGear{i}' for i in range(1, 7))
    return key if required <= nodes else None


def write_settings(output, keys, physical_gate=False):
    if not keys and not physical_gate:
        return
    destination = output / SETTINGS
    destination.parent.mkdir(parents=True, exist_ok=True)
    settings = ''.join(f'{key}=1\n' for key in sorted(keys))
    if physical_gate:
        # Doors 0.1.50 auto-selects native GDOS even when a patch is installed.
        settings += 'SolitudeGate=0\n'
    destination.write_text('[NativeGDOS]\n' + settings, encoding='ascii')


def record_native_paths(rows, donor_root):
    for path in NATIVE_ONLY_PATHS:
        if (donor_root / path.replace('\\', '/')).is_file():
            rows.append({
                'kind': 'doors',
                'original': path,
                'status': 'native_external_path',
                'result': 'No matching SVR model. Existing game/mod record still owns this path.',
            })
