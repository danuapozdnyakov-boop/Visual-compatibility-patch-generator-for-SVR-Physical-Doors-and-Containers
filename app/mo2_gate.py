"""Find the winning loose GDOS gate without editing MO2 or guessing mod names."""
from configparser import ConfigParser, Error
import os
from pathlib import Path
import re
import struct

from gdos_gate import GATE, identify_gate
from nif_io import Nif


def _value(text):
    text = text.strip().strip('"')
    if text.startswith('@ByteArray(') and text.endswith(')'):
        text = text[11:-1]
        text = re.sub(rb'\\x([a-fA-F0-9]{1,2})', lambda m: bytes([int(m[1], 16)]),
                      text.encode('utf-8')).decode('utf-8')
    return text.replace('\\\\', '\\')


def _local_name(name):
    return name not in ('', '.', '..') and not any(c in name for c in '\\/:\0')


def _profile(ini, doors):
    config = ConfigParser(interpolation=None, strict=False, delimiters=('=',))
    config.read_string(ini.read_text(encoding='utf-8-sig'))
    general = config['General']
    selected = _value(general.get('selected_profile', ''))
    if not _local_name(selected):
        return None
    settings = config['Settings'] if config.has_section('Settings') else {}

    def folder(key, default, base):
        value = _value(settings.get(key) or general.get(key) or default)
        path = Path(value.replace('%BASE_DIR%', str(base)))
        # A generator never needs to probe a network share from an INI.
        if str(path).startswith('\\\\'):
            raise ValueError('Non-local MO2 path')
        return (base / path).resolve()

    base = folder('base_directory', '.', ini.parent)
    if folder('mod_directory', 'mods', base) != doors.parent:
        return None
    modlist = folder('profiles_directory', 'profiles', base)/selected/'modlist.txt'
    # MO2 persists the highest left-pane priority first.
    enabled = [doors.parent / line[1:] for line in modlist.read_text(encoding='utf-8-sig').splitlines()
               if line.startswith('+') and _local_name(line[1:])]
    if doors not in enabled:
        return None
    return [folder('overwrite_directory', 'overwrite', base), *enabled]


def _active_roots(doors):
    local = doors.parent.parent/'ModOrganizer.ini'
    if local.is_file():
        return _profile(local, doors)
    if not os.environ.get('LOCALAPPDATA'):
        return None
    instances = Path(os.environ['LOCALAPPDATA'])/'ModOrganizer'
    matches = []
    for ini in instances.glob('*/ModOrganizer.ini'):
        try:
            profile = _profile(ini, doors)
        except (Error, OSError, KeyError, ValueError):
            continue
        if profile:
            matches.append(profile)
    return matches[0] if len(matches) == 1 else None


def discover_gate(doors, donor):
    """Keep direct graphics input unless a verified GDOS file wins above it."""
    relative = Path(GATE.replace('\\', '/'))
    direct = donor / relative
    try:
        roots = _active_roots(doors.resolve())
        if not roots:
            return None
        if direct.is_file() and donor.parent not in roots:
            return None
        for root in roots:
            path = root/'meshes'/relative
            if not path.is_file():
                continue
            # Never fall through an unrelated or unreadable winner to a lower mod.
            if path == direct:
                return None
            if identify_gate(Nif(path.read_bytes())):
                return path
            return None
    except (Error, OSError, KeyError, ValueError, AssertionError, IndexError, struct.error):
        return None
    return None
