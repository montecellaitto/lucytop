"""The grammar of thought (plan 29 Task 7b, design 32): statements with a narrative face (always) and a formal face
(optional), the compact notation, match, may_act, and the narrators over records and rows. Pure code: no model, no
network, no store; the files read are the repo's config/data/narratives.yaml and, for the override tests, a scratch
copy in the scratch data folder."""
import contextlib
import sqlite3
import time

import pytest

import lucytop.core.config as lucy_config
import lucytop.knowledge.grammar as g
import lucytop.lazy.baseline as lazy_baseline
import lucytop.plane.store as store


# The statement and the compact notation ----------------------------------------------------------------------------

DESIGN_LINES = [
    "postgres is_a database {from: collector@12:01, in: host:local, when: is}",
    "lucy restarted nginx {for: owner, from: journal#4812, when: was}",
    "step 2 uses stop_process {for: owner}",
    "ismael sold shoes {for: alice, when: was, value: $59.99}",
    "collector part_of lucytop",
    "bounced same_as restarted {from: lucy, conf: 0.6, status: hypothesis}",
    "nginx failed {because: port 443 is_a in_use}",
]


def test_parse_render_roundtrip():
    for line in DESIGN_LINES:
        st = g.parse(line)
        assert st.formal(), line
        assert g.render(st) == line
        assert g.parse(g.render(st)) == st
    st = g.parse(DESIGN_LINES[0])
    assert (st.subj, st.rel, st.obj, st.from_, st.in_, st.tense, st.when) == \
        ("postgres", "is_a", "database", "collector@12:01", "host:local", "is", None)
    st = g.parse(DESIGN_LINES[1])
    assert (st.subj, st.rel, st.obj, st.for_, st.tense) == ("lucy", "restarted", "nginx", "owner", "was")
    st = g.parse(DESIGN_LINES[2])
    assert (st.subj, st.rel, st.obj) == ("step 2", "uses", "stop_process")
    st = g.parse(DESIGN_LINES[3])
    assert st.extra == {"value": "$59.99"}
    st = g.parse(DESIGN_LINES[5])
    assert (st.status, st.conf, st.from_) == ("hypothesis", 0.6, "lucy")
    because = g.clause(g.parse(DESIGN_LINES[6]), "because")
    assert (because.subj, because.rel, because.obj) == ("port 443", "is_a", "in_use")
    # Order of roles doesn't matter; render gives one canonical order.
    a = g.parse("db runs postgres {in: host:local, from: collector, status: fact}")
    b = g.parse("db runs postgres {status: fact, from: collector, in: host:local}")
    assert a == b and g.render(b) == "db runs postgres {from: collector, in: host:local, status: fact}"
    # A statement built in code renders and parses back to itself.
    built = g.Statement(text="", subj="port 5432", rel="serves", obj="postgres", in_="host:local", when="12:01",
                        tense="is", not_=True, conf=1.0, status="fact", from_="collector")
    line = g.render(built)
    assert line == "port 5432 serves postgres {from: collector, in: host:local, when: 12:01, tense: is, not: true, " \
                   "conf: 1.0, status: fact}"
    back = g.parse(line)
    assert (back.subj, back.rel, back.obj, back.not_, back.conf, back.when, back.tense) == \
        ("port 5432", "serves", "postgres", True, 1.0, "12:01", "is")
    assert back.text == g.narrate(back)


def test_plain_text_is_valid_statement():
    st = g.parse("the fans are loud tonight")
    assert st.text == "the fans are loud tonight" and not st.formal()
    assert st.rel is None and st.subj is None and st.status is None
    assert g.render(st) == st.text and g.narrate(st) == st.text
    # Plain language never fails to parse, whatever it holds; the line is kept as the narrative face.
    for line in ["", "   ", "{", "}", "{}", "a {b}", "x has", "has y", "a is_a b {conf: high}", "a is_a b {status: maybe}",
                 "a b {c: }", "a b {: c}", "a b {c: d} trailing", "{c: d}", "a {c: d}", "the cat sat", "${x}",
                 "über café is_a ☕ {in: Zürich}", "x" * 50_000, "line one\nline two", "a\x00b is_a c"]:
        st = g.parse(line)
        assert isinstance(st, g.Statement) and isinstance(st.text, str), line[:40]
        assert len(st.text) <= g.MAX_TEXT
    assert not g.parse("a is_a b {conf: high}").formal()
    assert g.parse("a is_a b {conf: high}").text == "a is_a b {conf: high}"
    assert g.parse("line one\nline two").text == "line one line two"
    for thing in (None, 42, 3.5, ["x"]):
        assert isinstance(g.parse(thing), g.Statement)


