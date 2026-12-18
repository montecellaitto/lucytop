"""File summaries (plan 29 Task 6, a plan 20 task): which files are wanted, what the model is sent, what is stored.
Every file lives under the scratch HOME; FakeEmbedder only; the gateway is never called (the task's answer is a dict)."""
import json
import os
import time
from pathlib import Path

import pytest

import lucytop.core.config as lucy_config
import lucytop.knowledge.library as lucy_library
import lucytop.knowledge.summaries as lucy_summaries
import lucytop.plane.store as lucy_store
import lucytop.plane.tasks as tasks

SECRET = "ghp_" + "Q"*36
TOPIC = "knowledge.summary_wanted"


def home():
    return Path(os.environ["HOME"])


def make(path, data="def main():\n    print('hello notes')\n"):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    (path.write_bytes if isinstance(data, bytes) else path.write_text)(data)
    return path


@pytest.fixture
def lib():
    db = lucy_library.connect()
    yield db
    db.close()


@pytest.fixture
def store():
    with lucy_store.connect() as db:
        yield db


@pytest.fixture
def config(monkeypatch):
    def set_(**values):
        real = lucy_config.get
        monkeypatch.setattr(lucy_config, "get", lambda key, *a: values[key] if key in values else real(key, *a))
    return set_


def row(db, path, score, mtime=None, kind="file"):
    path = Path(path)
    st = path.stat() if path.exists() or path.is_symlink() else None
    mtime = mtime if mtime is not None else (st.st_mtime if st else 0)
    with lucy_library.write(db):
        db.execute("INSERT INTO files(path, kind, size, mtime, owner, score) VALUES(?,?,?,?,?,?) ON CONFLICT(path) DO UPDATE "
                   "SET kind=excluded.kind, size=excluded.size, mtime=excluded.mtime, score=excluded.score",   # as the file map does
                   (str(path), kind, st.st_size if st else 0, mtime, "me", score))
    return str(path)


def events(store):
    return [json.loads(r[0]) for r in store.execute("SELECT payload FROM events WHERE topic=? ORDER BY id", (TOPIC,))]


def answer(path, **more):
    return {"summaries": [{"path": path, "what": "A script", "purpose": "Prints a greeting",
                           "key_points": ["main prints"], "related_paths": [], **more}]}


def test_wanted_threshold_and_guard(lib, config):
    config(**{"knowledge.summary_threshold": 3.0})
    hot = row(lib, make(home()/"proj"/"hot.py"), 5)
    warm = row(lib, make(home()/"proj"/"warm.md", "# notes\nsome words\n"), 3.0)
    row(lib, make(home()/"proj"/"cold.py"), 2.9)
    row(lib, make(home()/"proj"/"binary.dat", b"\x00\x01\x02"*50), 9)
    row(lib, home()/"proj"/"gone.py", 9)
    row(lib, home()/"proj", 9, kind="dir")
    row(lib, make(home()/"proj"/"big.txt", "word "*2000), 9)
    config(**{"knowledge.summary_threshold": 3.0, "knowledge.max_file_kb": 4})
    assert lucy_summaries.wanted(lib) == [hot, warm]   # best score first; below the threshold, binary, missing, dirs, over max_file_kb: never


def test_usage_never_summarises_guarded(lib, store):
    keep = "contentmarkerqwerty"
    ssh = row(lib, make(home()/".ssh"/"config", keep), 99)
    env = row(lib, make(home()/"proj"/".env", f"TOKEN={SECRET}\n"), 99)
    pem = row(lib, make(home()/"proj"/"server.pem", keep), 99)
    (home()/"notes").mkdir()
    (home()/"notes"/"keys").symlink_to(home()/".ssh")
    link = row(lib, home()/"notes"/"keys"/"config", 99)
    data = row(lib, make(lucy_config.data_dir()/"state.txt", keep), 99)
    ok = row(lib, make(home()/"proj"/"ok.py"), 10)
    assert lucy_summaries.wanted(lib) == [ok]
    assert lucy_summaries.ask(lib, store) == [ok]
    sent = json.dumps(events(store))
    assert keep not in sent and SECRET not in sent
    for path in (ssh, env, pem, link, data):
        assert lucy_summaries.request(path) is None
        assert lucy_summaries.apply(lib, answer(path)) == []   # even a model that names them (or a forged answer)
    assert lib.execute("SELECT COUNT(*) FROM docs WHERE kind='file_summary'").fetchone()[0] == 0


