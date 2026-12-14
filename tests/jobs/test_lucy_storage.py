import time
import unittest
from unittest.mock import patch
import lucytop.jobs.storage as disks
import lucytop.ui.overview as ui
import lucytop.plane.store as lucy_store

class StorageTests(unittest.TestCase):
    def test_disk_rates_and_reset(self):
        values={("disk0","a"):(0,0,0,0,0,0),("disk4","b"):(10,0,0,0,0,0)}
        after={("disk0","a"):(2**20,2**21,3,2,1,0),("disk4","b"):(0,0,0,0,0,0)}
        with patch("lucytop.jobs.metrics.optional",return_value=""),patch.object(disks,"counters",side_effect=[values,after]),patch("time.sleep"),patch("time.monotonic",side_effect=[10,11]):
            self.assertEqual(disks.activity(),[("I/O disk0","1.00 · 2.00 · 5 · 1")])

    def test_storage_views(self):
        rows=[("Disk used",70.0),("Data","304.0 used · 132.4 free · 460.4 GiB total"),
              ("Bundle /Applications/Example.app","987.6"),("SMART","Unavailable"),
              ("Docker Images","3GB · 2GB · 1 · 3"),("I/O disk0","0.50 · 1.20 · 8 · 0")]
        summary=dict(disks.summary(rows))
        self.assertEqual(summary["Data SMART"],"Unavailable")
        self.assertEqual(summary["Read"],"0.50 MiB/s")
        self.assertEqual(summary["Docker images"],"2.8 GiB")   # B34: one unit style (3 GB decimal)
        self.assertEqual(summary["Free"],"132.4 GiB")
        for width in (32,80,120):
            lines=disks.display(rows,width)
            self.assertTrue(all(len(v)<=width for _,v in lines))
            self.assertIn("Example"," ".join(v for _,v in lines))
        job=lambda:rows
        reading=lucy_store.Reading("job",list(rows),time.time(),time.time()+9,None,"collector")
        with patch.dict(ui.GROUPS,{"storage":(job,)}),patch("lucytop.plane.readers.fetch",return_value={job:reading}),patch("builtins.print") as output:
            ui.snapshot("storage")
            self.assertIn("CAPACITY",str(output.call_args_list))