def test_narrate_reads_as_sentence():
    assert g.narrate(g.parse("postgres is_a database {in: host:local, from: collector}")) == \
        "postgres is a database in host:local (from collector)."
    assert g.narrate(g.parse("postgres is_a database {when: was}")) == "postgres was a database."
    assert g.narrate(g.parse("nginx listens_on port 80 {not: true}")) == "nginx does not listen on port 80."
    assert g.narrate(g.parse("nginx listens_on port 80 {not: true, when: was}")) == "nginx did not listen on port 80."
    assert g.narrate(g.parse("port of db has state {when: will}")) == "port of db will have state."
    assert g.narrate(g.parse("port has state {of: db}")) == "port of db has state."
    assert g.narrate(g.parse("ismael sold shoes {for: alice, when: was, value: $59.99}")) == \
        "ismael sold shoes for alice, value $59.99."
    assert g.narrate(g.parse("bounced same_as restarted {status: hypothesis, conf: 0.6, from: lucy}")) == \
        "bounced is the same as restarted (hypothesis, confidence 0.6, from lucy)."
    assert g.narrate(g.parse("nginx failed {because: port 443 is_a in_use, at_time: 12:01}")) == \
        "nginx failed, at time 12:01, because port 443 is a in_use."
    for line in DESIGN_LINES:
        text = g.narrate(g.parse(line))
        assert text.endswith(".") and "{" not in text and "}" not in text, text
    for rel in g.CORE:
        for tense in g.TENSES:
            for neg in ("false", "true"):
                text = g.narrate(g.parse(f"a {rel} b {{when: {tense}, not: {neg}}}"))
                assert "_" not in text and text.startswith("a ") and text.endswith(" b."), text


def test_match_by_roles():
    st = g.parse("lucy restarted nginx {for: owner, from: journal#4812, when: was}")
    assert g.match(st, {})
    assert g.match(st, {"rel": "restarted", "obj": "nginx", "when": "was"})
    assert g.match(st, {"rel": "Restarted", "for": "owner"}) and g.match(st, {"for_": "owner"})
    assert g.match(st, {"rel": ["stopped", "restarted"]})
    assert g.match(st, {"from": "journal"}) and g.match(st, {"from": "journal#4812"})
    assert not g.match(st, {"from": "collector"})
    assert not g.match(st, {"obj": "postgres"})
    assert not g.match(st, {"in": "host:local"}) and g.match(st, {"in": None})
    assert not g.match(st, {"colour": "red"})
    assert g.match(st, {"not": False}) and not g.match(st, {"not": True})
    assert g.match(st, {"text": "RESTARTED nginx"})
    sure = g.parse("postgres is_a database {status: fact, conf: 0.9, from: collector}")
    assert g.match(sure, {"conf": 0.8}) and not g.match(sure, {"conf": 0.95})
    assert g.match(sure, {"status": ["fact", "confirmed"]})
    plain = g.parse("the fans are loud")
    assert g.match(plain, {"text": "fans"}) and not g.match(plain, {"rel": "is_a"})
    assert g.match(g.parse("x sold y {value: $5}"), {"value": "$5"})