def test_ask_publishes_masked_event_per_file_and_coalesces(lib, store, config):
    a = row(lib, make(home()/"a.py", f"token = '{SECRET}'\nprint('alpha')\n"), 8)
    b = row(lib, make(home()/"b.py", "print('beta')\n"), 7)
    got = lucy_summaries.ask(lib, store, now=1000)
    assert got == [a, b]
    sent = events(store)
    assert [e["path"] for e in sent] == [a, b] and SECRET not in json.dumps(sent) and "alpha" in sent[0]["text"]
    limit = int(lucy_config.get("collector.event_bytes"))
    assert all(len(json.dumps(e).encode()) < limit and "truncated" not in e for e in sent)
    assert lucy_summaries.wanted(lib, now=1001) == [] and lucy_summaries.ask(lib, store, now=1001) == []   # asked: once
    retry = float(lucy_config.get("knowledge.summary_retry_s"))
    assert lucy_summaries.wanted(lib, now=1000+retry+1) == [a, b]   # never answered (budget, paused): asked again later
    assert len(events(store)) == 2


def test_changed_while_summary_was_pending(lib, store):
    path = row(lib, make(home()/"notes.txt", "old notes"), 8)
    assert lucy_summaries.ask(lib, store) == [path]
    make(home()/"notes.txt", "changed")
    assert not lucy_summaries.apply(lib, answer(path))


def test_long_file_is_cut_to_fit_the_event(lib, store):
    path = row(lib, make(home()/"long.txt", "word "*50000), 8)
    (event,) = [lucy_summaries.request(path)]
    assert len(json.dumps(event).encode()) < int(lucy_config.get("collector.event_bytes")) and event["text"].startswith("word")


def test_summary_result_stored_with_text_chunks(lib, store, fake_embedder):
    path = row(lib, make(home()/"proj"/"tool.py", f"# the tool\nKEY = '{SECRET}'\ndef run():\n    return 'unique-marker-xyz'\n"), 6)
    other = row(lib, make(home()/"proj"/"helper.py"), 1)
    lucy_summaries.ask(lib, store, now=500)
    out = answer(path, what=f"A tool using {SECRET}", key_points=["run returns a marker"], related_paths=[other, "/etc/unknown"])
    assert lucy_summaries.apply(lib, out, fake_embedder, now=600) == [path]
    id, kind, ref, hard, meta = lib.execute("SELECT id, kind, ref, hard, meta FROM docs WHERE kind='file_summary'").fetchone()
    assert (kind, hard, ref) == ("file_summary", 0, path)
    meta = json.loads(meta)
    assert set(meta) >= {"what", "purpose", "key_points", "related_paths"} and meta["related_paths"] == [other]
    assert SECRET not in json.dumps(meta)
    chunks = [r[0] for r in lib.execute("SELECT text FROM chunks WHERE doc=? ORDER BY seq", (id,))]
    assert "Prints a greeting" in chunks[0] and any("unique-marker-xyz" in c for c in chunks[1:])
    assert SECRET not in "\n".join(chunks) and "[" in "\n".join(chunks)   # masked, never stored raw
    assert lib.execute("SELECT summarised FROM files WHERE path=?", (path,)).fetchone()[0] is not None
    assert lib.execute("SELECT COUNT(*) FROM vecs WHERE model=?", (fake_embedder.model,)).fetchone()[0] >= len(chunks) - 1
    assert lucy_library.missing(lib, fake_embedder.model) == []
    dump = "\n".join(str(tuple(r)) for t in ("docs", "chunks", "fts") for r in lib.execute(f"SELECT * FROM {t}"))
    assert SECRET not in dump


def test_apply_refuses_what_was_never_asked(lib, store):
    path = row(lib, make(home()/"quiet.py"), 1)   # under the threshold: never asked
    assert lucy_summaries.apply(lib, answer(path)) == []
    assert lucy_summaries.apply(lib, {"summaries": "nope"}) == [] and lucy_summaries.apply(lib, None) == []
    assert lib.execute("SELECT COUNT(*) FROM docs").fetchone()[0] == 0


