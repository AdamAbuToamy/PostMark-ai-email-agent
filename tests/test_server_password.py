import importlib.util
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('server_password',
    Path(__file__).resolve().parents[1] / 'scripts/server_password.py')
passwords = importlib.util.module_from_spec(spec)
spec.loader.exec_module(passwords)


class ServerPasswordTests(unittest.TestCase):
    def test_invalid_or_mismatched_phrase_preserves_existing_password(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'admin-password'
            path.write_text('existing-secret')
            for value, confirmation in (('short', 'short'), ('long memorable phrase of words', 'different')):
                with self.assertRaises(ValueError):
                    passwords.set_password(path, value, confirmation)
                self.assertEqual(path.read_text(), 'existing-secret')

    def test_memorable_phrase_is_saved_without_partial_file_or_temp_files(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'admin-password'
            path.write_text('existing-secret')
            value = 'a memorable phrase with several words'
            passwords.set_password(path, value, value)
            self.assertEqual(path.read_text(), value + '\n')
            self.assertEqual(list(path.parent.iterdir()), [path])