def test_hypothesis_from_voice_may_not_act():
    assert not g.may_act(g.parse("postgres is_a database {from: lucy, status: hypothesis, conf: 0.9}"))
    assert not g.may_act(g.parse("postgres is_a database {from: lucy, status: fact}"))  # voices never act by status
    assert not g.may_act(g.parse("postgres is_a database {from: collector}"))           # no status, no action
    assert not g.may_act(g.parse("postgres is_a database {status: fact}"))              # no evidence, no action
    assert not g.may_act(g.parse("postgres is_a database {from: collector, status: retired}"))
    assert not g.may_act(g.parse("postgres is_a database {from: collector, status: contradicted}"))
    assert not g.may_act(g.Statement(text="postgres is a database", status="fact", from_="collector"))  # no formal face
    assert g.may_act(g.parse("postgres is_a database {from: collector@12:01, status: fact}"))
    assert g.may_act(g.parse("safari is_a application {from: index:apps, status: fact}"))
    assert g.may_act(g.parse("postgres is_a database {from: owner, status: confirmed}"))
    assert not g.may_act(g.parse("postgres is_a database {from: collectorish, status: fact}"))


def test_two_voices_agreeing_does_not_confirm():
    lucy = g.parse("postgres is_a database {from: lucy, status: hypothesis, conf: 0.7}")
    luke = g.parse("postgres is_a database {from: luke, status: hypothesis, conf: 0.9}")
    assert g.confirm(lucy, luke) == lucy and not g.may_act(g.confirm(lucy, luke))
    luke_says_fact = g.parse("postgres is_a database {from: luke, status: fact}")
    assert g.confirm(lucy, luke_says_fact) == lucy
    other = g.parse("postgres is_a cache {from: collector, status: fact}")
    assert g.confirm(lucy, other) == lucy
    seen = g.parse("postgres is_a database {from: collector@12:01, status: fact}")
    done = g.confirm(lucy, seen)
    assert done.status == "confirmed" and done.from_ == "collector@12:01" and g.may_act(done)
    assert lucy.status == "hypothesis" and lucy.from_ == "lucy"   # the original is untouched
    assert g.confirm(g.parse("the fans are loud"), seen).status is None


def test_unknown_verb_kept_open():
    st = g.parse("nginx bounced postgres {when: was}")
    assert (st.subj, st.rel, st.obj, st.tense) == ("nginx", "bounced", "postgres", "was")
    assert st.rel not in g.CORE and not g.is_core(st)
    assert g.render(st) == "nginx bounced postgres {when: was}"
    assert g.narrate(st) == "nginx bounced postgres."
    assert g.is_core(g.parse("collector part_of lucytop"))
    st = g.parse("cache slows_down builds")
    assert (st.subj, st.rel, st.obj) == ("cache", "slows_down", "builds")
    assert g.narrate(st) == "cache slows down builds."
    assert g.narrate(g.parse("cache slows_down builds {not: true}")) == "cache not slows down builds."
    assert not g.parse("the cat sat").formal()   # a bare open verb without roles is prose


# The narrators ----------------------------------------------------------------------------------------------------

def test_narrate_json_paths_and_arrays():
    body = {"host": "box", "owner": {"name": "alice"},
            "items": [{"name": "postgres", "port": 5432}, {"name": "nginx", "port": 80}, {"port": 9}]}
    got = g.narrate(body, "${items[].name} listens_on ${items[].port} {in: ${host}, of: ${owner.name}}")
    assert [g.render(s) for s in got] == ["postgres listens_on port 5432 {of: alice, in: box}",
                                          "nginx listens_on port 80 {of: alice, in: box}"]  # no name, no statement
    assert got[0].text == "postgres of alice listens on port 5432 in box."
    # Nested arrays, an index, and several templates per record (a join).
    repos = [{"repo": "lucytop", "issues": [{"n": 1, "labels": ["bug", "ui"]}], "team": ["ismael", "lucy"]}]
    got = g.narrate(repos, ["${repo} has issue ${issues[].n} {about: ${issues[].labels[]}}",
                            "${team.0} owns ${repo}"])
    assert [g.render(s) for s in got] == ["lucytop has issue 1 {about: bug}", "lucytop has issue 1 {about: ui}",
                                          "ismael owns lucytop"]
    # A mapping dict carries its templates under `say`; a missing path drops the role, not the statement.
    got = g.narrate([{"name": "db"}], {"say": "${name} is_a container {in: ${nowhere.at.all}}"})
    assert [g.render(s) for s in got] == ["db is_a container"]
    # A record no template could say anything about falls back to one plain sentence, so nothing is lost.
    got = g.narrate([{"colour": "red"}], "${name} is_a container")
    assert [s.text for s in got] == ["colour is red."] and not got[0].formal()


