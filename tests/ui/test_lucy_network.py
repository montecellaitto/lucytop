import unittest
import lucytop.ui.network as net

RAW="""lo0: flags=8049<UP,LOOPBACK> mtu 16384
    inet 127.0.0.1 netmask 0xff000000
en0: flags=8863<UP,RUNNING> mtu 1500
    inet 192.168.0.63 netmask 0xffffff00 broadcast 192.168.0.255
    inet6 fe80::1%en0 prefixlen 64 secured
    status: active
bridge0: flags=8863<UP> mtu 1500
    member: en1 flags=3<LEARNING,DISCOVER>
    status: inactive
utun5: flags=8051<UP,POINTOPOINT> mtu 1380"""

class NetworkTests(unittest.TestCase):
    def test_devices(self):
        devices,addresses,links=net.interfaces(RAW,"Hardware Port: Wi-Fi\nDevice: en0","en0")
        self.assertEqual(devices[0],("en0","active","1500","—","Wi-Fi"))
        self.assertEqual(len(devices),4)
        self.assertEqual(addresses[0][3:5],("/24","192.168.0.255"))
        self.assertEqual(addresses[1][2:4],("fe80::1%en0","/64"))
        self.assertIn("en1",[link[-1] for link in links])

    def test_layout(self):
        for width in (32,75,120):
            lines=net.display((("ifconfig",RAW),("TCP 42","nginx · alice · *:8080")),width)
            self.assertTrue(all(len(value)<=width for _,value in lines))
            self.assertIn("LISTEN",[word for _,v in lines for word in v.split()])
            self.assertTrue(any(k.startswith("── RAW IFCONFIG") for k,_ in lines))

    def test_denied(self):
        lines=net.display((("interface_details","Permission denied"),("Gateway","Unavailable")),80)
        self.assertIn("Permission denied"," ".join(v for _,v in lines))

    def test_firewall(self):
        output={"--getglobalstate":"Firewall is disabled. (State = 0)",
                "--listapps":"Total number of apps = 2\n1 : /Applications/Example App\n ( Allow incoming connections )\n2 : /bin/test\n ( Block incoming connections )",
                "info":"Status: Enabled for 1 day","-sr":"pass on lo0"}
        rows=net.firewall_rows(lambda *args:output.get(args[-1],""))
        self.assertEqual(dict(rows)["App firewall"],"Off")
        self.assertEqual(dict(rows)["PF"],"On")
        self.assertEqual(dict(rows)["App rules"],"2")
        self.assertIn(("PF rule","pass on lo0"),rows)
        self.assertIn("/Applications/Example App",dict(rows).values())

    def test_pf_restricted(self):
        def restricted(*args):
            raise RuntimeError("Permission denied")
        rows=dict(net.firewall_rows(lambda *args:"",restricted))
        self.assertEqual(rows["PF"],"Unavailable")
        self.assertEqual(rows["PF rules"],"Permission denied")
        self.assertEqual(rows["App rules"],"Unavailable")
        self.assertEqual(net.app_rules("Total number of apps = 0"),[])

    def test_configuration_summary(self):
        self.assertEqual(net.overview(RAW,"","en0")[0],("en0","active  192.168.0.63/24"))
        lines=net.display((("ifconfig",RAW),),100)
        self.assertTrue(any("Admin" in v and "Link" in v for k,v in lines))

    def test_dashboard(self):
        rows=(("ifconfig",RAW),("Interface","Unavailable"),("App firewall","Off"),
              ("TCP owners","2"),("UDP sockets","3"),
              ("TCP 1","com.docker.backend · alice · *:8080, *:80"),
              ("TCP 2","server · alice · [::1]:8000, 192.168.0.63:9000"))
        for width in (28,36,60):
            lines=net.dashboard(rows,width)
            text="\n".join(v or k for k,v in lines)
            self.assertIn("192.168.0.63/24",text)
            self.assertIn("80, 8080",text)
            self.assertIn(net.REACH["Local"],text)   # B62: reach in words, the network-reachable rows marked
            self.assertIn(net.REACH["Bound"],text)
            self.assertTrue(any(k=="exposed" and "com.docker.backend" in v for k,v in lines))
            self.assertIn("com.docker.backend",text)
            self.assertTrue(all(len(v)<=width for k,v in lines))

    def test_default_mac_and_interface_macs(self):
        import lucytop.jobs.metrics as m
        from unittest.mock import patch
        raw=RAW.replace("    inet 192", "    ether aa:bb:cc:dd:ee:11\n    inet 192")
        raw+="\nen7: flags=8863<UP> mtu 1500\n    ether aa:bb:cc:dd:ee:22\n    inet 10.1.2.3\n    status: active"
        with patch.object(m,"command",return_value=raw),patch.object(m,"optional",side_effect=["","default 10.1.2.1 UGScg en7",'+-o Device\n "IOMACAddress" = <001122334455>\n "BSD Name" = "en7"',"","",""]):
            rows=m.network()
        self.assertEqual([k for k,v in rows if k.endswith(" MAC")],["en7 HW MAC"])
        self.assertEqual(dict(rows)["en7 HW MAC"],"00:11:22:33:44:55")
        text="\n".join(v for _,v in net.dashboard(tuple(rows+[("ifconfig",raw)]),36))
        self.assertIn("aa:bb:cc:dd:ee:11",text)
        self.assertIn("aa:bb:cc:dd:ee:22",text)
