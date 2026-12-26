#!/usr/bin/env python3
"""Prepare an isolated working tree from a local upstream clone, without device I/O."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from verify_series import BASE, ROOT, require, verify

sys.path.insert(0, str(ROOT / 'p1/scripts'))
from clean_kernel import install_includes

PROFILES = {'initial-a': 45, 'initial-b': 47, 'g7': 161, 'g8': 176, 'dev': 184}


def prepare(upstream, output, profile):
    upstream = upstream.resolve(strict=True)
    output = output.absolute()
    require(not os.path.lexists(output), 'Output must not exist')
    require(output.parent.is_dir(), 'Create the parent directory first')
    require(not output.resolve().is_relative_to(upstream), 'Keep output outside the upstream checkout')
    require(not output.resolve().is_relative_to(ROOT), 'Keep output outside the P1 repository')
    manifest = json.loads((ROOT / 'evidence/p1/patch-series.json').read_bytes())
    stop = PROFILES[profile]
    patches = sorted(manifest['patches'])
    require(BASE == manifest['base'] and len(patches) == PROFILES['dev'], 'Wrong series')
    verify(ROOT / 'p1/patches', manifest['patches'])
    for key in ('kernel_includes', 'loader_includes'):
        verify(ROOT / 'p1/src', manifest[key])
    with tempfile.TemporaryDirectory(dir=output.parent, prefix='.k20-') as tmp:
        work = Path(tmp).resolve() / 'src'
        subprocess.run(['git', 'clone', '-q', '--no-checkout', '--no-hardlinks', '--',
                        upstream, work], check=True)

        def git(*args):
            subprocess.run(['git', '-c', 'core.autocrlf=false', *args], cwd=work, check=True)

        git('checkout', '-q', '--detach', BASE)
        git('remote', 'remove', 'origin')
        for i, patch in enumerate(patches[:stop], 1):
            require(patch.startswith(f'{i:03d}-'), 'Invalid patch sequence')
            git('apply', '--whitespace=nowarn', ROOT / 'p1/patches' / patch)
        install_includes(work, stop)
        if profile == 'dev':
            verify(work, manifest['patched_files'])
            verify(work / 'kernel/bsd/dev', manifest['kernel_includes'])
            verify(work / 'xnuloader', manifest['loader_includes'])
        if profile == 'g8':
            # build-gl.sh applies this in its own directory. Preserve the original eagl.c.
            git('apply', '--check', ROOT / 'p1/overlays/eagl-refresh.patch')
        status = subprocess.check_output(['git', 'ls-files', '--modified', '--others', '-z'],
                                         cwd=work).split(b'\0')
        files = {os.fsdecode(n) for n in status if n}
        digest = hashlib.sha256()
        for name in sorted(files):
            f = work / name
            require(f.is_file() and not f.is_symlink(), 'Unexpected source type: ' + name)
            digest.update(name.encode() + b'\0' + hashlib.sha256(f.read_bytes()).digest())
        checks = json.loads((ROOT / 'tools/source-lock.json').read_bytes())
        require(digest.hexdigest() == checks[profile], f'Source mismatch: {digest.hexdigest()}')
        require(not os.path.lexists(output), 'Output already exists')
        work.rename(output)
    print(f'OK {profile}: {stop} patches, {len(files)} source changes, {digest.hexdigest()}')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('upstream', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--profile', required=True, choices=PROFILES)
    args = p.parse_args()
    prepare(args.upstream, args.output, args.profile)


if __name__ == '__main__':
    main()