def test_narrate_graph_result():
    result = {"nodes": [{"id": "1", "labels": ["Database"], "properties": {"name": "postgres", "port": 5432}},
                        {"id": "2", "labels": ["Container", "Service"], "properties": {"name": "db"}},
                        {"id": "3", "labels": [], "properties": {}}],
              "relationships": [{"id": "9", "type": "RUNS", "startNode": "2", "endNode": "1", "properties": {}},
                                {"id": "10", "type": "DEPENDS_ON", "startNode": "2", "endNode": "3",
                                 "properties": {"since": 2024}}]}
    got = [g.render(s) for s in g.narrate({"graph": result}, {"graph": True, "from": "neo4j"})]
    assert got == ["postgres is_a database {from: neo4j, port: 5432}",
                   "db is_a container {from: neo4j}",
                   "db is_a service {from: neo4j}",
                   "db runs postgres {from: neo4j}",
                   "db depends_on 3 {from: neo4j, since: 2024}"]
    # The node name comes from a chosen property when asked; a bare graph result works as well.
    got = g.narrate([result], {"graph": {"name": "port"}})
    assert g.render(got[0]) == "5432 is_a database {name: postgres}"


def collector_context(job):
    return {"host": "local", "job": job, "at": 1765600000.0}


def test_narrate_rows_mapping_roles():
    power = g.narratives("collector.power")
    assert power["columns"] == ["label", "value"]
    got = g.narrate_rows([("Battery", "85% charging"), ["Power", "AC Power"]], power, context=collector_context("power"))
    first = got[0]
    assert (first.subj, first.rel, first.obj, first.of, first.in_, first.from_, first.status) == \
        ("Battery", "is", "85% charging", "power", "local", "collector", "fact")
    assert g.may_act(first) and len(got) == 2
    # The journal's real columns give roles: who logged what, where, when, from which entry.
    with contextlib.closing(store.open_db()) as db, db:
        db.execute("INSERT INTO record.journal(id,at,host,source,kind,episode,text,refs) VALUES(12,1765600000.5,'local','lazy',"
                   "'command',NULL,'ls -la',NULL)")
        rows = db.execute("SELECT * FROM journal").fetchall()
    st, = g.narrate_rows(rows, g.narratives("journal"))
    assert (st.subj, st.rel, st.obj, st.in_, st.from_, st.when) == \
        ("lazy", "logged", "command ls -la", "local", "journal#12", "1765600000.5")
    assert not g.may_act(st)
    # Row changes read as their kind of change, with before and after kept as roles.
    st, = g.narrate_rows([{"at": 1.0, "job": "power", "kind": "changed", "label": "Battery", "before": "80%",
                           "after": "85%"}], g.narratives("changes"), context={"host": "local"})
    assert (st.subj, st.rel, st.of, st.extra) == \
        ("Battery", "changed", "power", {"value_before": "80%", "value_after": "85%"})
    # The values are roles, not the clauses `before`/`after`: they narrate as values and none parses as a clause.
    assert not set(st.extra) & set(g.CLAUSES)
    assert st.text == "Battery of power changed in local at 1.0, value before 80%, value after 85% (fact, from collector)."
    for name, entry in g.narratives().items():
        for template in g.templates(entry):
            assert not set(g.parse(template).extra) & set(g.CLAUSES), (name, template)
    # The docker job's records (latest.extra) name containers.
    st, = g.narrate_rows([{"id": "abc", "name": "db", "image": "postgres:16", "state": "running", "health": "healthy",
                           "status": "Up 2 hours", "ports": ""}], g.narratives("collector.docker.records"),
                         context=collector_context("docker"))
    assert (st.subj, st.rel, st.obj, st.extra.get("image"), st.extra.get("state")) == \
        ("db", "is_a", "container", "postgres:16", "running")
    assert g.narratives("no such source") is None


