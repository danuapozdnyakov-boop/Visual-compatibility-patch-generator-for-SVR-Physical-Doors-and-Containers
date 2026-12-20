"""Build 0.4.6 from the pinned 0.4.4 runtime/helper and current GUI and app sources."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parent
EXE = 'SVR Visual Compatibility.exe'
VERSION = '0.4.6'


def build(previous):
    hashes = ROOT / 'RELEASE-HASHES.json'
    releases = json.loads(hashes.read_text(encoding='utf-8-sig'))
    if sha256(previous.read_bytes()).hexdigest() != releases['0.4.4']['sha256']:
        raise ValueError('Expected the original 0.4.4 Beta release ZIP')
    (ROOT / 'out').mkdir(exist_ok=True)
    (ROOT / 'build').mkdir(exist_ok=True)
    exe = ROOT / 'build' / EXE
    subprocess.run(['C:/Windows/Microsoft.NET/Framework64/v4.0.30319/csc.exe',
                    '/nologo', '/target:winexe', '/platform:x64', '/optimize+', '/utf8output',
                    '/reference:System.Windows.Forms.dll', '/reference:System.Drawing.dll',
                    '/reference:System.Web.Extensions.dll', '/out:' + str(exe),
                    str(ROOT / 'gui/Wizard.cs')], check=True)
    archive = ROOT / 'out' / f'SVR-Visual-Compatibility-Generator-{VERSION}-beta.zip'
    changes = (ROOT / 'CHANGES-0.4.6.txt').read_text(encoding='utf-8')
    ru = (ROOT / 'gate-ru.txt').read_text(encoding='utf-8')
    files = {EXE: exe, 'source/Wizard.cs': ROOT / 'gui/Wizard.cs',
             'CHANGES-0.4.6.txt': ROOT / 'CHANGES-0.4.6.txt'}
    for path in (ROOT / 'app').iterdir():
        if path.suffix in ('.py', '.json'):
            files['app/' + path.name] = path
    with ZipFile(previous) as old, ZipFile(archive, 'w', ZIP_DEFLATED) as new:
        for item in old.namelist():
            if item in files:
                continue
            data = old.read(item)
            if item == 'README.txt':
                _, body = data.decode('cp1252').split('\n', 1)
                body = body.replace('A zero-model result is treated as a failure.',
                                    'A settings-only result is valid for GDOS Dwemer mechanisms.')
                data = ('SVR Visual Compatibility Generator 0.4.6 Beta - Windows x64\n\n'
                        + changes + '\n' + body).encode('utf-8')
            elif item == 'ПРОЧТИ.txt':
                _, body = data.decode('utf-8-sig').split('\n', 1)
                data = ('SVR Visual Compatibility Generator 0.4.6 Beta\n\n'
                        + ru + '\n' + body).encode('utf-8-sig')
            new.writestr(item, data)
        for item, path in files.items():
            new.write(path, item)
    with ZipFile(archive) as z:
        if z.testzip() or len(set(z.namelist())) != len(z.namelist()):
            raise ValueError('ZIP validation failed')
        binaries = {n: sha256(z.read(n)).hexdigest() for n in z.namelist()
                    if n.lower().endswith(('.exe', '.pyd', '.dll'))}
        for n, digest in releases['0.4.4']['binaries'].items():
            if n != EXE and binaries[n] != digest:
                raise ValueError('Unexpected binary change in ' + n)
    releases[VERSION] = dict(archive=archive.name, size=archive.stat().st_size,
                             sha256=sha256(archive.read_bytes()).hexdigest(), binaries=binaries)
    hashes.write_text(json.dumps(releases, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(archive.name, releases[VERSION]['sha256'])


if __name__ == '__main__':
    build(Path(sys.argv[1]))