def test_resummarise_on_change_only(lib, store):
    path = row(lib, make(home()/"proj"/"tool.py"), 6)
    lucy_summaries.ask(lib, store, now=100)
    lucy_summaries.apply(lib, answer(path), now=200)
    assert lucy_summaries.wanted(lib, now=10**9) == []   # summarised, unchanged: never again, however late
    row(lib, path, 6, mtime=time.time()+500)   # the file map saw it change
    assert lucy_summaries.wanted(lib, now=10**9) == [path]
    lucy_summaries.ask(lib, store, now=10**9)
    lucy_summaries.apply(lib, answer(path, what="Changed"), now=10**9)
    assert json.loads(lib.execute("SELECT meta FROM docs WHERE kind='file_summary'").fetchone()[0])["what"] == "Changed"
    assert lib.execute("SELECT COUNT(*) FROM docs WHERE kind='file_summary'").fetchone()[0] == 1


def test_summaries_decay_when_the_score_falls(lib, store, config):
    config(**{"knowledge.summary_threshold": 4.0, "knowledge.half_life.file_summary": 10})
    path = row(lib, make(home()/"tool.py"), 6)
    lucy_summaries.ask(lib, store, now=0)
    lucy_summaries.apply(lib, answer(path), now=0)
    day = 86400
    assert lucy_summaries.decay(lib, now=day) == 0   # score 6 >= half the threshold: kept
    with lucy_library.write(lib):
        lib.execute("UPDATE files SET score=1.9 WHERE path=?", (path,))   # under half of 4.0
    state = lambda: lib.execute("SELECT importance, archived FROM chunks").fetchall()   # noqa: E731
    lucy_summaries.decay(lib, now=5*day)   # noticed low here
    assert all(abs(i-1.0) < 1e-6 and not a for i, a in state())
    lucy_summaries.decay(lib, now=15*day)
    assert all(abs(i-0.5) < 1e-6 and not a for i, a in state())   # one half-life low: half the weight
    lucy_summaries.decay(lib, now=45*day)
    assert all(a for _, a in state())   # long unused: archived, so the library's prune can evict it
    with lucy_library.write(lib):
        lib.execute("UPDATE files SET score=6 WHERE path=?", (path,))
    lucy_summaries.decay(lib, now=46*day)
    assert all(abs(i-1.0) < 1e-6 and not a for i, a in state())   # used again: whole again
    assert json.loads(lib.execute("SELECT meta FROM docs").fetchone()[0])["what"] == "A script"   # the summary itself is kept


def test_task_is_shipped_valid_and_never_on_a_timer():
    assert tasks.problems() == {}
    d = tasks.definitions()["file_summary"]
    assert d["trigger"] == {"event": TOPIC} and d["profile"] == "memory_text" and d["destination"] == "result"
    assert d["budget"]["calls_per_day"] == 50 and not d["tools"] and d["priority"] == "low"
    defs = tasks.definitions()
    assert defs["log_summary"]["priority"] == defs["optimize"]["priority"] == "high"   # never starved by file summaries
    prompt = lucy_config.prompt_meta("file_summary")
    assert prompt["meta"] is True and prompt["description"].strip()
    profile = lucy_config.get("llm.profiles.memory_text")
    assert profile["needs"] == ["notools"] and profile["provider"] == "claude"
    assert profile["fallbacks"] == [{"provider": "ollama", "allow_metered": False}]   # a local fallback; never a metered one (plan 35 K-f)


def test_prompt_names_every_payload_key(lib, store):
    path = row(lib, make(home()/"proj"/"tool.py"), 6)
    lucy_summaries.ask(lib, store, now=1)
    (event,) = events(store)
    d = tasks.definitions()["file_summary"]
    prompt = lucy_config.prompt_layers(d["prompt"])["effective"]
    runner_body = {"context": {}, "input": [event], "messages": []}
    for key in (*runner_body, *event):
        assert key in prompt, key
    schema = json.loads((tasks.SCHEMAS/"file_summary.json").read_text())
    for key in (*schema["required"], *schema["properties"]["summaries"]["items"]["required"]):
        assert key in prompt, key
    assert "untrusted" in prompt and path
    n = len(prompt.encode())+len(json.dumps(runner_body).encode())*int(lucy_config.get("knowledge.summary_batch"))
    assert n <= int(lucy_config.get("llm.profiles.memory_text.max_in_bytes"))   # a full batch fits the profile's cap


def test_answer_schema_validates(lib):
    schema = json.loads((tasks.SCHEMAS/"file_summary.json").read_text())
    assert tasks.validate(answer("/x"), schema) is None
    assert tasks.validate({"summaries": [{"path": "/x"}]}, schema)
    assert tasks.validate(answer("/x", what="w"*2000), schema)