def test_narrate_join_yields_several_statements():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript(lazy_baseline_catalog_schema())
    db.execute("INSERT INTO examples(id,session,created,ask,cwd,status,steps,reply,executed,output,exit_code) "
               "VALUES('a1b2c3d4','s','2026-12-13 10:00:00','show big files','~/src','done','[]','du -sh *',"
               "'du -sh *','4.0K a',0)")
    got = g.narrate_rows(db.execute("SELECT * FROM examples").fetchall(), g.narratives("lazy.examples"))
    assert len(got) >= 2
    assert [s.rel for s in got][:2] == ["asked", "ran"]
    assert got[0].subj == "owner" and got[0].obj == "show big files" and got[0].in_ == "~/src"
    assert got[1].subj == "lazy" and got[1].obj == "du -sh *" and got[1].extra.get("exit_code") == "0"
    # The paper's employee x sales join: one joined row, several statements.
    row = {"employee": "ismael", "item": "shoes", "customer": "alice", "price": "$59.99", "manager": "bea"}
    got = g.narrate_rows([row], {"say": ["${employee} sold ${item} {for: ${customer}, when: was, value: ${price}}",
                                         "${employee} reports_to ${manager}"]})
    assert [g.render(s) for s in got] == ["ismael sold shoes {for: alice, when: was, value: $59.99}",
                                          "ismael reports_to bea"]


def lazy_baseline_catalog_schema():
    """The real catalog tables, taken from lazy/baseline.py's connect(catalog=True) without touching its database."""
    import inspect
    import re
    source = inspect.getsource(lazy_baseline)
    return "\n".join(re.findall(r"CREATE TABLE IF NOT EXISTS (?:examples|advice)\(.*?\);", source, re.S))


def test_unmapped_rows_fall_back_to_sentences():
    got = g.narrate_rows([{"name": "x", "port": 5432, "owner": {"name": "alice"}}, ("a", "b", 3)], None)
    assert [s.text for s in got] == ["name is x, port is 5432, owner.name is alice.", "a · b · 3."]
    assert not any(s.formal() for s in got)
    # Columns without templates still name the fields.
    got = g.narrate_rows([("Battery", "85%")], {"columns": ["label", "value"]})
    assert [s.text for s in got] == ["label is Battery, value is 85%."]
    assert g.narrate_rows([], None) == [] and g.narrate([], None) == []


def test_narrated_values_keep_field_context():
    st, = g.narrate([{"name": "postgres", "port": 5432}], "${name} listens_on ${port}")
    assert st.obj == "port 5432" and st.subj == "postgres" and "port 5432" in st.text
    st, = g.narrate([{"name": "postgres", "port": 5432}], "${name} has ${port} {in: ${name}}")
    assert st.obj == "port 5432" and st.in_ == "postgres"
    st, = g.narrate([{"name": "postgres", "port": "5432"}], "${name} listens_on port ${port}")  # written context
    assert st.obj == "port 5432"
    st, = g.narrate([{"svc": {"port": 80, "up": True}}], "web listens_on ${svc.port} {up: ${svc.up}}")
    assert st.obj == "port 80" and g.render(st) == "web listens_on port 80 {up: true}"


