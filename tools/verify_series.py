#!/usr/bin/env python3
"""Replay the pinned patches in a temporary directory, without a device or SDK."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BASE = '56b4ec4368e3cdfc2131592796d379806f52b82d'


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def verify(directory, entries):
    for name, digest in entries.items():
        f = directory / name
        require(f.resolve().is_relative_to(directory.resolve()), 'Invalid path: ' + name)
        require(hashlib.sha256(f.read_bytes()).hexdigest() == digest, 'SHA-256 mismatch: ' + name)


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument('upstream', type=Path, help='local hackios-raphael Git checkout')
    upstream = args.parse_args().upstream.resolve()
    manifest = json.loads((ROOT / 'evidence/p1/patch-series.json').read_bytes())
    require(manifest['base'] == BASE, 'Unexpected upstream revision')
    patches = ROOT / 'p1/patches'
    names = sorted(manifest['patches'])
    require(names == sorted(p.name for p in patches.glob('*.patch')), 'Patch list mismatch')
    verify(patches, manifest['patches'])
    for key in ('loader_includes', 'kernel_includes'):
        verify(ROOT / 'p1/src', manifest[key])
    objects = subprocess.check_output(
        ['git', '-C', upstream, 'ls-tree', '-r', '-z', BASE, '--', *manifest['patched_files']])
    modes = {row.split(b'\t', 1)[1].decode(): row.split(b' ', 1)[0]
             for row in objects.split(b'\0') if row}
    with tempfile.TemporaryDirectory(prefix='k20-replay-') as tmp:
        work = Path(tmp).resolve()
        touched = set()
        for i, name in enumerate(names, 1):
            require(name.startswith(f'{i:03d}-'), 'Out of sequence: ' + name)
            patch = patches / name
            members = re.findall(r'^\+\+\+ b/([^\s]+)', patch.read_text(encoding='utf-8'), re.M)
            require(members, 'Missing targets: ' + name)
            for target in members:
                f = work / target
                require(f.resolve().is_relative_to(work) and target in manifest['patched_files'],
                        'Unexpected path: ' + target)
                if target in touched:
                    continue
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(subprocess.check_output(
                    ['git', '-C', upstream, 'show', BASE + ':' + target]))
                if modes[target] == b'100755':
                    f.chmod(0o700)
                touched.add(target)
            subprocess.run(['git', 'apply', '--whitespace=nowarn', patch], cwd=work, check=True)
        require(touched == set(manifest['patched_files']), 'Target list mismatch')
        verify(work, manifest['patched_files'])
    print(f"OK: {len(names)} patches, {len(touched)} targets, "
          f"{len(manifest['loader_includes'])} loader and "
          f"{len(manifest['kernel_includes'])} kernel includes")


if __name__ == '__main__':
    main()
