"""Manual diagnostics never authenticate interactively, invoke AI or print mail."""
import importlib.util,io,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from contextlib import redirect_stdout

class ReadonlySmokeTests(unittest.TestCase):
    def script(self):
        spec=importlib.util.spec_from_file_location('readonly_smoke',Path(__file__).resolve().parents[1]/'scripts/gmail_readonly_smoke.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module
    def test_bounded_account_read_has_no_private_output(self):
        module=self.script();reader=Mock();reader.list_recent.return_value=[Mock()]
        output=io.StringIO()
        with patch.object(module,'build_reader',return_value=reader) as factory,redirect_stdout(output):module.main(['--account','personal','--limit','2'])
        factory.assert_called_once_with('personal');reader.list_recent.assert_called_once_with('personal',limit=2)
        self.assertEqual(output.getvalue(),'Read-only check: 1 messages returned. No AI or Gmail changes.\n')
    def test_invalid_scope_or_unbounded_read_fails_before_authentication(self):
        module=self.script()
        with patch.object(module,'build_reader') as factory,patch('sys.stderr',new=io.StringIO()):
            for args in [['--account','other'],['--account','personal','--limit','1000']]:
                with self.assertRaises(SystemExit):module.main(args)
        factory.assert_not_called()
