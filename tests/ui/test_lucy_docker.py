import json
import unittest
import lucytop.ui.docker as docker

CID="a"*64
OTHER="b"*64


def sample(*args,**kwargs):
    action=args[1]
    if action=="context":
        return "desktop-linux"
    if action=="ps":
        return "\n".join(json.dumps(r) for r in [
            dict(ID=CID,Names="web",Image="nginx:latest",State="running",Status="Up 2 hours (healthy)"),
            dict(ID=OTHER,Names="worker",Image="worker:1",State="exited",Status="Exited (1)")])
    if action=="inspect":
        out=[]
        for cid in (CID,OTHER):
            fields=dict(id=cid,pid=123 if cid==CID else 0,restarts=2,exit=int(cid==OTHER),
                        project="demo",service="frontend" if cid==CID else "jobs",
                        bindings={"80/tcp":[dict(HostIp="127.0.0.1",HostPort="8080")],"443/tcp":None} if cid==CID else {},
                        mounts=[dict(Name="cache",Type="volume",Destination="/cache",RW=False)],
                        mode="demo_default",networks={"demo_default":dict(IPAddress="172.18.0.2")},
                        policy="unless-stopped",executable="nginx",oom=False)
            out.append("\t".join(json.dumps(fields.get(k)) for k in docker.FIELDS))
        return "\n".join(out)
    if action=="stats":
        return json.dumps(dict(ID=CID,CPUPerc="1%",MemUsage="32MiB / 8GiB",PIDs="2"))
    if action=="top":
        return "PID PPID USER COMMAND\n123 1 root nginx"
    raise AssertionError(args)


class DockerTest(unittest.TestCase):
    def test_overview(self):
        rows=docker.collect(sample)
        self.assertEqual(docker.records(rows)[0]["name"],"worker")
        for width in (26,40,80,120):
            lines=docker.display(rows,width)
            self.assertTrue(all(len(v)<=width for _,v in lines))
            self.assertEqual([v.link[2][1] for _,v in lines if hasattr(v,"link")],["toggle",CID])
            opened=docker.display(rows,width,show_exited=True)
            self.assertIn(OTHER,[v.link[2][1] for _,v in opened if hasattr(v,"link")])
            self.assertIn("nginx:latest"," ".join(v for _,v in lines))

    def test_container(self):
        rows=docker.collect(sample)
        lines=docker.display(rows,100,True,CID,docker.processes(sample,CID))
        text="\n".join(v or k for k,v in lines)
        for item in ("127.0.0.1","8080","80/tcp","demo_default","frontend","/cache","RO","32MiB","nginx","root"):
            self.assertIn(item,text)
        self.assertNotIn("worker",text)
        self.assertNotIn("443/tcp",text)

    def test_denied(self):
        def denied(*args,**kw):
            raise RuntimeError("permission denied")
        self.assertIn(("header","Engine    Access denied"),docker.display(docker.collect(denied),40))
        self.assertIn("permission denied",docker.processes(denied,CID)[0][-1])

    def test_partial(self):
        def partial(*args,**kw):
            if args[1] in ("inspect","stats"):
                raise RuntimeError("unavailable")
            return sample(*args,**kw)
        rows=docker.collect(partial)
        self.assertEqual(len(docker.records(rows)),2)
        self.assertIn("Inspect error",dict(rows))
        self.assertIn("Stats error",dict(rows))

    def test_port_link(self):
        lines=docker.port_links(docker.collect(sample),75)
        self.assertEqual(lines[-1][1].link[2],("container",CID))
        self.assertIn("127.0.0.1:8080 → web:80/tcp",lines[-1][1])

    def test_dashboard_inventory(self):
        import lucytop.jobs.metrics as m
        from unittest.mock import patch
        with patch.object(m,"command",side_effect=["Docker version 29.1, build abc","5.0","29.2",
                "abc  web:a  1GB\nabc  web:b  1GB","cache","bridge","[]"]):
            import lucytop.plane.store as lucy_store
            rows=lucy_store.joined([m.inventory(),docker.collect(sample)])  # a panel's jobs joined, records kept
        text="\n".join(v for _,v in docker.display(rows,45))
        self.assertIn("Docker 29.1   Compose 5.0",text)
        self.assertIn("Engine 29.2   Images 1",text)
        self.assertIn("demo / frontend",text)
        self.assertNotIn("worker",text)


def test_display_rows_are_stable_facts_and_records_hold_the_detail():
    """C1: history sees one stable row per container (keyed by name); the JSON and the volatile stats live in .records."""
    import lucytop.plane.store as lucy_store
    rows=docker.collect(sample)
    assert isinstance(rows,lucy_store.Records)
    shown=dict(rows)
    assert shown["Container · web"]=="healthy · nginx:latest"
    assert shown["Container · worker"]=="exited (1) · worker:1"
    assert "CPUPerc" not in json.dumps(list(rows)) and "Up 2 hours" not in json.dumps(list(rows))
    assert {r["name"] for r in rows.records}=={"web","worker"}
    assert next(r for r in docker.records(rows) if r["name"]=="web")["stats"]["CPUPerc"]=="1%"
    text="\n".join(v for _,v in docker.display(rows,80))
    assert "CPU 1%" in text  # the Dashboard still shows stats, read from the records


def test_rows_stored_before_records_still_read():
    legacy=[("Context","desktop-linux"),("Containers","1"),
            ("Container",json.dumps(dict(id=CID,name="web",image="nginx",state="running",status="Up",health="—",ports="")))]
    assert [r["name"] for r in docker.records(legacy)]==["web"]


def test_inspect_template_uses_field_expressions_not_names():
    """docker inspect gets the Go template expressions (.Id, .State.Pid…), never the dict keys (id, pid…)."""
    for name, expr in docker.FIELDS.items():
        assert "{{json (" + expr + ")}}" in docker.TEMPLATE
    assert "{{json (id)}}" not in docker.TEMPLATE
