import json
import re
import time
from pathlib import Path

import pytest

import lucytop.core.config as lucy_config
import lucytop.lazy.baseline as baseline
import lucytop.lazy.optimize as opt
import lucytop.llm.gateway as lucy_llm
import lucytop.llm.recipes as recipes
import lucytop.plane.store as store


def seed(sections=None, core="Core: macOS test machine\nmodel: test 14\nmemory: 16 GB"):
    host, now = store.local_host(), time.time()
    with store.connect() as db:
        with db:
            for ref, tier, text in [("core", "core", core)]+[(n, "section", t) for n, t in (sections or {}).items()]:
                db.execute("INSERT OR REPLACE INTO documents(id,kind,ref,host,at,text,meta) VALUES(?,?,?,?,?,?,?)",
                           (f"summary:{host}:{ref}", "summary", ref, host, now, text,
                            json.dumps({"tier": tier, "as_of": now-5, "chars": len(text), "priority": 0})))


# A frozen copy of Lazy's payload builder before recipes (lazy/optimize.py summary_reference + the machine part of
# lookup, terminal.ask's frame and generate's encoding): the recipe must reproduce it byte for byte.
def _terms(text):
    return set(re.findall(r"[a-z0-9_+-]{2,}", text.lower()))-set(
        "my me show the list of and on to all what is are how do this that can please which".split())


def _legacy_reference(keys):
    import lucytop.plane.summary as lucy_summary
    found = lucy_summary.peek(lucy_summary.everything)
    if not found or not found[0] or not found[0].text:
        return None
    core, secs = found
    scored = []
    for sec in secs:
        labels = set()
        for line in sec.text.splitlines():
            if not line.startswith("## "):
                labels |= _terms(re.split(r"[:=]|\s{2,}", line, maxsplit=1)[0])
        score = len(keys & (_terms(sec.name) | labels))
        if score:
            scored.append((-score, sec.name, sec.text))
    limit = int(lucy_config.get("summary.lazy_sections"))
    return {"source": "summary", "as_of": core.as_of, "core": core.text, "matched": bool(scored or keys & _terms(core.text)),
            "sections": {name: text for _, name, text in sorted(scored)[:max(0, limit)]}}


def _frame(request):
    return {"activity_log": [], "request": request, "cwd": "/tmp/x", "selection": {}, "conversation": []}


def _encode(facts):
    facts["terminal_columns"], facts["scratchpad"] = 80, []
    return json.dumps(facts, ensure_ascii=False).encode()+b"\n"


def legacy_payload(request):
    facts = _frame(request)
    keys = _terms(request)
    reference = _legacy_reference(keys) if keys else None
    if reference:
        facts["machine_reference"] = reference
    return _encode(facts)


def new_payload(request):
    facts = _frame(request)
    opt.lookup(facts, baseline.Trace())
    return _encode(facts)


def recipe_with(monkeypatch, *sources, budget=100000):
    monkeypatch.setattr(recipes, "recipe", lambda name: {"budget_bytes": budget, "sources": list(sources)})


def test_lazy_default_recipe_matches_legacy_payload():
    seed({"docker": "## docker\ndocker: 3 containers\nimages: 12", "network": "## network\nwifi: up · 5 GHz",
          "storage": "## storage\ndisk: 40% used", "docker volumes": "## docker volumes\nvolumes: 4"})
    for request in ("is docker running", "show macos version", "zzqx flurb", "network and storage"):
        assert new_payload(request) == legacy_payload(request), request
    assert json.loads(new_payload("is docker running"))["machine_reference"]["sections"]
    assert recipes.validate(recipes.recipe("lazy_answer")) == []
    # The shipped caps hold what today's limits can build, so nothing is cut for the owner.
    entry = recipes.recipe("lazy_answer")["sources"][0]
    assert entry["source"] == "summary.matched" and entry["field"] == "machine_reference"
    assert entry["max_bytes"] >= int(lucy_config.get("summary.core_tokens"))*4*4
    assert entry["sections_bytes"] >= int(lucy_config.get("summary.lazy_sections"))*int(lucy_config.get("summary.section_max_chars"))*4
    for name in ("lazy_answer", "lazy_classify", "log_summary", "optimize"):
        r = recipes.recipe(name)
        assert recipes.validate(r) == [] and r["budget_bytes"] <= lucy_llm.profile(name)["max_in_bytes"]
    assert [recipes.recipe(n)["sources"] for n in ("lazy_classify", "log_summary", "optimize")] == [[], [], []]


def test_lazy_payload_unchanged_without_store():
    path = baseline.database().with_name("Machine.md")
    path.parent.mkdir(parents=True, exist_ok=True)
    for folder in (path.parent, path.parent.parent):
        folder.chmod(0o700)
    path.write_text("## macOS and hardware\nProductVersion 15\n")
    assert new_payload("show macos version").count(b'"machine_md"') == 1 and not store.path().exists()