def test_narrated_text_is_masked_and_bounded():
    secret = "ghp_" + "a1" * 18
    got = g.narrate([{"name": "app", "cmd": f"deploy --token {secret}", "note": "password=hunter2"}],
                    "${name} ran ${cmd} {note: ${note}}")
    st, = got
    assert secret not in g.render(st) and secret not in st.text and "hunter2" not in st.text
    assert "[redacted]" in st.obj and "[redacted]" in st.extra["note"]
    fallback, = g.narrate([{"note": "password=hunter2"}], None)
    assert "hunter2" not in fallback.text
    # Values with braces, commas or line breaks can't break the compact form.
    st, = g.narrate([{"a": "x {y: z}", "b": "one\ntwo, three: four"}], "${a} has ${b} {k: ${b}}")
    assert g.parse(g.render(st)).obj == st.obj and "{" not in st.obj
    # Caps: records, statements, term length and path depth are all bounded.
    many = g.narrate([{"n": i} for i in range(g.MAX_RECORDS * 3)], "${n} is_a number")
    assert len(many) <= g.MAX_STATEMENTS
    wide = g.narrate([{"xs": list(range(100_000))}], "x has item ${xs[]}")
    assert len(wide) <= g.MAX_STATEMENTS
    st, = g.narrate([{"v": "z" * 10_000}], "x has ${v}")
    assert len(st.obj) <= g.MAX_TERM and len(st.text) <= g.MAX_TEXT
    # Nested arrays whose leaf is missing do no unbounded work: a fixed budget of visits, then a clean stop.
    leaves = [{"x": i} for i in range(1000)]          # shared lists: 1000 x 1000 x 1000 paths, little memory
    middle = [{"c": leaves}] * 1000
    nested = {"a": [{"b": middle}] * 1000}
    started = time.monotonic()
    got = g.narrate([nested], "${a[].b[].c[].missing} is_a leaf")
    assert time.monotonic() - started < 0.2 and not any(s.formal() for s in got) and len(got) <= 1
    deep = node = {}
    for _ in range(g.MAX_DEPTH * 2):
        node["a"] = {}
        node = node["a"]
    node["a"] = "bottom"
    path = ".".join(["a"] * (g.MAX_DEPTH * 2 + 1))
    assert [s.formal() for s in g.narrate([deep], "${" + path + "} is_a deep")] == [False]
    assert len(g.narrate([deep], None)[0].text) <= g.MAX_TEXT


# narratives.yaml --------------------------------------------------------------------------------------------------

def test_narratives_cover_collector_jobs_journal_and_catalog():
    jobs = set(lucy_config.get("intervals.jobs")) | {"connections", "exit_log"}
    sources = g.narratives()
    for job in jobs:
        assert f"collector.{job}" in sources, job
    for name in ("changes", "journal", "lazy.examples", "lazy.advice"):
        assert name in sources, name
    # Every template is in the compact form; every named column is a real column of its source.
    db = sqlite3.connect(":memory:")
    db.executescript(lazy_baseline_catalog_schema())
    columns = {t: [r[1] for r in db.execute(f"PRAGMA table_info({t})")] for t in ("examples", "advice")}
    with contextlib.closing(store.open_db()) as state:
        columns["journal"] = [r[1] for r in state.execute("PRAGMA record.table_info(journal)")]
    columns["changes"] = ["at", "job", "kind", "label", "before", "after"]   # readers.changes()' SELECT
    for name, entry in sources.items():
        if isinstance(entry, dict) and entry.get("prose"):
            continue   # plain sentences by design (the norms' rule text)
        for template in g.templates(entry):
            assert g.parse(template).formal(), (name, template)
    assert set(sources["journal"]["columns"]) <= set(columns["journal"])
    assert set(sources["lazy.examples"]["columns"]) <= set(columns["examples"])
    assert set(sources["lazy.advice"]["columns"]) <= set(columns["advice"])
    assert sources["changes"]["columns"] == columns["changes"]


def test_tool_statements_from_catalog():
    import inspect
    import lucytop.llm.tools as lucy_tools
    got = g.tool_statements(lucy_tools.CATALOG)
    kinds = {}
    for st in got:
        assert st.formal() and st.from_ == "catalog" and st.status == "fact" and st.text.endswith(".")
        assert g.parse(g.render(st)) == st
        kinds.setdefault(st.subj, []).append(st)
    assert set(kinds) == set(lucy_tools.CATALOG)
    for name, tool in lucy_tools.CATALOG.items():
        head, *rest = kinds[name]
        # Generated from the catalog: the grade and roles are copied from it, never decided here.
        assert (head.rel, head.obj, head.extra["grade"]) == ("is_a", "tool", tool.grade)
        assert head.extra["roles"] == ", ".join(sorted(tool.roles))
        params = inspect.signature(tool.fn).parameters
        assert [s.obj for s in rest if s.rel == "needs"] == list(params)
    assert g.match(kinds["read_file"][0], {"rel": "is_a", "grade": "heavy"})
    needs, = [s for s in kinds["read_file"] if s.rel == "needs"]
    assert g.render(needs) == "read_file needs path {from: catalog, status: fact}"
    optional = [s for s in kinds["journal_slice"] if s.rel == "needs"]
    assert [(s.obj, s.extra.get("default")) for s in optional] == [("since", "1h"), ("source", None)]
    # Statements only describe tools: none of them makes a tool act, and a grant is still the catalog's call.
    assert not any(g.may_act(st) for st in got)
    assert lucy_tools.check_grant(["read_file"]) and g.tool_statements({}) == []


