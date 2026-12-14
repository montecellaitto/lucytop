import re
import unittest
import pytest
from unittest.mock import patch
import lucytop.jobs.connections as lc

PORTS = {"en0":"Wi-Fi","en4":"Ethernet Adapter (en4)","en1":"Thunderbolt 1"}
IFCONFIG = """en0: flags=8863<UP,RUNNING> mtu 1500
    inet 10.0.0.5 netmask 0xffffff00 broadcast 10.0.0.255
    status: active
en4: flags=8863<UP,RUNNING> mtu 1500
    ether f2:29:0f:09:72:dc
    inet 192.168.1.20 netmask 0xffffff00 broadcast 192.168.1.255
    status: active
en1: flags=8863<UP> mtu 1500
    status: inactive
utun4: flags=8051<UP,POINTOPOINT> mtu 1380
    inet 10.8.0.2 --> 10.8.0.2 netmask 0xffffffff
utun5: flags=8051<UP,POINTOPOINT> mtu 1280
    inet 100.73.213.117 --> 100.73.213.117 netmask 0xffffffff"""
SUMMARY = """<dictionary> {
  IPv4 : <array> {
    0 : <dictionary> {
      Addresses : <array> {
        0 : 10.0.0.5
      }
      Router : 10.0.0.1
    }
  }
  LinkStatusActive : TRUE
  SSID : <redacted>
  Security : WPA2 Personal
}"""
HIDUTIL = """Services:
VendorID ProductID LocationID UsagePage Usage RegistryID  Transport Class   Product        UserClass Built-In
0x0      0x0       0x6f       1         6     0x1         FIFO      Driver  Ignored        (null)    1

Devices:
VendorID ProductID LocationID UsagePage Usage RegistryID  Transport  Class   Product                            UserClass Built-In
0x0      0x0       0x6f       1         6     0x100000c98 FIFO       Device  Apple Internal Keyboard / Trackpad (null)    1
0x0      0x0       0x6f       1         2     0x100000cbf FIFO       Device  Apple Internal Keyboard / Trackpad (null)    1
0x46d    0xb34     0x0        1         2     0x100000d00 Bluetooth  Device  MX Master 3S                       (null)    0
0x46d    0xb34     0x0        65280     1     0x100000d01 Bluetooth  Device  MX Master 3S                       (null)    0
"""
LSOF = """p100
cfirefox
PTCP
n10.0.0.5:5000->1.2.3.4:443
n10.0.0.5:5001->1.2.3.4:443
n127.0.0.1:5002->127.0.0.1:9000
p200
canalyticsd
PTCP
n10.0.0.5:5003->17.1.1.1:443
p300
cworker
PUDP
n*:5353
n10.0.0.5:6000->[2001:db8::1]:4318
"""