def test_unknown_source_invalid():
    assert recipes.validate({"budget_bytes": 1000, "sources": [{"source": "nowhere", "field": "x", "max_bytes": 100}]}) \
        == ["source 1: unknown source 'nowhere'"]
    problems = recipes.validate({"budget_bytes": 100, "sources": [
        {"source": "changes", "field": "changes"}, {"source": "runbook", "field": "changes", "max_bytes": 200},
        {"source": "summary.section", "field": "s", "max_bytes": 100}, {"source": "summary.matched", "field": "m", "max_bytes": 100}]})
    assert "source 1: max_bytes missing" in problems and "source 2: field changes used twice" in problems
    assert "source 3: summary.section needs a name (summary.section:<name>)" in problems
    assert "source 4: sections_bytes missing" in problems and any("over budget_bytes 100" in p for p in problems)
    with pytest.raises(ValueError):
        recipes.assemble("nobody")


def test_cap_cuts_text_not_json(monkeypatch):
    lines = [f"line {i} " + "é"*30 + " ghp_" + "a"*36 for i in range(200)]
    seed({"big": "\n".join(lines)})
    recipe_with(monkeypatch, {"source": "summary.section:big", "field": "big", "max_bytes": 1000},
                {"source": "summary.matched", "field": "machine_reference", "max_bytes": 120, "sections_bytes": 600})
    out = recipes.assemble("x", "big line")
    assert len(out["big"].encode()) <= 1000 and "ghp_" not in out["big"]
    kept = out["big"].split("\n")
    assert kept[0].startswith("line 0 ") and kept[-1].startswith("… (cut at 1000 bytes)")
    assert kept[:-1] == [store.mask_text(line)[0] for line in lines][:len(kept)-1]   # whole lines, masked
    ref = out["machine_reference"]
    assert len(ref["core"].encode()) <= 120 and len(ref["sections"]["big"].encode()) <= 600
    assert json.loads(json.dumps(out)) == out   # the JSON is whole


def test_empty_source_says_so(monkeypatch):
    recipe_with(monkeypatch, {"source": "journal.slice", "field": "journal", "max_bytes": 500},
                {"source": "changes", "field": "changes", "max_bytes": 500},
                {"source": "task_result:log_summary", "field": "last", "max_bytes": 500},
                {"source": "summary.matched", "field": "machine_reference", "max_bytes": 500, "sections_bytes": 500})
    out = recipes.assemble("x", "docker")
    assert out == {"journal": "(journal.slice: nothing)", "changes": "(changes: nothing)",
                   "last": "(task_result:log_summary: nothing)"}   # a structured source with nothing is left out
    assert not store.path().exists()   # reading never creates the store


def test_cache_invalidated_by_event(monkeypatch):
    seed(core="Core: first")
    recipe_with(monkeypatch, {"source": "summary.core", "field": "core", "max_bytes": 500})
    assert recipes.assemble("x")["core"] == "Core: first"
    seed(core="Core: second")   # no event: the cached read stands
    assert recipes.assemble("x")["core"] == "Core: first"
    with store.connect() as db:
        store.publish(db, "summary.built", "summary", {"host": store.local_host()})
    assert recipes.assemble("x")["core"] == "Core: second"


def test_preview_shows_sizes(monkeypatch):
    seed({"docker": "## docker\ndocker: 3 containers"}, core="Core: secret ghp_" + "b"*36)
    text = recipes.preview("lazy_answer", "is docker running")
    ref = recipes.assemble("lazy_answer", "is docker running")["machine_reference"]
    size = len(json.dumps(ref, ensure_ascii=False).encode())
    assert text.startswith("# Context preview: lazy_answer") and f"| machine_reference | summary.matched | {size} |" in text
    assert f"Total: {size} of 184000 bytes" in text and "3 containers" in text and "ghp_" not in text
    recipe_with(monkeypatch, {"source": "nowhere", "field": "x", "max_bytes": 10})
    assert "unknown source 'nowhere'" in recipes.preview("x")


def test_tool_source_runs_task_read_tools_through_the_catalog(monkeypatch):
    import lucytop.llm.tools as lucy_tools
    one = lambda source: recipes.validate({"budget_bytes": 1000, "sources": [{"source": source, "field": "t", "max_bytes": 500}]})
    assert one("tool:journal_slice") == [] and one("tool:summary") == []
    for name in ("read_pane", "preview", "providers", "read_file", "run_command", "setting", "nope"):
        assert one(f"tool:{name}") == [f"source 1: tool:{name} is not a read tool the task role holds in the catalog"], name
    monkeypatch.setitem(lucy_tools.CATALOG, "summary", lucy_tools.CATALOG["summary"]._replace(
        fn=lambda **kw: "sections ghp_" + "d"*36 + "\n" + "z"*400))
    recipe_with(monkeypatch, {"source": "tool:summary", "field": "sections", "max_bytes": 200})
    out = recipes.assemble("x")["sections"]
    assert "ghp_" not in out and len(out.encode()) <= 200 and out.startswith("sections ")