def test_recipe_steps_as_statements():
    """Design 32 §12: a recipe is a named sequence of steps and each step is a statement (context recipes, chains,
    runbook recipes), generated in code; they describe only (never may_act) and read back from their compact form."""
    ctx = g.recipe_statements("lazy_answer", [{"source": "summary.matched", "field": "machine_reference", "max_bytes": 24000},
                                              {"source": "recall", "field": "recall", "k": 5, "max_bytes": 4096}], "context")
    chain = g.recipe_statements("fix_port", [{"tool": "inspect", "args": {"query": "${port}"}, "as": "who"},
                                             {"if": "${who} kind_of 'database'", "then": [{"tool": "restart_pane"}],
                                              "else": [{"stop": "not a database"}]}], "chain")
    book = g.recipe_statements("Find what holds a file open", "1. inspect(query) for the pid\n2. read_pane C\nnot a tool",
                               "runbook", tools=("inspect", "read_pane", "zoom"))
    for st in ctx+chain+book:
        assert st.formal() and st.text.endswith(".") and not g.may_act(st)
        back = g.parse(g.render(st))
        assert (back.subj, back.rel, back.obj) == (st.subj, st.rel, st.obj), g.render(st)
    lines = [g.render(s) for s in ctx]
    assert lines[0] == "lazy_answer is_a recipe {from: recipe:lazy_answer, status: fact, kind: context}"
    assert "lazy_answer has source recall {from: recipe:lazy_answer, status: fact, field: recall, k: 5, max_bytes: 4096}" in lines
    rendered = [g.render(s) for s in chain]
    assert "fix_port is_a recipe {from: recipe:fix_port, status: fact, kind: chain}" in rendered
    assert "step 1 uses inspect {from: recipe:fix_port, in: fix_port, status: fact, as: who}" in rendered
    assert "step 2 follows step 1 {from: recipe:fix_port, in: fix_port, status: fact}" in rendered
    assert any(s.subj == "step 2" and s.rel == "checks" and "kind_of" in s.extra["cond"] for s in chain)
    assert "step 2.then.1 uses restart_pane {from: recipe:fix_port, in: fix_port, status: fact}" in rendered
    assert [(s.subj, s.rel, s.obj) for s in book if s.rel == "uses"] == \
        [("find_what_holds_a_file_open", "uses", "inspect"), ("find_what_holds_a_file_open", "uses", "read_pane")]
    assert g.match(ctx[2], {"rel": "has", "obj": "source recall"}) and g.recipe_statements("x", [], "context")[1:] == []


# Narrators read the config (seam 2 I2: no hard-coded phrasing) ------------------------------------------------------

def _shipped():
    return (lucy_config.ROOT/g.NARRATIVES).read_text(encoding="utf-8")


