#!/usr/bin/env python3
"""Read-only Android GPT bootstrap for the tested 512 GB Raphael layout."""
import argparse
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import re
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'p1/scripts'))
from snapshot import adb, adbtext, check, identity
from gpt import validate

BS = 4096
LUNS = ('sda', 'sdb', 'sdc', 'sdd', 'sde', 'sdf')
# SHA-256 of normalized names, LUN, index and LBA ranges only. No GUIDs or data.
LAYOUT = '5204914307f7396ae657cea26044d6c4814440d60e4f8d7672eddf8796ab7d4f'
REPORT = '66d520e329973a1a708c77f8fddda89a8515e7c379cdb8012e8797ef00096928'


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def geometry(lun, header):
    check(lun in LUNS and len(header) == BS and header[:8] == b'EFI PART', 'Invalid primary header')
    backup, first, last = struct.unpack_from('<QQQ', header, 32)
    slots, width = struct.unpack_from('<II', header, 80)
    blocks = backup + 1
    check(2 < first <= 64 and first < last < blocks < 2**32 and 2 <= blocks-last-1 <= 64,
          'Unsupported header bounds')
    check(0 < slots <= 128 and width == 128, 'Unsupported partition entries')
    return dict(lun=lun, bytes=blocks*BS, logical_block_bytes=BS, logical_blocks=blocks,
                first_usable_lba=first, last_usable_lba=last, gpt_slots=slots)


def parse(lun, head, tail):
    g = geometry(lun, head[BS:2*BS])
    entries = g['gpt_slots']
    g['entries'] = sum(head[i:i+16] != bytes(16) for i in range(2*BS, 2*BS+128*entries, 128))
    rows = validate(head, tail, g)
    check(all(re.fullmatch('[A-Za-z0-9_.-]+', row[1]) for row in rows), 'Invalid partition name')
    g.update(protective_mbr=True, primary_gpt=True, backup_gpt=True, copies_crc_valid_and_equal=True)
    return g, rows


def read_lun(lun):
    base = '/sys/class/block/' + lun
    check(int(adbtext('cat ' + base + '/queue/logical_block_size')) == BS, 'Unexpected block size')
    size = int(adbtext('cat ' + base + '/size')) * 512

    def read(start, count):
        check(0 <= start and 1 <= count <= 64 and (start+count)*BS <= size, 'Read out of range')
        cmd = f'dd if=/dev/block/{lun} bs={BS} skip={start} count={count} 2>/dev/null'
        data = adb(cmd)
        check(len(data) == count*BS and adb(cmd) == data, 'Short or unstable read')
        return data

    header = read(1, 1)
    g = geometry(lun, header)
    check(g['bytes'] == size, 'LUN size mismatch')
    first, end = g['first_usable_lba'], g['last_usable_lba']+1
    head = read(0, first)
    check(head[BS:2*BS] == header, 'Header changed')
    return parse(lun, head, read(end, g['logical_blocks']-end))


def normalize(tables):
    rows = [[g['lun'], i, name, x, y] for g, parts in tables for i, name, x, y in parts]
    check(digest(rows) == LAYOUT, 'Layout differs from tested 512 GB device. Stop here.')
    return rows


def alias(lun, index, name, x, y):
    node = lun + str(index)
    path = '/sys/class/block/' + node
    raw = adbtext('cat ' + path + '/start ' + path + '/size; readlink -f /dev/block/by-name/' + name)
    start, length, target = raw.splitlines()
    check(int(start)*512 == x*BS and int(length)*512 == (y-x+1)*BS, 'Kernel geometry mismatch')
    return target == '/dev/block/' + node


def reports(tables, lookup):
    normalize(tables)
    checks, data = [], []
    for g, parts in tables:
        matched = 0
        for i, name, x, y in parts:
            ok = lookup(g['lun'], i, name, x, y)
            matched += int(ok)
            data.append(dict(lun=g['lun'], index=str(i), partition_name=name, start_lba=str(x),
                             end_lba_inclusive=str(y), lba_count=str(y-x+1), logical_block_bytes=str(BS),
                             size_bytes=str((y-x+1)*BS), linux_node=g['lun']+str(i),
                             android_by_name_geometry_and_name='match' if ok else 'no by-name match'))
        checks.append(dict(g, android_named_entries_matching=matched))
    check(digest([checks, data]) == REPORT, 'Geometry or Android aliases differ. Stop here.')
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(data[0]), delimiter='\t', lineterminator='\n')
    writer.writeheader()
    writer.writerows(data)
    return {'android-gpt-checks.json': json.dumps(checks, indent=2)+'\n', 'android-gpt.tsv': buf.getvalue()}


def save(files):
    directory = ROOT / 'evidence'
    check(directory.resolve() == directory and directory.is_dir(), 'Unsafe evidence directory')
    for name, text in files.items():
        p = directory / name
        if os.path.lexists(p):
            check(not p.is_symlink() and p.is_file() and p.read_text() == text,
                  'Existing report differs. Use a fresh checkout.')
    for name, text in files.items():
        p = directory / name
        if not p.exists():
            with p.open('x') as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())
        check(p.read_text() == text, 'Report readback failed')


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    modes = p.add_mutually_exclusive_group(required=True)
    modes.add_argument('--android', action='store_true', help='check one rooted Android phone over USB')
    modes.add_argument('--backup', type=Path, help='offline check of saved GPT pairs, no ADB, no export')
    p.add_argument('--save', action='store_true', help='save two local reports only after live Android checks')
    args = p.parse_args()
    if args.backup:
        if args.save:
            p.error('Only a live check can produce Android reports')
        normalize([parse(lun, *((args.backup / f'{lun}-{side}.bin').read_bytes()
                                for side in ('head', 'tail'))) for lun in LUNS])
        print('Offline OK: 6 GPT pairs, 100 entries. Android aliases and phone not checked.')
        return
    target = identity()
    files = reports([read_lun(lun) for lun in LUNS], alias)
    check(identity() == target, 'Device changed')
    if args.save:
        save(files)
    print('Android GPT OK: 6 GPT pairs, 100 entries. No phone writes. Reports saved:', args.save)


if __name__ == '__main__':
    main()