class ConnectionTests(unittest.TestCase):
    def test_wifi_states(self):
        rows=lc.wifi_rows(PORTS,"Wi-Fi Power (en0): On",SUMMARY)
        self.assertEqual(rows[0][2],"Connected")
        self.assertIn("10.0.0.5",rows[0][3])
        self.assertIn("router 10.0.0.1",rows[0][3])
        self.assertIn("Location Services",rows[0][3])
        self.assertEqual(lc.wifi_rows(PORTS,"Wi-Fi Power (en0): Off","")[0][2],"Off")
        self.assertEqual(lc.wifi_rows(PORTS,"On","LinkStatusActive : FALSE")[0][2],"Disconnected")
        self.assertEqual(lc.wifi_rows({"en4":"Ethernet"},"On",SUMMARY),[])

    def test_wired_and_vpn(self):
        wired={r[1]:r for r in lc.wired_rows(PORTS,IFCONFIG)}
        self.assertEqual(wired["Ethernet Adapter (en4)"][2],"Connected")
        self.assertIn("192.168.1.20/24",wired["Ethernet Adapter (en4)"][3])
        self.assertEqual(wired["Thunderbolt 1 (en1)"][2],"Inactive")
        self.assertNotIn("en0",str(wired))
        nc=('* (Connected)      AAAA VPN (com.wireguard.macos) "Office"   [VPN:com.wireguard.macos]\n'
            '* (Disconnected)   BBBB VPN (io.tailscale.ipn.macsys) "Tailscale"  [VPN:io.tailscale.ipn.macsys]\n'
            '  (Disconnected)   CCCC PPP --> L2TP          "Legacy"  [PPP/L2TP]')
        vpn={r[1]:r for r in lc.vpn_rows(nc,IFCONFIG)}
        self.assertEqual(vpn["Office"][2],"Connected")
        self.assertEqual(vpn["Legacy"][2],"Disconnected")
        self.assertNotIn("Tailscale",vpn)  # reported in its own group
        self.assertEqual(vpn["utun4"][2],"Active")
        self.assertNotIn("utun5",vpn)  # Tailscale's CGNAT address

    def test_tailscale(self):
        self.assertEqual(lc.tailscale_rows(None),[])
        status={"BackendState":"Running","TailscaleIPs":["100.1.1.1"],"CurrentTailnet":{"Name":"example.org"},
                "Self":{},"Peer":{"a":{"HostName":"nas","Online":True,"CurAddr":"1.2.3.4:41641","TailscaleIPs":["100.2.2.2"],"OS":"linux"},
                                  "b":{"HostName":"phone","Online":False,"Relay":"iad","ExitNode":True}}}
        rows=lc.tailscale_rows(status)
        self.assertEqual(rows[0][:3],("Tailscale","example.org","Running"))
        self.assertIn("1/2 peers online",rows[0][3])
        self.assertIn("exit node phone",rows[0][3])
        self.assertEqual([r[2] for r in rows[1:]],["Online","Offline"])
        self.assertIn("direct",rows[1][3])
        self.assertEqual(lc.tailscale_rows({"BackendState":"Stopped"})[0][2],"Stopped")

    def test_bluetooth_input_displays_audio(self):
        bt=lc.bluetooth_rows([{"controller_properties":{"controller_state":"attrib_on"},
                               "device_connected":[{"AirPods":{"device_minorType":"Headphones","device_batteryLevelLeft":"80%"}}],
                               "device_not_connected":[{"Phone":{"device_minorType":"Mobile Phone"}}]}])
        self.assertEqual([r[2] for r in bt],["On","Connected","Paired"])
        self.assertIn("L 80%",bt[1][3])
        hid={r[1]:r[3] for r in lc.input_rows(HIDUTIL)}
        self.assertEqual(set(hid),{"Apple Internal Keyboard / Trackpad","MX Master 3S"})
        self.assertIn("Keyboard, Mouse / trackpad",hid["Apple Internal Keyboard / Trackpad"])
        self.assertIn("Bluetooth",hid["MX Master 3S"])
        shown=lc.display_rows([{"_name":"M4","spdisplays_ndrvs":[{"_name":"LG","_spdisplays_resolution":"2560 x 1440",
                               "spdisplays_connection_type":"spdisplays_displayport","spdisplays_main":"spdisplays_no"}]}])
        self.assertEqual(shown[0][:3],("Displays","LG","Connected"))
        self.assertIn("displayport",shown[0][3])
        audio=lc.audio_rows([{"_items":[{"_name":"Zoom","coreaudio_device_transport":"coreaudio_device_type_virtual"},
                                         {"_name":"Speakers","coreaudio_default_audio_output_device":"spaudio_yes"}]}])
        self.assertEqual([r[1] for r in audio],["Speakers","Zoom"])
        self.assertEqual(lc.thunderbolt_rows([{"receptacle_1_tag":{"current_speed_key":"Up to 40 Gb/s"}}])[0][2],"Idle")

    def test_outbound_and_telemetry(self):
        conns=lc.outbound(LSOF)
        self.assertEqual(conns["100"],["firefox",[("1.2.3.4","443","TCP")]])  # loopback and duplicate dropped
        self.assertEqual(conns["300"][1],[("2001:db8::1","4318","UDP")])
        self.assertEqual(lc.nettop_bytes(",bytes_in,bytes_out,\nfirefox.100,10,2048,\nCodex (Aperitif.300,5,7,"),
                         {"100":(10,2048),"300":(5,7)})
        names={"1.2.3.4":"telemetry.example.com","17.1.1.1":"17.1.1.1","2001:db8::1":"collector.local"}
        rows=lc.traffic_rows(conns,names,{"100":(0,4096),"200":(0,10)},{"100":(0,2048)},2)
        flagged={r[1]:r for r in rows if r[0]=="Telemetry"}
        self.assertEqual(flagged["firefox (100) → telemetry.example.com"][2],"Reporting")
        self.assertIn("analyticsd (200) → 17.1.1.1",flagged)
        self.assertIn("OTLP HTTP",flagged["worker (300) → collector.local"][3])
        outbound=[r for r in rows if r[0]=="Outbound"]
        self.assertEqual(outbound[0][1:3],("firefox (100)","Sending"))
        self.assertIn("↑ 1.0 KB/s",outbound[0][3])
        quiet=lc.traffic_rows({"1":["safari",[("8.8.8.8","443","TCP")]]},{"8.8.8.8":"dns.google"},{})
        self.assertEqual(quiet[0][1:3],("None recognized","Idle"))
        self.assertEqual(lc.program("2.1.345","/Users/a/.local/bin/claude"),"claude 2.1.345")
        self.assertEqual(lc.program("Spotify","/x"),"Spotify")

    def test_collect_reports_failing_probe(self):
        def broken(*args,**kw):
            raise RuntimeError("Permission denied")
        with patch.object(lc,"read",broken),patch.object(lc,"tailscale_cli",return_value=None),patch("lucytop.jobs.metrics.optional",return_value=""):
            rows=lc.collect({})
        errors={r[0] for r in rows if r[2]=="Error"}
        self.assertTrue({"Wi-Fi","Outbound","Bluetooth","Input"}<=errors)
        self.assertNotIn("Tailscale",errors)

    def test_changes_and_layout(self):
        before=[("Wi-Fi","en0","Connected",""),("Bluetooth","AirPods","Paired",""),("Outbound","x (1)","Open","")]
        after=[("Wi-Fi","en0","Disconnected",""),("Bluetooth","AirPods","Connected",""),("Telemetry","a → b","Open",""),("Outbound","y (2)","Sending","")]
        events=lc.track(before,after,"10:00:00")
        self.assertIn("10:00:00  Wi-Fi  en0  Connected → Disconnected",events)
        self.assertIn("10:00:00  Telemetry  a → b  appeared (Open)",events)
        self.assertFalse(any("Outbound" in e for e in events))
        self.assertEqual(lc.track(None,after,"x"),[])
        for width in (20,40,90):
            out=lc.lines(after+[("Bluetooth","Phone","Paired","")],events,width)
            self.assertTrue(all(len(t)<=width for _,t in out))
            self.assertTrue(any("+ 1 paired" in t for _,t in out))
            self.assertTrue(any(t.startswith("── RECENT CHANGES") for _,t in out))
        strip=" ".join(t for k,t in lc.lines(after,[],200) if k=="strip")
        self.assertIn("● Wi-Fi Disconnected",strip)
        self.assertIn("Outbound 1 apps, 1 sending",strip)

    def test_rates_are_live_between_samples(self):
        conns={"1":["curl",[("1.2.3.4","443","TCP")]]}
        first=lc.traffic_rows(conns,{},{"1":(0,0)})
        self.assertEqual([r[2] for r in first if r[0]=="Outbound"],["Open"])
        down=lc.traffic_rows(conns,{},{"1":(4096,0)},{"1":(0,0)},2)
        self.assertEqual([r for r in down if r[0]=="Outbound"][0][2],"Receiving")
        self.assertIn("↓ 2.0 KB/s",[r for r in down if r[0]=="Outbound"][0][3])
        many={"1":["app",[(f"10.0.0.{i}","443","TCP") for i in range(1,8)]]}
        detail=[r for r in lc.traffic_rows(many,{},{}) if r[0]=="Outbound"][0][3]
        self.assertIn("10.0.0.7:443",detail)  # every peer kept, folded only when drawn

    def test_collect_reuses_slow_probes(self):
        calls=[]
        def profile(kind):
            calls.append(kind)
            return []
        with patch.object(lc,"read",return_value=""),patch.object(lc,"profile",profile),\
             patch.object(lc,"tailscale_cli",return_value=None),patch("lucytop.jobs.metrics.optional",return_value=""):
            state={}
            lc.collect(state)
            count=len(calls)
            lc.collect(state)
            self.assertEqual(len(calls),count)  # cached between fast samples
            state["force"]=True
            lc.collect(state)
            self.assertEqual(len(calls),2*count)

    def test_layout_click_targets(self):
        rows=[("Wi-Fi","en0","Connected","net"),("Bluetooth","Phone","Paired",""),
              ("Outbound","app (1)","Open"," · ".join(f"host{i}.example.com:443" for i in range(30))),
              ("Probe","Collection","Error","boom")]
        out=lc.layout(rows,[],60)
        self.assertIn(("group","Probe"),[t for *_,t in out])  # groups outside GROUPS still render
        strip=[t for k,_,t in out if k=="strip"][0]
        x0,_,group=strip[1][0]
        self.assertEqual(lc.hit(strip,x0),("jump",group))
        self.assertEqual(lc.hit(("group","Wi-Fi"),3),("toggle","Wi-Fi"))
        self.assertEqual(lc.hit([t for *_,t in out if t and t[0]=="more"][0],0),("show","Bluetooth"))
        key=("Outbound","app (1)")
        folded=sum(t==("row",key) for *_,t in out)
        opened=sum(t==("row",key) for *_,t in lc.layout(rows,[],60,expanded={key}))
        self.assertEqual(folded,3)
        self.assertGreater(opened,folded)
        closed=lc.layout(rows,[],60,collapsed={"Outbound"})
        self.assertNotIn(("row",key),[t for *_,t in closed])
        self.assertTrue(any("▸ OUTBOUND" in text for _,text,_ in closed))
        text,spans=lc.bar([("a","A show all"),("r","R refresh")],80)
        self.assertEqual([k for *_,k in spans],["a","r"])
        self.assertEqual(text[spans[1][0]:spans[1][1]],"[R refresh]")

    def test_details_and_actions(self):
        lsof="p9\ncapp\nf8\ntIPv4\nPTCP\nn10.0.0.5:5000->1.2.3.4:443\nTST=ESTABLISHED\nf9\ntIPv4\nPUDP\nn*:5353\n"
        self.assertEqual(lc.sockets(lsof),[("TCP","10.0.0.5:5000","1.2.3.4:443","ESTABLISHED"),("UDP","*:5353","","")])
        app=("Outbound","app (9)","Open","1 peer")
        self.assertEqual(lc.row_pid(app),9)
        self.assertEqual(lc.row_pid(("Telemetry","app (9) → x","Open","")),9)
        self.assertIsNone(lc.row_pid(("Wi-Fi","en0","Connected","")))
        def fake(*args):
            return {"ps":"1 me 01:00 0.5 2048 /Applications/App","lsof":lsof}.get(args[0],"")
        with patch("lucytop.jobs.metrics.optional",fake):
            found=dict(lc.details(app))
        self.assertEqual(found["Executable"],"/Applications/App")
        self.assertEqual(found["Sockets"],"2")
        self.assertEqual([k for k,*_ in lc.actions(app)],["t","k","c"])
        self.assertEqual([k for k,*_ in lc.actions(("Wi-Fi","en0","Off",""))],["w","c"])
        self.assertIn("Turn Wi-Fi on",[l for _,l,_ in lc.actions(("Wi-Fi","en0","Off",""))])
        self.assertEqual([k for k,*_ in lc.actions(("VPN","Office","Connected",""))],["v","c"])
        self.assertEqual([k for k,*_ in lc.actions(("VPN","utun4","Active",""))],["c"])
        self.assertTrue(all(len(l)<=40 for l in lc.detail_lines([("Executable","/x/"*30)],40)))

    def test_colour_accents(self):
        text="claude · ↑ 2.0 KB/s · ↓ 1.0 KB/s · 10.0.0.5 · ESTABLISHED · L 15% · host matches “sentry”"
        kinds={text[x:x+n]:k for x,n,k in lc.accents(text)}
        self.assertEqual(kinds["↑ 2.0 KB/s"],"up")
        self.assertEqual(kinds["↓ 1.0 KB/s"],"down")
        self.assertEqual(kinds["10.0.0.5"],"address")
        self.assertEqual(kinds["ESTABLISHED"],"good")
        self.assertEqual(kinds["L 15%"],"bad")
        self.assertEqual(kinds["host matches “sentry”"],"telemetry")
        spans=sorted((x,x+n) for x,n,_ in lc.accents(text))
        self.assertTrue(all(a[1]<=b[0] for a,b in zip(spans,spans[1:])))


