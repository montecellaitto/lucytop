"""Sensor discovery for the F3 pane: macOS helper output, Linux /proc and /sys, lsof and ss parsing.
All fixtures are synthetic; nothing here depends on the machine running the tests."""
import os
import tempfile
import unittest
from unittest.mock import patch
import lucytop.jobs.connections as lc

MAC = {"devices":[
    {"kind":"microphone","id":7,"name":"Built-in Mic","running":True,"default":True},
    {"kind":"microphone","id":9,"name":"USB Headset","running":False,"default":False},
    {"kind":"speaker","id":8,"name":"Built-in Output","running":True,"default":True},
    {"kind":"camera","id":3,"name":"Front Camera","running":True,"default":False},
    {"kind":"camera","id":4,"name":"Spare Camera","running":False,"default":False}],
  "processes":[{"pid":11,"bundle":"com.example.call","input":True,"output":True,"devices":[]},
               {"pid":12,"bundle":"","input":False,"output":True,"devices":[8]}]}
NAMES = {11:"CallApp",12:"player"}


class SensorRows(unittest.TestCase):
    def test_every_discovered_device_is_listed_with_state_and_users(self):
        rows=lc.sensor_rows(MAC,NAMES)
        self.assertIn(("Microphone","Built-in Mic","In use","default · used by 1 app"),rows)
        self.assertIn(("Microphone","  CallApp (11)","In use","com.example.call"),rows)
        self.assertIn(("Microphone","USB Headset","Idle",""),rows)
        self.assertIn(("Speaker","Built-in Output","In use","default · used by 2 apps"),rows)
        self.assertIn(("Camera","Front Camera","In use","app not reported by the system"),rows)
        self.assertIn(("Camera","Spare Camera","Idle",""),rows)

    def test_user_rows_expose_their_pid(self):
        self.assertEqual(lc.row_pid(("Microphone","  CallApp (11)","In use","")),11)
        self.assertIsNone(lc.row_pid(("Microphone","Built-in Mic","In use","")))

    def test_summary_and_change_tracking(self):
        rows=lc.sensor_rows(MAC,NAMES)
        strip=dict((g,s) for g,s,_ in lc.summary(rows))
        self.assertEqual(strip["Microphone"],"1 in use")
        idle=lc.sensor_rows({"devices":[dict(MAC["devices"][1],running=True)],"processes":[]},{})
        changes=lc.track(lc.sensor_rows({"devices":[MAC["devices"][1]],"processes":[]},{}),idle,"12:00")
        self.assertEqual(changes,["12:00  Microphone  USB Headset  Idle → In use"])

    def test_unknown_platform_reports_nothing(self):
        self.assertIsNone(lc.sensors_probe("sunos5"))


class Linux(unittest.TestCase):
    def setUp(self):
        self.root=tempfile.mkdtemp()
        def write(path,text):
            full=os.path.join(self.root,path); os.makedirs(os.path.dirname(full),exist_ok=True)
            open(full,"w").write(text)
        write("proc/asound/card0/id","PCH\n")
        write("proc/asound/card0/pcm0c/info","card: 0\nid: ALC257 Analog\nname: ALC257 Analog\n")
        write("proc/asound/card0/pcm0c/sub0/status","state: RUNNING\nowner_pid   : 4321\n")
        write("proc/asound/card0/pcm0p/info","card: 0\nid: ALC257 Analog\nname: ALC257 Analog\n")
        write("proc/asound/card0/pcm0p/sub0/status","closed\n")
        write("sys/class/video4linux/video0/name","Integrated Camera\n")
        write("sys/class/video4linux/video0/index","0\n")
        write("sys/class/video4linux/video1/name","Integrated Camera\n")
        write("sys/class/video4linux/video1/index","1\n")
        os.makedirs(os.path.join(self.root,"proc/555/fd"))
        os.symlink("/dev/video0",os.path.join(self.root,"proc/555/fd/9"))

    def test_audio(self):
        devices,procs=lc.linux_audio(self.root)
        self.assertEqual([(d["kind"],d["name"],d["running"]) for d in devices],
                         [("microphone","PCH ALC257 Analog",True),("speaker","PCH ALC257 Analog",False)])
        self.assertEqual(procs,[{"pid":4321,"bundle":"","input":True,"output":False,"devices":["card0/pcm0c"]}])

    def test_cameras_skip_metadata_nodes_and_find_holder(self):
        devices,procs=lc.linux_cameras(self.root)
        self.assertEqual([(d["name"],d["running"]) for d in devices],[("Integrated Camera",True)])
        rows=lc.sensor_rows({"devices":devices,"processes":procs},{555:"zoom"})
        self.assertEqual(rows,[("Camera","Integrated Camera","In use","used by 1 app"),("Camera","  zoom (555)","In use","")])


LSOF_LISTEN = "p100\ncsshd\nn*:22\nn[::]:22\np200\ncdb\nn127.0.0.1:5432\np300\ncweb\nn192.168.1.5:8080\n"
SS_LISTEN = ('LISTEN 0 128 0.0.0.0:22 0.0.0.0:* users:(("sshd",pid=100,fd=3))\n'
             'LISTEN 0 128 127.0.0.1:5432 0.0.0.0:* users:(("postgres",pid=200,fd=5))\n'
             'LISTEN 0 128 [::]:8080 [::]:* users:(("web",pid=300,fd=7))\n')
SS_EST = 'ESTAB 0 0 192.168.1.5:5900 192.168.1.9:51234 users:(("x11vnc",pid=400,fd=4))\n'


class Network(unittest.TestCase):
    def test_lsof_listeners_exclude_loopback(self):
        rows=lc.listening_rows(lc.lsof_records(LSOF_LISTEN))
        self.assertEqual(rows,[("Listening","sshd (100)","Open","port 22 on all interfaces"),
                               ("Listening","web (300)","Open","port 8080 on 192.168.1.5")])

    def test_ss_listeners(self):
        rows=lc.listening_rows(lc.ss_records(SS_LISTEN))
        self.assertEqual([r[1] for r in rows],["sshd (100)","web (300)"])

    def test_no_listeners(self):
        self.assertEqual(lc.listening_rows([])[0][2],"Idle")

    def test_remote_screen_session(self):
        rows=lc.screen_rows(lc.ss_records(SS_EST))
        self.assertEqual(rows,[("Screen","x11vnc (400)","In use","VNC screen sharing from 192.168.1.9")])
        self.assertEqual(lc.screen_rows([])[0][2],"Idle")

    def test_falls_back_to_ss_without_lsof(self):
        with patch.object(lc.shutil,"which",lambda n:None if n=="lsof" else "/usr/bin/ss"), \
             patch.object(lc,"read",return_value=SS_LISTEN) as read:
            lc.tcp_sockets("LISTEN")
        read.assert_called_once_with("ss","-Htnp","state","listening")


if __name__=="__main__":
    unittest.main()