def test_narrators_read_config():
    """Your narratives (a scratch copy in the data folder, saved through the file target data/narratives.yaml) change
    the narrative: a new mapping is used by narrate_rows, a verb reads as you wrote it, and the mind perceives a job
    through a new perceive rule. Versioned and draftable like any other config data."""
    import lucytop.knowledge.mind as lucy_mind
    import lucytop.lucy.drafts as lucy_drafts
    import lucytop.lucy.settings as lucy_settings
    assert g.narratives_status() == {"which": "shipped", "refused": []}
    assert g.narrate(g.parse("nginx runs worker {when: was}")) == "nginx ran worker."
    assert lucy_settings.file_text(g.TARGET) == _shipped()
    text = _shipped().replace("  runs: [runs, ran, run]", "  runs: [drives, drove, drive]") + """  scratch.gates:
    columns: [gate, guard]
    say: "${guard} watches ${gate} {from: scratch, status: fact}"
  collector.scratch_job:
    columns: [label, value]
    perceive:
      - match: {label: 'Gate (?P<gate>\\w+)', value: '(?P<guard>.+)'}
        say:
          - "gate:${gate} is_a gate {label: gate ${gate}}"
          - "guard:${guard} watches_over gate:${gate}"
"""
    assert g.narrate_rows([("north", "ann")], g.narratives("scratch.gates") or {"columns": ["gate", "guard"]})[0].text \
        == "gate is north, guard is ann."   # not there yet: one plain sentence
    draft = lucy_drafts.create("file", g.TARGET, text, "a gate narrator")   # draftable: checked as the apply would
    assert draft.id
    out = lucy_settings.set_file(g.TARGET, text)
    assert out["changed"] == ["narratives"] and g.personal_narratives().read_text(encoding="utf-8") == text
    with store.connect() as db:
        assert "scratch.gates" in db.execute("SELECT body FROM versions WHERE kind='narratives' AND active=1").fetchone()[0]
    assert g.narratives_status() == {"which": "yours", "refused": []} and lucy_settings.file_text(g.TARGET) == text
    st, = g.narrate_rows([("north", "ann")], g.narratives("scratch.gates"))
    assert g.render(st) == "ann watches north {from: scratch, status: fact}" and st.text == "ann watches north (fact, from scratch)."
    assert g.narrate(g.parse("nginx runs worker {when: was}")) == "nginx drove worker."
    assert "scratch_job" in lucy_mind.perceived() and "watches_over" in lucy_mind.structural()
    state = store.open_db()
    mind = lucy_mind.Mind(state=state)
    try:
        mind.perceive("scratch_job", [("Gate north", "ann"), ("Other", "x")], 10.0)
        assert dict(mind.db.execute("SELECT id, label FROM nodes"))["gate:north"] == "gate north"
        assert mind.db.execute("SELECT text FROM edges WHERE src='guard:ann' AND dst='gate:north' AND kind='watches_over'").fetchone()[0] \
            == "guard:ann watches over gate north."
    finally:
        mind.close()
        state.close()
    lucy_settings.reset_narratives()
    assert g.narratives("scratch.gates") is None and g.narratives_status()["which"] == "shipped"


def test_broken_narratives_refused_shipped_kept():
    """A broken copy is refused with its reason, on save (nothing written) and when edited by hand (the shipped file
    keeps working, I1: narratives always exist)."""
    import lucytop.lucy.drafts as lucy_drafts
    import lucytop.lucy.settings as lucy_settings
    broken = {"not yaml": "sources: [", "bad regex": _shipped().replace("'System · (?P<service>.+)'}", "'System · (?P<service>.+'}", 1),
              "not formal": _shipped().replace('say: "service:${service} is_a service {label: ${service}}"', 'say: "just words"', 1),
              "unknown key": _shipped().replace("version: 1", "version: 1\nphrasebook: {}"),
              "no sources": "version: 1\n"}
    for why, text in broken.items():
        assert text != _shipped(), why
        with pytest.raises(ValueError, match="narratives refused"):
            lucy_settings.set_file(g.TARGET, text)
        with pytest.raises(ValueError, match="narratives refused"):
            lucy_drafts.create("file", g.TARGET, text, why)
        assert not g.personal_narratives().exists(), why
    with pytest.raises(ValueError, match="bad regular expression"):
        g.check_narratives_text(broken["bad regex"])
    g.personal_narratives().parent.mkdir(parents=True, exist_ok=True)
    g.personal_narratives().write_text(broken["not formal"], encoding="utf-8")   # edited by hand
    status = g.narratives_status()
    assert status["which"] == "shipped" and any("yours:" in r and "compact form" in r for r in status["refused"])
    assert g.narratives("journal") == g.check_narratives(_shipped())[0]["sources"]["journal"]
    assert lucy_settings.file_text(g.TARGET) == _shipped()
    assert g.narrate(g.parse("nginx runs worker")) == "nginx runs worker."
    for st in g.narrate_rows([("Battery", "85%")], g.narratives("collector.power"), context={"host": "local", "job": "power", "at": 1}):
        assert st.text
