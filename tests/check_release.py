"""Exercise an extracted release against local GDOS samples. No game assets included."""
import argparse
import hashlib
import json
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile


parser = argparse.ArgumentParser()
for key in ('archive', 'doors', 'standard', 'sliding', 'mixed', 'dwemer'):
    parser.add_argument('--' + key, type=Path, required=True)
args = parser.parse_args()
root = Path(tempfile.mkdtemp(prefix='test-', dir=args.archive.resolve().parent.parent/'build'))
app = root/'release'
with ZipFile(args.archive) as z:
    assert z.testzip() is None
    assert len(z.namelist()) == len(set(z.namelist()))
    assert not any(n.lower().endswith(('.nif','.dds','.esp','.log','.pyc')) for n in z.namelist())
    z.extractall(app)
sys.path.insert(0, str(app/'app'))
from nif_io import Nif
from gdos_gate import GATE, verify_gate
from gdos_native import SETTINGS
from mo2_gate import discover_gate

physical = 'meshes/svrphysicaldoorsg110/' + GATE.replace('\\','/')
source = args.doors / physical
originals = [args.standard, args.sliding, source]
digest = lambda p: hashlib.sha256(p.read_bytes()).digest()
before = list(map(digest, originals))
dwemer = ['DwemerLargeDoor=1', 'DwemerLargeDoorLoad=1']


def run_gui(case, doors=args.doors, **choices):
    config = root/(case + '.json')
    result = root/(case + '-result.json')
    config.write_text(json.dumps(dict(choices, doors=doors, output=root/case,
                                      result=result), default=str), encoding='utf-8')
    subprocess.run([app/'SVR Visual Compatibility.exe', '--selftest', config],
                   check=True, timeout=90)
    state = json.loads(result.read_text(encoding='utf-8-sig'))
    assert state['exists'] and state['buttonEnabled'], state
    archive = Path(state['archive'])
    with ZipFile(archive) as z:
        assert z.testzip() is None
        assert z.namelist().count(SETTINGS.as_posix()) == 1
        settings = z.read(SETTINGS.as_posix()).decode().splitlines()
        rows = json.loads(z.read('reports/manifest.json'))
        assert all(r['status'] != 'unsupported_geometry' for r in rows)
        if case == 'dwemer':
            assert settings == ['[NativeGDOS]', *dwemer]
            assert physical not in z.namelist()
        else:
            row = next(r for r in rows if r['original'] == GATE)
            variant = 'sliding' if case in ('priority', 'fallback', 'sliding') else 'standard'
            assert row['gdos_gate'] == variant and row['gate_materials_verified']
            assert row['reachable_surfaces'] == 5 and row['physics_bytes_identical']
            assert row['original_donor_sha256'] == digest(getattr(args, variant)).hex()
            keys = dwemer if case in ('priority', 'fallback', 'mixed') else []
            assert settings == ['[NativeGDOS]', *keys, 'SolitudeGate=0']
            nif = Nif(z.read(physical))
            havok = lambda n: [(i,k,b) for i,(k,b) in enumerate(n.blocks) if k.startswith('bhk')]
            assert havok(nif) == havok(Nif(source.read_bytes())) != []
            if case in ('mixed', 'priority', 'fallback'):
                assert sum(n.endswith('.nif') for n in z.namelist()) == 49
            else:
                assert sum(n.endswith('.nif') for n in z.namelist()) == 1
    print('PASS', case, flush=True)
    return archive


def install_gate(folder, sample):
    dest = folder/'meshes'/GATE.replace('\\','/')
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(sample, dest)
    return dest


install_gate(root/'direct1', args.standard)
install_gate(root/'direct2', args.sliding)
standard = run_gui('standard', donor=root/'direct1')
run_gui('sliding', donor=root/'direct2'/'meshes')
run_gui('mixed', donor=args.mixed)
run_gui('dwemer', donor=args.dwemer)
mo = root/'MO2'
mods = mo/'mods'
doors = mods/'Doors'
shutil.copytree(args.doors, doors)
graphics = mods/'Graphics'
shutil.copytree(args.mixed, graphics/'meshes')
winner = install_gate(mods/'Renamed doors', args.sliding)
install_gate(mods/'Disabled', args.standard)
profile = mo/'profiles'/'Test VR'
profile.mkdir(parents=True)
(mo/'ModOrganizer.ini').write_text('[General]\nselected_profile=@ByteArray(Test VR)\n')
order = profile/'modlist.txt'
order.write_text('-Disabled\n+Renamed doors\n+Graphics\n+Doors\n', encoding='utf-8-sig')
assert discover_gate(doors, graphics/'meshes') == winner
run_gui('priority', doors=doors, donor=graphics)
(graphics/'meshes'/GATE.replace('\\','/')).unlink()
run_gui('fallback', doors=doors, donor=graphics)
override = install_gate(mo/'overwrite', args.standard)
assert discover_gate(doors, graphics/'meshes') == override
override.write_bytes(b'unknown mesh')
assert discover_gate(doors, graphics/'meshes') is None
override.unlink()
order.write_text('-Disabled\n-Renamed doors\n+Graphics\n+Doors\n')
assert discover_gate(doors, graphics/'meshes') is None
order.write_text('+Renamed doors\n-Doors\n')
assert discover_gate(doors, graphics/'meshes') is None
print('PASS overwrite, unrelated winner, disabled mods and inactive base')
with ZipFile(standard) as z:
    output = Nif(z.read(physical))
    donor = Nif(args.standard.read_bytes())
    pairs = [('SVR_Physical_17', 'SGateDoorLeft'), ('SVR_Physical_26', 'SGateDoorRight')]
    verify_gate(donor, output, pairs, 'standard')
    for kind, offset in [('BSShaderTextureSet', 12), ('BSLightingShaderProperty', 20),
                         ('BSTriShape', 132)]:
        block = next(b for k,b in reversed(output.blocks) if k == kind)
        block[offset] ^= 16
        try:
            verify_gate(donor, output, pairs, 'standard')
        except ValueError:
            pass
        else:
            raise AssertionError('Undetected mutation in ' + kind)
        block[offset] ^= 16
bad = root/'bad'
install_gate(root/'broken', args.standard).write_bytes(b'bad mesh')
result = subprocess.run([app/'runtime/python.exe', app/'app/gui_worker.py',
                         '--doors', args.doors, '--donor', root/'broken', '--output', bad],
                        timeout=30, capture_output=True)
assert result.returncode and b'No models were patched' in result.stderr
assert not bad.with_suffix('.zip').exists() and not (bad/SETTINGS).exists()
assert before == list(map(digest, originals))
print('PASS invalid gate, material/vertex mutations and input hashes')
print(root.name)
