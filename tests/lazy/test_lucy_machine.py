import os
import tempfile
import unittest
from unittest.mock import patch
import lucytop.lazy.machine as lazy_machine


class MachineTests(unittest.TestCase):
    def test_permission_denied_does_not_abort(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,HOME=tmp,PATH="/bin"), \
                patch.object(lazy_machine,"query",return_value="test"), \
                patch.object(lazy_machine,"children",side_effect=lambda directory, skipped:
                    [lazy_machine.Path("/bin/blocked"),lazy_machine.Path("/bin/ls")] if str(directory)=="/bin" else []), \
                patch.object(lazy_machine.Path,"is_file",side_effect=[PermissionError(13,"Permission denied"),True]):
            data=lazy_machine.build().read_text()
            self.assertIn("/bin/blocked  Permission denied",data)
            self.assertIn("/bin/ls",data)

    def test_atomic_refresh(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,HOME=tmp):
            with patch.object(lazy_machine,"snapshot",return_value="first"):
                path=lazy_machine.build()
            self.assertEqual(path.stat().st_mode & 0o077,0)
            with patch.object(lazy_machine,"snapshot",side_effect=OSError("failed")):
                with self.assertRaises(OSError):
                    lazy_machine.build()
            self.assertEqual(path.read_text(),"first")
            with patch.object(lazy_machine,"snapshot",return_value="new"):
                self.assertEqual(lazy_machine.build().read_text(),"new")