class StoreBackedTests(unittest.TestCase):
    """Task 10: connections is collected once by the collector; the pane and snapshots read the store."""
    ROWS=[("Wi-Fi","en0","On","home · 10.0.0.5"),("Tailscale","  peer","Online","100.1.1.1"),("Outbound","app (9)","Open","1 peer")]

    def setUp(self):
        import os,tempfile
        import lucytop.plane.store as store
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for p in (patch.dict(os.environ,HOME=tmp.name),patch.object(store,"local_host",lambda:"connhost")):
            p.start()
            self.addCleanup(p.stop)

    def test_connections_job_rows_and_records(self):
        import lucytop.jobs.metrics as lucy_metrics,lucytop.plane.store as store
        with patch.object(lc,"collect",return_value=list(self.ROWS)):
            out=lc.connections()
        self.assertIsInstance(out,store.Records)
        self.assertEqual(list(out),[("Wi-Fi · en0","On"),("Tailscale · peer","Online"),("Outbound · apps","1-4 apps")])
        self.assertEqual(out.records,[list(r) for r in self.ROWS])
        self.assertEqual(lucy_metrics.JOBS[lc.connections],lc.CONF["refresh"]["interval"])
        self.assertIn("connections",__import__("lucytop.plane.collector",fromlist=["_"]).default_jobs())
        rows,extra=store.encode(out)
        back=store.decode(rows,extra)
        self.assertEqual([tuple(r) for r in back.records],self.ROWS)

    def test_connections_job_keeps_rate_state(self):
        counters=iter([{"9":(0,0)},{"9":(4096,0)}])
        conns={"9":["app",[("1.2.3.4","443","TCP")]]}
        lc._STATE.clear()
        self.addCleanup(lc._STATE.clear)
        with patch.object(lc,"read",return_value=""),patch.object(lc,"profile",return_value=[]),\
             patch.object(lc,"tailscale_cli",return_value=None),patch("lucytop.jobs.metrics.optional",return_value=""),\
             patch.object(lc,"outbound",return_value=conns),patch.object(lc,"nettop_bytes",lambda text:next(counters)),\
             patch.object(lc,"resolve",return_value={}),patch.object(lc,"sensors_probe",return_value=[]):
            first=dict(lc.connections())
            second=lc.connections()
        self.assertEqual(first["Outbound · apps"],"1-4 apps")
        self.assertEqual(next(r for r in second.records if r[0]=="Outbound")[2],"Receiving")
        self.assertIn("↓",next(r for r in second.records if r[0]=="Outbound")[3])

    def test_tailscale_cli_mode_without_terminal(self):
        # The macOS app binary acts as a CLI only when TERM is set; the login-service collector has none.
        import os
        seen=[]
        def fake(*args,timeout=5,env=None,**kw):
            seen.append(dict(os.environ,**(env or {})).get("TERM"))
            return '{"BackendState":"Stopped"}'
        env={k:v for k,v in os.environ.items() if k!="TERM"}
        with patch.dict(os.environ,env,clear=True),patch("lucytop.jobs.metrics.command",fake):
            out=lc.tailscale_status("/x/Tailscale")
        self.assertEqual(out["BackendState"],"Stopped")
        self.assertTrue(seen and seen[0])

    def test_churn_writes_no_history(self):
        # Two readings differing only in outbound rates, states and pids: no new history or change rows.
        import lucytop.plane.store as store
        base=[("Wi-Fi","en0","Connected","home"),("Listening","rapportd (2138)","Open","port 1"),
              ("Telemetry","agent (40) → metrics.example.com","Open","TCP 443"),("Microphone","  zoom (77)","In use","")]
        one=base+[("Outbound","app (9)","Open","1 peer"),("Outbound","claude 2.1 (10)","Sending","↑ 2 KB/s")]
        two=[("Wi-Fi","en0","Connected","home"),("Listening","rapportd (2201)","Open","port 2"),
             ("Telemetry","agent (41) → metrics.example.com","Reporting","TCP 443 · ↑ 1 KB/s"),("Microphone","  zoom (78)","In use",""),
             ("Outbound","claude 2.1 (11)","Receiving","↓ 3 KB/s"),("Outbound","app (12)","Sending","↑ 1 KB/s"),("Outbound","app (13)","Open","")]
        with store.connect() as db:
            for found in (one,two):
                with patch.object(lc,"collect",return_value=found):
                    store.write(db,"connhost","connections",lc.connections(),3,kind="state")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM history WHERE job='connections'").fetchone()[0],1)
            first=db.execute("SELECT COUNT(*) FROM changes WHERE job='connections'").fetchone()[0]
        self.assertEqual(first,0)  # the first reading is a silent baseline, the churn adds nothing
        labels=[l for l,_ in lc.summary_rows(two)]
        self.assertFalse(any(re.search(r"\(\d+\)",l) for l in labels),labels)
        self.assertIn("Telemetry · agent → metrics.example.com",labels)

    def test_stale_note_steady_state(self):
        class Fake:
            jobs={lc.connections:3}
            def __init__(s,age): s.a=age
            def age(s,job): return s.a
        self.assertEqual(lc.stale_note(Fake(9),gap=8),"")       # a normal run: 3 s cadence plus ~5 s of probing
        self.assertIn("old",lc.stale_note(Fake(40),gap=8))
        self.assertIn("old",lc.stale_note(Fake(20)))             # no gap seen yet: stale_factor x interval

    def test_wifi_failed_probe_counts_as_changed(self):
        calls=[]
        def fake_read(*args,**kw):
            calls.append(args)
            return ""
        turn=next(run for key,_,run in lc.actions(("Wi-Fi","en0","Connected","home")) if key=="w")
        with patch.object(lc,"read",fake_read),patch("lucytop.jobs.metrics.optional",return_value=""):
            self.assertEqual(turn(),lc.CHANGED)
        self.assertFalse(any("-setairportpower" in a for a in calls))

    def test_kill_rechecks_command(self):
        killed=[]
        stop=next(run for key,_,run in lc.actions(("Outbound","claude 2.1 (4242)","Open","")) if key=="t")
        with patch("lucytop.jobs.metrics.optional",return_value="/usr/sbin/sshd"),patch.object(lc.os,"kill",lambda *a:killed.append(a)):
            self.assertEqual(stop(),lc.CHANGED)   # pid reused by another program
        with patch("lucytop.jobs.metrics.optional",return_value="/Users/x/.local/share/claude/versions/2.1"),patch.object(lc.os,"kill",lambda *a:killed.append(a)):
            self.assertEqual(stop(),"Sent SIGTERM to 4242: asked to quit")
        self.assertEqual(len(killed),1)
        # The word must match the program's basename, not a parent folder ("app" vs /Applications/...).
        stop=next(run for key,_,run in lc.actions(("Listening","app (4243)","Open","")) if key=="k")
        with patch("lucytop.jobs.metrics.optional",return_value="/Applications/Other.app/Contents/MacOS/Other"),patch.object(lc.os,"kill",lambda *a:killed.append(a)):
            self.assertEqual(stop(),lc.CHANGED)
        # lsof truncates command names: a prefix of the basename still matches.
        stop=next(run for key,_,run in lc.actions(("Outbound","Google (4244)","Open","")) if key=="k")
        with patch("lucytop.jobs.metrics.optional",return_value="/Applications/G.app/Contents/MacOS/Google Chrome Helper"),patch.object(lc.os,"kill",lambda *a:killed.append(a)):
            self.assertEqual(stop(),"Sent SIGKILL to 4244: killed")
        self.assertEqual(len(killed),2)

    def _seed(self,rows=None):
        import lucytop.plane.store as store
        from lucytop.plane.store import Records
        rows=rows or self.ROWS
        with store.connect() as db:
            store.write(db,"connhost","connections",Records([(f"{g} · {n.strip()}",s) for g,n,s,_ in rows],[list(r) for r in rows]),3,kind="state")

    class Screen:
        def __init__(s): s.text=[]
        def erase(s): pass
        def getmaxyx(s): return (30,100)
        def addnstr(s,y,x,t,n,*a): s.text.append(t)
        def chgat(s,*a): pass
        def refresh(s): pass
        def timeout(s,ms): pass
        def keypad(s,on): pass

    class Stop(Exception):
        pass

    def drive(self,until,keys=()):
        import time,lucytop.plane.readers as lucy_plane
        screen=self.Screen()
        queue=list(keys)
        deadline=time.monotonic()+5
        def read(scr):
            if until(scr) or time.monotonic()>deadline:
                if queue:
                    return queue.pop(0)
                raise self.Stop
            time.sleep(.02)
            return None
        with patch.object(lc.curses,"has_colors",return_value=False),patch.object(lc.curses,"curs_set",create=True),\
             patch.object(lc.os,"write"),patch.object(lucy_plane,"_spawn_check",return_value="spawned"):
            with self.assertRaises(self.Stop):
                lc.view(screen,read)
        return screen

    def _confirm(self,answer,done):
        """Select Wi-Fi en0, open it, press w, answer; return once done(screen text) or 5 s."""
        import time,lucytop.plane.readers as lucy_plane
        screen=self.Screen()
        script=["j","\n","w",answer]
        deadline=time.monotonic()+5
        def read(scr):
            if time.monotonic()>deadline or not script and done(scr.text[-80:]):
                raise self.Stop
            if script and any("en0" in t for t in scr.text[-80:]):
                return script.pop(0)
            time.sleep(.02)
            return None
        def optional(*args,**kw):
            return "Wi-Fi Power (en0): On" if "-getairportpower" in args else ""
        with patch.object(lc.curses,"has_colors",return_value=False),patch.object(lc.curses,"curs_set",create=True),\
             patch.object(lc.os,"write"),patch.object(lucy_plane,"_spawn_check",return_value="spawned"),\
             patch.object(lc,"read",lambda *a,**k:""),patch("lucytop.jobs.metrics.optional",optional):
            with self.assertRaises(self.Stop):
                lc.view(screen,read)

    def test_connections_confirmed_action_journaled(self):
        import json,lucytop.plane.journal as lucy_journal,lucytop.plane.store as store
        self._seed()
        self._confirm("y",lambda text:any("✓" in t for t in text))
        self.assertEqual(lucy_journal.flush(2),0)
        with store.connect() as db:
            rows=db.execute("SELECT kind,text,refs FROM journal WHERE source='dashboard'").fetchall()
        self.assertEqual([(r["kind"],r["text"]) for r in rows],[("action","Connections: Turn Wi-Fi off — en0 → ✓ Wi-Fi turned off")])
        self.assertEqual(json.loads(rows[0]["refs"]),{"target":{"group":"Wi-Fi","name":"en0"}})
        lucy_journal.reset()
        self._confirm("n",lambda text:any("Cancelled" in t for t in text))
        self.assertEqual(lucy_journal.flush(2),0)
        with store.connect() as db:
            texts=[r[0] for r in db.execute("SELECT text FROM journal WHERE source='dashboard' ORDER BY id")]
        self.assertEqual(texts[1:],["Connections: Turn Wi-Fi off — en0 cancelled"])

    def test_view_reads_store_not_collect(self):
        self._seed()
        with patch.object(lc,"collect",side_effect=AssertionError("the view must not collect")):
            screen=self.drive(lambda scr:any("en0" in t for t in scr.text))
        self.assertTrue(any("en0" in t for t in screen.text))
        self.assertFalse(any("Collection" in t and "Error" in t for t in screen.text))

    def _open_blocked(self,initial):
        """Open the view while the store read and the collector never answer (B6): returns (seconds to the first
        paint, its text). The open must paint at once from what it holds, never waiting on a re-check."""
        import threading,time,lucytop.plane.readers as lucy_plane
        gate=threading.Event()
        def stuck(*a,**k):
            gate.wait(10)
            raise AssertionError("the open path must not collect")
        screen,first=self.Screen(),[]
        refresh=screen.refresh
        def read(scr):
            raise self.Stop
        def painted(s=screen):
            first.append((time.perf_counter(),list(s.text)))
        screen.refresh=painted
        try:
            with patch.object(lc.curses,"has_colors",return_value=False),patch.object(lc.curses,"curs_set",create=True),\
                 patch.object(lc.os,"write"),patch.object(lucy_plane,"_spawn_check",return_value="spawned"),\
                 patch.object(lucy_plane.StoreSamples,"_cycle",stuck),patch.object(lucy_plane.StoreSamples,"_want",stuck),\
                 patch.object(lc,"collect",stuck):
                t0=time.perf_counter()
                with self.assertRaises(self.Stop):
                    lc.view(screen,read,initial=initial)
        finally:
            gate.set()
        return first[0][0]-t0,first[0][1]

    def test_open_paints_held_reading_at_once_with_refreshing_mark(self):
        from lucytop.plane.store import Records
        rows=Records([(f"{g} · {n.strip()}",s) for g,n,s,_ in self.ROWS],[list(r) for r in self.ROWS])
        _,text=self._open_blocked((rows,1.0))
        self.assertTrue(any("en0" in t for t in text))                  # the stored rows, on the first paint
        self.assertTrue(any("refreshing…" in t for t in text))          # marked as being refreshed
        self.assertFalse(any("Sampling" in t for t in text))

    def test_open_without_reading_never_waits(self):
        _,text=self._open_blocked(None)
        self.assertTrue(any("refreshing…" in t for t in text))
        self.assertTrue(any("Sampling connections" in t for t in text))

    @pytest.mark.slow
    @pytest.mark.serial
    def test_open_to_first_paint_within_150ms(self):
        from lucytop.plane.store import Records
        rows=Records([(f"{g} · {n.strip()}",s) for g,n,s,_ in self.ROWS],[list(r) for r in self.ROWS])
        took,text=self._open_blocked((rows,1.0))
        self.assertLess(took,.15)
        self.assertTrue(any("en0" in t for t in text))

    def test_action_rechecks_live(self):
        calls=[]
        def fake_read(*args,**kw):
            calls.append(args)
            return {"networksetup":"Hardware Port: Wi-Fi\nDevice: en0\n"}.get(args[0],"")
        def fake_optional(*args,**kw):
            return "Wi-Fi Power (en0): Off" if "-getairportpower" in args else ""
        row=("Wi-Fi","en0","On","home")
        turn=next(run for key,_,run in lc.actions(row) if key=="w")
        with patch.object(lc,"read",fake_read),patch("lucytop.jobs.metrics.optional",fake_optional):
            message=turn()
        self.assertEqual(message,"Changed since last reading — refreshed")
        self.assertFalse(any("-setairportpower" in a for a in calls))
        # When the live state still matches, the action goes ahead.
        def on(*args,**kw):
            return "Wi-Fi Power (en0): On" if "-getairportpower" in args else ""
        with patch.object(lc,"read",fake_read),patch("lucytop.jobs.metrics.optional",on):
            turn()
        self.assertTrue(any("-setairportpower" in a for a in calls))


if __name__ == "__main__":
    unittest.main()
