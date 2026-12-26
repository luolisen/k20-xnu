#!/usr/bin/env python3
"""Plan or launch first installation with this Mac's own verified package pair."""
import argparse
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def package_id(value):
    if not re.fullmatch('[0-9]{8}T[0-9]{6}Z', value):
        raise argparse.ArgumentTypeError('Expected an ID printed by store_package.py')
    return value


def run(*args):
    subprocess.run([sys.executable, '-B', *args], cwd=ROOT, check=True)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('package_a', type=package_id)
    p.add_argument('package_b', type=package_id)
    p.add_argument('--install', action='store_true', help='replace Android boot and userdata after confirmation')
    args = p.parse_args(argv)
    pair = [args.package_a, args.package_b]
    if pair[0] == pair[1]:
        p.error('Two distinct packages required')
    if args.install and not sys.stdin.isatty():
        p.error('An interactive terminal is required for installation')
    script = 'p1/scripts/store_manage.py'
    # Reuse the original checks for package lineage, device binding, rehearsal and read-only recovery.
    run(script, 'plan', *pair)
    if not args.install:
        print('Plan only. No phone accessed.')
        return
    run('tools/raphael_layout.py', '--android')
    run('-c', 'import sys;sys.path.insert(0,"p1/scripts");import ram;ram.android_preflight()')
    print('首次安装将替换 Android boot 和 userdata，清除 Android 用户数据。')
    print('只连接已经独立备份、完成恢复演练的目标手机。A 为初装包，B 为后续升级验证包。')
    phrase = 'ERASE AND INSTALL ' + pair[0]
    if input(f'确认才输入 {phrase}\n> ') != phrase:
        raise SystemExit('Cancelled before installation')
    run(script, 'install', *pair)


if __name__ == '__main__':
    main()
