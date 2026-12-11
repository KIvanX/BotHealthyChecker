import errno
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.storage import load_users, save_users


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / 'users.json'
        self.before = {'1914011859': {'username': 'owner', 'bots': [{'username': 'example_bot'}]}}
        self.after = {'1914011859': {'username': 'owner', 'bots': []}}
        save_users(self.before, self.path)

    def test_save_keeps_previous_version(self):
        save_users(self.after, self.path)
        self.assertEqual(load_users(self.path), self.after)
        self.assertEqual(json.loads(self.path.with_suffix('.json.bak').read_bytes()), self.before)

    def test_sites_and_existing_bots_round_trip_together(self):
        subscriptions = load_users(self.path)
        subscriptions['1914011859']['sites'] = [
            {'id': 'site-id', 'url': 'https://example.com/health?deep=1', 'status': 'start', 'period': 10}
        ]
        save_users(subscriptions, self.path)
        self.assertEqual(load_users(self.path), subscriptions)

    def test_serialization_error_preserves_original(self):
        with self.assertRaises(TypeError):
            save_users({'owner': {'bots': [], 'bad': object()}}, self.path)
        self.assertEqual(load_users(self.path), self.before)

    def test_full_disk_preserves_original(self):
        with patch('core.storage.os.fsync', side_effect=OSError(errno.ENOSPC, 'disk full')):
            with self.assertRaises(OSError):
                save_users(self.after, self.path)
        self.assertEqual(load_users(self.path), self.before)
        self.assertEqual(list(self.path.parent.glob('*.tmp')), [])

    def test_failed_main_replace_preserves_original(self):
        import os
        replace = os.replace

        def fail_main(source, target):
            if target == self.path:
                raise OSError(errno.ENOSPC, 'disk full')
            return replace(source, target)

        with patch('core.storage.os.replace', side_effect=fail_main):
            with self.assertRaises(OSError):
                save_users(self.after, self.path)
        self.assertEqual(load_users(self.path), self.before)
        self.assertEqual(list(self.path.parent.glob('*.tmp')), [])

    def test_recovers_empty_file_and_preserves_evidence(self):
        save_users(self.after, self.path)
        self.path.write_bytes(b'')
        self.assertEqual(load_users(self.path), self.before)
        self.assertEqual(json.loads(self.path.read_bytes()), self.before)
        self.assertEqual(len(list(self.path.parent.glob('*.corrupt-*'))), 1)

    def test_recovers_missing_file(self):
        save_users(self.after, self.path)
        self.path.unlink()
        self.assertEqual(load_users(self.path), self.before)

    def test_invalid_primary_and_backup_fail_without_data_loss(self):
        self.path.write_bytes(b'broken')
        self.path.with_suffix('.json.bak').write_bytes(b'broken backup')
        with self.assertRaises(RuntimeError):
            load_users(self.path)
        self.assertEqual(self.path.read_bytes(), b'broken')
        with self.assertRaises(ValueError):
            save_users(self.after, self.path)

    def test_invalid_structure_recovers_backup(self):
        save_users(self.after, self.path)
        self.path.write_text('[]')
        self.assertEqual(load_users(self.path), self.before)


if __name__ == '__main__':
    unittest.main()
