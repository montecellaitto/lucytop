import unittest
from unittest.mock import Mock,patch

import lucytop.ui.explorer as explorer
import lucytop.jobs.metrics as metrics
import lucytop.ui.overview as ui


class ProgramPins(unittest.TestCase):
    def test_live_bundle(self):
        ps="10 alice 2.5 1.0 /Applications/One.app/Contents/MacOS/One\n11 alice 0.5 2.0 /Applications/One.app/Contents/Helpers/Worker\n12 bob 99 12 /Other/One.app/Contents/MacOS/One"
        sockets="p11\ncWorker\nPTCP\nn*:8080\np12\ncOne\nPTCP\nn*:80"
        with patch.object(metrics,"command",side_effect=[ps,"11 0 helper",sockets]):
            rows=metrics.workloads()
        ids,values=ui.pin_summary("/Applications/One.app",rows,[("System jobs","0")])
        self.assertEqual(ids,{"10","11"})
        self.assertIn("CPU 3.0%  RAM 3.0%",values["resources"])
        self.assertEqual(values["access"],"alice · 1 jobs")
        self.assertEqual(values["network"],"TCP 8080")

    def test_exit_reuse_restart_and_partial_data(self):
        root="/bin/example"
        ids,values=ui.pin_summary(root,[("Processes","1"),("Program 10","/different/example")])
        self.assertFalse(ids)
        self.assertEqual(values["resources"],"No visible process")
        ids,values=ui.pin_summary(root,[("Processes","1"),("Program 42",root),("Sockets","denied")])
        self.assertEqual(ids,{"42"})
        self.assertIn("unavailable",values["network"])
        self.assertIn("partial",values["access"])
        self.assertIn("unavailable",ui.pin_summary(root,[])[1]["resources"])

    def test_mouse_and_keyboard(self):
        idx=explorer.Index()
        idx.processes("42 1 alice S 2 3 00:12 /bin/example")
        screen=Mock()
        screen.getmaxyx.return_value=(30,92)
        with patch.object(explorer,"build",return_value=idx):
            for key in ("F",("mouse",0,4,29)):
                result=explorer.explore(screen,lambda _:key,"pid:42",allow_pin=True)
                self.assertEqual(result,("pin","/bin/example"))
        idx.nodes["pid","42"]["Executable"]="example"
        self.assertIsNone(explorer.pin_path(idx,("pid","42")))
