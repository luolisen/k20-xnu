"""Offline rejection tests. No ADB calls or real partition data."""
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
import raphael_layout as r


class LayoutChecks(unittest.TestCase):
    def test_header_bounds(self):
        for first, last in [(1, 95), (8, 102), (6, 6), (6, 31)]:
            header = bytearray(r.BS)
            header[:8] = b'EFI PART'
            struct.pack_into('<QQQ', header, 32, 99, first, last)
            struct.pack_into('<II', header, 80, 32, 128)
            with self.assertRaises(RuntimeError):
                r.geometry('sda', header)

    def test_mismatch_stops_before_alias_check(self):
        with self.assertRaisesRegex(RuntimeError, 'Layout differs'):
            r.reports([({'lun': 'sda'}, [(1, 'test', 6, 7)])], lambda *_: self.fail())

    def test_no_replacement(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(r, 'ROOT', Path(tmp).resolve()):
            d = r.ROOT / 'evidence'
            d.mkdir()
            files = {'android-gpt.tsv': 'original', 'android-gpt-checks.json': '[]'}
            r.save(files)
            r.save(files)
            with self.assertRaises(RuntimeError):
                r.save({'android-gpt.tsv': 'modified'})
            self.assertEqual((d / 'android-gpt.tsv').read_text(), 'original')
            (d / 'android-gpt.tsv').unlink()
            (d / 'android-gpt.tsv').symlink_to(d / 'android-gpt-checks.json')
            with self.assertRaises(RuntimeError):
                r.save(files)


if __name__ == '__main__':
    unittest.main()
