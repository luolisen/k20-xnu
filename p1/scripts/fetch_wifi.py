#!/usr/bin/env python3
"""Fetch only the archives pinned by the board tree. Resume and verify every input."""
from concurrent.futures import ThreadPoolExecutor
import hashlib, runpy, subprocess, sys
from pathlib import Path

def get(item):
    name, (filename,url,expected) = item
    target = cache / filename
    partial = target.with_suffix(target.suffix + '.partial')
    def digest(p):
        with p.open('rb') as f:
            return hashlib.file_digest(f, 'sha256').hexdigest()
    if target.exists():
        if digest(target) != expected:
            raise RuntimeError(f"Cache checksum mismatch: {filename}")
    else:
        for attempt in range(2):
            if not partial.exists() or digest(partial) != expected:
                rc = subprocess.call(['curl','-fsSL','--connect-timeout','25','--retry','4','-C','-',url,'-o',str(partial)])
                if rc and rc not in (33, 36): raise RuntimeError(f"{name} curl {rc}")
            if partial.exists() and digest(partial) == expected:
                partial.replace(target)
                break
            if partial.exists(): partial.rename(partial.with_suffix('.rejected'))
        else: raise RuntimeError(f"{name} checksum mismatch")
    print(name, target.stat().st_size, expected, flush=True)

if __name__ == '__main__':
    board = runpy.run_path(str(Path(sys.argv[1])/'tools/mk-ath10k.py'))
    cache = board['CACHE']
    cache.mkdir(exist_ok=True, parents=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(get, board['SOURCES'].items()))
