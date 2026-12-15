"""Fluid memories (plan 29 Task 8, design 26 §4.5 and §6a.2-6a.5): the owner's remember writes directly; experience
items are candidates by RAG novelty (few similar soft items, far from every cluster centroid) or reinforce the nearest
memory; a model's proposal is a draft that becomes a memory only through an owner door (actions); asks are capped.
Scratch HOME store and a FakeEmbedder over a NumpyEngine; tasks run through a scripted gateway (no provider)."""
import json
import math
import time

import pytest

import lucytop.core.config as lucy_config
import lucytop.llm.gateway as lucy_llm
import lucytop.plane.actions as actions
import lucytop.plane.store as lucy_store
import lucytop.plane.tasks as tasks
from lucytop.knowledge import memory
from lucytop.knowledge.engine import NumpyEngine

SECRET = "ghp_" + "a"*36
BASE = "nginx restarts after the config reload fails on port 443 every morning"


@pytest.fixture
def db():
    with lucy_store.connect() as db:
        yield db


@pytest.fixture
def engine(fake_embedder):
    return NumpyEngine(fake_embedder.model, fake_embedder.dim)


def item(engine, emb, id, text, kind="journal", hard=False, at=None, **more):
    """Embed one experience item into the engine (as the librarian does) and return it as candidate() takes it."""
    at = time.time() if at is None else at
    vec = emb.embed([text])[0]
    engine.add([id], vec[None, :], [{"kind": kind, "at": at, "hard": hard}])
    return {"id": id, "kind": kind, "text": text, "vec": vec, "hard": hard, "at": at, "ref": f"journal:{id}", **more}


def variant(i):
    words = BASE.split()
    words[(i*3) % len(words)] = f"variant{i}"
    return " ".join(words)


def distinct(i):
    return " ".join(f"w{i}x{j}" for j in range(8))


def runs(db, name):
    return [r for r in tasks.runs(db, name)]


class Call:
    def __init__(self, result):
        self.result = result

    def poll(self):
        return self.result

    def cancel(self):
        pass


@pytest.fixture
def no_auto(settings):
    """The Decision path alone: the automatic-memory gate off (memory.auto.enabled false), as the tests written before
    it expect; the gate's own tests are at the end."""
    settings(memory__auto__enabled=False)


@pytest.fixture
def gateway(monkeypatch):
    """The task runner with the shipped tasks.yaml and a scripted gateway that records each call in llm_calls (so the
    daily budget counts it). gateway.answer(body) sets what every call returns."""
    calls, answer = [], [{"memories": []}]

    def start(d, run, prompt, payload):
        calls.append({"run": run, "name": d["profile"], "payload": json.loads(payload)})
        with lucy_store.connect() as db, db:
            db.execute("INSERT INTO llm_calls(at,role,provider,in_bytes,outcome,task) VALUES(?,?,?,?,?,?)",
                       (time.time(), "background", "claude", len(payload), "ok", run))
        return Call(lucy_llm.Result(json.dumps(answer[0]), {"in_bytes": len(payload), "out_bytes": 10, "truncated": False},
                                    "claude", None, 5, "ok", ""))
    monkeypatch.setattr(tasks, "_start", start)
    runner = tasks.Runner("h")
    runner.calls, runner.answer = calls, lambda body: answer.__setitem__(0, body)
    return runner


def test_remember_direct_write_embedded_later(db, engine, fake_embedder):
    mid = memory.remember("the owner prefers dark mode in every app", source="owner")
    row = memory.get(db, mid)
    assert row["text"] == "the owner prefers dark mode in every app" and row["status"] == "active"
    assert row["form"] == "episode" and row["explicit"] == 1 and row["hard"] == 0 and row["sources"] == ["owner"]
    assert tuple(db.execute("SELECT kind, source FROM journal WHERE text LIKE '%dark mode%'").fetchone()) == ("finding", "user")
    assert "memory:"+mid not in engine.ids()          # written at once, embedded by the librarian on its next pass
    assert memory.index(db, engine, fake_embedder) == 1
    assert "memory:"+mid in engine.ids() and engine.meta("memory:"+mid)["kind"] == "memory"
    assert memory.index(db, engine, fake_embedder) == 0
    assert memory.clusters(db)                         # it joined (started) a cluster


def test_remember_masks_secrets_and_checks_its_input(db):
    mid = memory.remember(f"deploy with token={SECRET}", form="relation", pinned=True)
    row = memory.get(db, mid)
    assert SECRET not in json.dumps(row) and row["pinned"] == 1 and row["form"] == "relation"
    assert SECRET not in json.dumps([list(r) for r in db.execute("SELECT * FROM journal")])
    with pytest.raises(ValueError):
        memory.remember("x", form="poem")
    with pytest.raises(ValueError):
        memory.remember("   ")


def test_forget_archives_never_deletes(db, engine, fake_embedder):
    mid = memory.remember("the backup disk is called Ark")
    memory.index(db, engine, fake_embedder)
    memory.forget(mid)
    row = memory.get(db, mid)
    assert row["status"] == "archived" and row["text"] == "the backup disk is called Ark"
    assert db.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == 1
    memory.index(db, engine, fake_embedder)
    assert "memory:"+mid not in engine.ids()           # archived memories are not candidates' neighbours any more
    with pytest.raises(ValueError):
        memory.forget("m:nope")


def test_decay_at_read_time_pinned_and_hard_never(db):
    now = time.time()
    a, b = memory.remember("fades"), memory.remember("stays", pinned=True)
    with db:
        db.execute("UPDATE memories SET explicit=0, half_life=10, last_used=? WHERE id IN (?,?)", (now-10*86400, a, b))
    assert memory.strength(memory.get(db, a), now) == pytest.approx(0.5, rel=1e-3)
    assert memory.strength(memory.get(db, b), now) == pytest.approx(1.0)
    memory.pin(a, now=now)   # frozen at its decayed value: pinning never un-decays (design 33 §F.2, I9)
    assert memory.strength(memory.get(db, a), now) == pytest.approx(0.5, rel=1e-3)
    assert memory.strength(memory.get(db, a), now+365*86400) == pytest.approx(0.5, rel=1e-3)


def test_novel_item_queues_propose(db, engine, fake_embedder, no_auto):
    it = item(engine, fake_embedder, "j1", f"the owner moved the photo library to the external disk token={SECRET}")
    assert memory.candidate(it, db=db, engine=engine) == "novel"
    (run,) = runs(db, "memory_propose")
    assert run["state"] == "queued"
    payload = json.loads(db.execute("SELECT payload FROM events WHERE topic='memory.novel'").fetchone()[0])
    assert "photo library" in payload["text"] and SECRET not in json.dumps(payload) and payload["ref"] == "journal:j1"
    assert db.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == 0   # nothing written by the candidate itself
    it2 = item(engine, fake_embedder, "j2", distinct(2))
    assert memory.candidate(it2, db=db, engine=engine) == "novel"
    assert len(runs(db, "memory_propose")) == 1            # coalesced into the queued run (both items are its input)


def test_model_proposal_becomes_memory_only_on_owner_approval(db, engine, fake_embedder, gateway, no_auto):
    keep = memory.remember("the photo library lives on the Ark disk")
    it = item(engine, fake_embedder, "j1", "the owner moved the photo library to the external disk")
    memory.candidate(it, db=db, engine=engine)
    gateway.answer({"memories": [{"text": f"Photos moved to the external disk token={SECRET}", "form": "episode",
                                  "links": [{"kind": "supports", "to": keep}, {"kind": "about", "to": "m:none"}]}]})
    gateway.step(db)
    gateway.step(db)
    assert gateway.calls and "photo library" in json.dumps(gateway.calls[0]["payload"])
    assert runs(db, "memory_propose")[0]["state"] == "done"
    assert db.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == 1    # a model's text is a draft, not a memory
    (a,) = actions.listing(db, kinds=("memory",))
    assert a.state == "proposed" and SECRET not in json.dumps(a.payload)
    with pytest.raises(ValueError):
        actions.decide(db, a.id, "approve", "task")       # only an owner door decides
    actions.decide(db, a.id, "approve", "control")
    new = [r for r in memory.listing(db) if r["id"] != keep]
    assert len(new) == 1 and new[0]["text"].startswith("Photos moved") and new[0]["explicit"] == 0
    assert "task:memory_propose" in new[0]["sources"] and "journal:j1" in new[0]["sources"]
    assert [(l["dst"], l["kind"]) for l in memory.links(db, new[0]["id"])] == [(keep, "supports")]   # unknown target dropped


def test_rejected_proposal_writes_nothing(db, engine, fake_embedder, gateway, no_auto):
    memory.candidate(item(engine, fake_embedder, "j1", distinct(1)), db=db, engine=engine)
    gateway.answer({"memories": [{"text": "something new", "form": "episode", "links": []}]})
    gateway.step(db)
    gateway.step(db)
    (a,) = actions.listing(db, kinds=("memory",))
    actions.decide(db, a.id, "reject", "control")
    assert db.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == 0


def test_similar_item_reinforces(db, engine, fake_embedder):
    mid = memory.remember(BASE)
    with db:
        db.execute("UPDATE memories SET strength=0.5, last_used=? WHERE id=?", (time.time()-3*3600, mid))   # spaced use
    memory.index(db, engine, fake_embedder)
    for i in range(3):
        item(engine, fake_embedder, f"s{i}", variant(i))
    it = item(engine, fake_embedder, "j9", variant(7))
    assert memory.candidate(it, db=db, engine=engine) == "reinforced"
    row = memory.get(db, mid)
    assert row["uses"] == 1 and row["strength"] > memory.accessibility({**row, "strength": 0.5, "last_used": time.time()-3*3600}) \
        and "journal:j9" in row["sources"]
    assert not runs(db, "memory_propose")


def test_close_to_a_memory_is_not_novel_even_without_neighbours(db, engine, fake_embedder):
    mid = memory.remember(BASE)
    memory.index(db, engine, fake_embedder)
    assert memory.candidate(item(engine, fake_embedder, "j1", variant(1)), db=db, engine=engine) == "reinforced"
    assert memory.get(db, mid)["uses"] == 1 and not runs(db, "memory_propose")


def test_hard_items_never_candidates(db, engine, fake_embedder):
    mid = memory.remember(BASE)
    memory.index(db, engine, fake_embedder)
    for text in (distinct(1), variant(1), "from now on always use zsh"):
        assert memory.candidate(item(engine, fake_embedder, text[:8], text, kind="manual", hard=True), db=db,
                                engine=engine) is None
    assert not runs(db, "memory_propose") and memory.get(db, mid)["uses"] == 0
    assert db.execute("SELECT COUNT(*) FROM memory_asks").fetchone()[0] == 0


def test_novelty_budget_on_empty_store(db, engine, fake_embedder, gateway, no_auto):
    """The first days: everything is novel. memory_propose stays within its daily budget and records skipped: budget
    once; the rest of the day's novel items wait in one queued run at most (nothing floods)."""
    budget = tasks.definitions()["memory_propose"]["budget"]["calls_per_day"]
    gateway.answer({"memories": []})
    for i in range(budget+10):
        assert memory.candidate(item(engine, fake_embedder, f"n{i}", distinct(i)), db=db, engine=engine) == "novel"
        gateway.step(db)
        gateway.step(db)
    assert len(gateway.calls) == budget
    got = [(r["state"], r["error"]) for r in runs(db, "memory_propose")]
    assert got.count(("skipped", "budget")) == 1 and sum(s == "queued" for s, _ in got) <= 1


def test_ask_on_preference_pattern(db, engine, fake_embedder):
    now = time.time()
    it = item(engine, fake_embedder, "p1", f"from now on use zsh for every script token={SECRET}", voice="lazy")
    assert memory.candidate(it, db=db, engine=engine, now=now) == "asked"
    (ask,) = memory.asks(db)
    assert ask["voice"] == "lazy" and "zsh" in ask["text"] and SECRET not in ask["text"]
    assert ask["expires"] == pytest.approx(now+lucy_config.get("memory.ask_ttl_hours")*3600)
    assert not runs(db, "memory_propose")                 # asked instead of recorded silently
    for i in range(5):                                     # capped per day
        memory.candidate(item(engine, fake_embedder, f"p{i+2}", f"I prefer tabs {distinct(i)}"), db=db, engine=engine,
                         now=now)
    assert len(memory.asks(db)) == lucy_config.get("memory.asks_per_day")
    memory.dismiss_ask(ask["id"])
    mid = memory.remember("uses zsh for scripts", ask=memory.asks(db)[0]["id"])
    states = sorted(r[0] for r in db.execute("SELECT state FROM memory_asks"))
    assert states.count("dismissed") == 1 and states.count("answered") == 1 and memory.get(db, mid)


def test_ask_on_unverified_action_and_on_correction(db, engine, fake_embedder, no_auto):
    now = time.time()
    act = item(engine, fake_embedder, "a1", "restarted the colima daemon to free memory", action=True)
    assert memory.candidate(act, db=db, engine=engine, now=now) == "asked"   # novel action, no effect seen
    with db:
        db.execute("INSERT INTO changes VALUES('h','workloads',?,'changed','colima','up','restarted')", (now+5,))
    act2 = item(engine, fake_embedder, "a2", "restarted the colima daemon again to free memory", action=True, at=now)
    assert memory.candidate(act2, db=db, engine=engine, now=now+60) == "novel"   # effect verified: recorded
    memory.remember(BASE)
    memory.index(db, engine, fake_embedder)
    fix = item(engine, fake_embedder, "c1", "actually " + variant(2))
    assert memory.candidate(fix, db=db, engine=engine, now=now) == "asked"
    assert len(memory.asks(db)) == 2


def test_links_followed_by_recall_expand(db):
    """recall(expand=1) follows memory_links one hop through memory.expand (Task 7 calls it); archived ends and
    two-hop neighbours are not followed."""
    a, b, c, d = (memory.remember(t) for t in ("docker network setup", "bridge net 172.18", "dns via colima", "old vpn"))
    memory.link(a, b, "part_of", roles=f"{{in: docker}} token={SECRET}")
    memory.link(b, c, "follows")
    memory.link(a, d, "about")
    memory.forget(d)
    hits = memory.expand(db, [{"id": "memory:"+a, "kind": "memory", "score": 0.9}])
    assert [h["id"] for h in hits] == ["memory:"+a, "memory:"+b]
    assert hits[1]["why"] == "link" and hits[1]["text"] == "bridge net 172.18" and hits[1]["score"] < 0.9
    (l,) = memory.links(db, a, active=False)[:1]
    assert l["roles"].startswith(f"{a} part_of {b} {{in: docker}}") and SECRET not in l["roles"]   # a statement
    import lucytop.knowledge.grammar as lucy_grammar
    st = lucy_grammar.parse(memory.links(db, b)[0]["roles"])
    assert st.formal() and (st.subj, st.rel, st.obj) == (b, "follows", c)
    with pytest.raises(ValueError):
        memory.link(a, b, "likes")
    with pytest.raises(ValueError):
        memory.link(a, "m:nope", "about")
    assert memory.expand(db, [{"id": "chunk:1", "kind": "manual", "score": 1}]) == [{"id": "chunk:1", "kind": "manual", "score": 1}]


def test_leader_clustering_joins_close_memories(db, engine, fake_embedder):
    a, b, c = memory.remember(BASE), memory.remember(variant(1)), memory.remember(distinct(1))
    memory.index(db, engine, fake_embedder)
    groups = sorted(sorted(g["members"]) for g in memory.clusters(db).values())
    assert sorted([a, b]) in groups and [c] in groups


def test_thresholds_read_per_space(db, engine, fake_embedder, settings):
    """Plan 35 K-c (design 38 §3.3): the cosine thresholds are read per embedding space (`fast`), values unchanged; the
    old flat keys stay a fallback, so a personal override made before the move keeps working, and the owner's per-space
    value wins over it."""
    import lucytop.knowledge.mind as lucy_mind
    old = {"novel_similarity": 0.75, "novel": 0.72, "join": 0.80, "merge_similarity": 0.85, "fragment_split": 0.6}
    for name, value in old.items():
        assert math.isclose(lucy_config.get(f"memory.thresholds.fast.{name}"), value), name
        assert math.isclose(memory.threshold(name), value), name
    assert math.isclose(lucy_config.get("mind.thresholds.fast.similar"), 0.75)
    assert math.isclose(lucy_mind.threshold("similar"), 0.75)
    assert 0 < lucy_mind.threshold("jump_similar") <= 1
    settings(**{"memory.join": 0.9, "mind.similar": 0.5})            # an old flat override: still read
    assert memory.threshold("join") == 0.9 and lucy_mind.threshold("similar") == 0.5
    settings(**{"memory.thresholds.fast.join": 0.4})                   # the per-space value wins over it
    assert memory.threshold("join") == 0.4
    settings(**{"memory.thresholds.fast.join": -1.0, "memory.join": 0.80})
    a, b = memory.remember(BASE), memory.remember(distinct(1))         # read where used: everything joins one cluster
    memory.index(db, engine, fake_embedder)
    assert [sorted(g["members"]) for g in memory.clusters(db).values()] == [sorted([a, b])]
    with pytest.raises(KeyError):
        memory.threshold("no_such_threshold")


def test_novel_event_fits_the_event_cap_with_every_key(db, engine, fake_embedder, no_auto):
    """Review I2: a maximal item (item_chars of non-ASCII text) with context_memories long near memories still publishes
    a whole {id, kind, ref, text, at, near} object under collector.event_bytes, and the model gets those keys."""
    for i in range(lucy_config.get("memory.context_memories")):
        memory.remember(" ".join(f"m{i}w{j}" for j in range(240))[:1200])
    memory.index(db, engine, fake_embedder)
    text = " ".join(f"ünï{j}çødé" for j in range(400))[:lucy_config.get("memory.item_chars")]
    assert len(text) == lucy_config.get("memory.item_chars")
    assert memory.candidate(item(engine, fake_embedder, "big", text, ref="journal:big"), db=db, engine=engine) == "novel"
    raw = db.execute("SELECT payload FROM events WHERE topic='memory.novel'").fetchone()[0]
    assert len(raw.encode()) <= lucy_config.get("collector.event_bytes")
    payload = json.loads(raw)
    assert set(payload) == {"id", "kind", "ref", "text", "at", "near"} and payload["ref"] == "journal:big"
    assert payload["text"] and text.startswith(payload["text"]) and all(set(n) == {"id", "text"} for n in payload["near"])
    (run,) = runs(db, "memory_propose")
    (got,) = tasks._input(db, run["input"])["input"]
    assert set(got) == {"id", "kind", "ref", "text", "at", "near"}


def test_memory_actions_only_at_owner_doors_never_through_lucy(db):
    """Review I3: like commands, a memory proposal is never approved through Lucy's approve (door lucy-prompt)."""
    a = actions.propose(db, "memory", "remember: x", "safe", "task:memory_propose",
                        {"op": "add", "text": "model-written text", "form": "episode", "links": [], "sources": []})
    with pytest.raises(ValueError, match="approve memories in Lucy Control"):
        actions.decide(db, a, "approve", "lucy-prompt")
    assert actions.get(db, a).state == "proposed" and db.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == 0
    actions.decide(db, a, "approve", "lazy")                 # an owner door
    assert db.execute("SELECT text FROM memories").fetchone()[0] == "model-written text"


# Doc 51 mechanism 4: two numbers per memory (accessibility, confidence) replace strength and the maturity counters -----

def test_promote_repeated_then_established(db):
    """Confidence starts at its writer's prior and moves only with evidence (succeed) or the owner's word (remember,
    pin); repetition and use never move it, they move accessibility."""
    prior = lucy_config.get("memory.confidence_prior")
    mid = memory.remember(BASE, source="lucy")
    assert memory.confidence(memory.get(db, mid)) == prior["voice"]
    for k in range(5):   # repeated, spaced use: accessible, never surer
        memory.reinforce(db, mid, f"journal:{k}", now=time.time()+k*3*86400)
        memory.use(db, mid, now=time.time()+k*3*86400+1)
    row = memory.get(db, mid)
    assert memory.confidence(row) == prior["voice"] and row["uses"] == 10 and row["half_life"] > lucy_config.get("memory.access_half_life_days")
    up = memory.succeed(mid, True, db=db)
    assert memory.confidence(memory.get(db, mid)) > prior["voice"] and up == memory.maturity_of(memory.get(db, mid)["confidence"])
    memory.succeed(mid, False, db=db)
    memory.succeed(mid, False, db=db)
    assert memory.confidence(memory.get(db, mid)) < prior["voice"]   # evidence lowers it too
    memory.pin(mid, db=db, source="owner")                           # the owner's word
    assert memory.confidence(memory.get(db, mid)) == prior["owner"]
    owner = memory.remember("the owner says the NAS is called Ark", source="owner")
    row = memory.get(db, owner)
    assert memory.confidence(row) == prior["owner"] and row["hints"]["said"]   # the owner's words carry their date
    approved = memory.carry(db, {"text": "the archive disk holds the photo library", "form": "episode", "sources": ["task:memory_propose"]}).split()[-1]
    row = memory.get(db, approved)   # principle 5: the owner's approval is the owner's word (confidence only, never explicit)
    assert memory.confidence(row) == prior["owner"] and not row["explicit"]
    assert memory.succeed("nope", True, db=db) is None
    memory.forget(mid)
    assert memory.succeed(mid, True, db=db) is None   # archived: untouched


@pytest.mark.parametrize("gap_hours,spaced", [(0, False), (72, True)])
def test_accessibility_rises_with_spaced_use(db, gap_hours, spaced):
    """A use right after the last adds almost nothing (massed); a spaced one adds and lengthens the half-life. Between
    uses accessibility only decays."""
    t0 = time.time()
    mid = memory.remember(BASE, source="lucy", now=t0)
    with db:
        db.execute("UPDATE memories SET strength=0.5 WHERE id=?", (mid,))
    before = memory.get(db, mid)
    at = t0+gap_hours*3600
    was = memory.accessibility(before, at)
    got = memory.use(db, mid, now=at)
    after = memory.get(db, mid)
    assert (got-was > 0.05) == spaced and (after["half_life"] > before["half_life"]) == spaced
    later = [memory.accessibility(after, at+d*86400) for d in (0, 1, 30)]
    assert later == sorted(later, reverse=True)


def test_verified_effect_counts_a_success(db, engine, fake_embedder):
    """An action item that reinforces a memory and whose effect the collector saw (a change on something it mentions,
    within memory.effect_window) is evidence: a verified success raises the memory's confidence."""
    mid = memory.remember(BASE, source="lucy")
    memory.index(db, engine, fake_embedder)
    was = memory.confidence(memory.get(db, mid))
    now = time.time()
    with db:
        db.execute("INSERT INTO changes(job, at, label, after) VALUES('system_jobs', ?, 'nginx', 'restarted')", (now+5,))
    it = item(engine, fake_embedder, "a1", variant(1), at=now, action=True)
    assert memory.candidate(it, db=db, engine=engine, now=now) == "reinforced"
    row = memory.get(db, mid)
    assert (row["uses"], row["successes"]) == (1, 1) and memory.confidence(row) > was
    it = item(engine, fake_embedder, "a2", variant(2), at=now+10_000, action=True)   # no change after it: no success
    assert memory.candidate(it, db=db, engine=engine, now=now+10_000) == "reinforced"
    assert memory.get(db, mid)["successes"] == 1 and memory.confidence(memory.get(db, mid)) == memory.confidence(row)


def test_promote_never_demotes():
    """The old read paths' maturity is read off confidence (the counters are retired): repetition never promotes."""
    for conf, level in [(0.95, "established"), (0.8, "established"), (0.6, "repeated"), (0.2, "unverified")]:
        assert memory.promote({"confidence": conf, "hard": 0, "sources": "[]", "uses": 99}) == level == memory.maturity_of(conf)


# Automatic memories (owner: "make small memories or highly unique memories automatic"; "no cap on memories") ----------

def long_distinct(i, n=36):
    """A long (> memory.auto.max_chars), novel text sharing no token with any other i."""
    return " ".join(f"word{i}x{j}" for j in range(n))


def proposals(db):
    return actions.listing(db, kinds=("memory",))


def test_auto_small_kept_without_decision(db, engine, fake_embedder):
    """A small novel item is kept as it is: no model call, no Decision; soft, source auto with provenance, never pinned,
    normal decay, masked, journaled and narrated from config/data/narratives.yaml (a thought in --thoughts)."""
    import lucytop.knowledge.monologue as lucy_monologue
    text = f"the owner moved the photo library to the Ark disk token={SECRET}"
    assert memory.candidate(item(engine, fake_embedder, "j1", text), db=db, engine=engine) == "remembered"
    (row,) = memory.listing(db)
    assert row["sources"] == ["auto", "journal:j1"] and row["hints"]["auto"] == "small" and row["history"][0]["op"] == "auto"
    assert row["pinned"] == 0 and row["explicit"] == 0 and row["hard"] == 0
    assert row["half_life"] == lucy_config.get("memory.access_half_life_days")      # decays like any memory
    assert row["text"].startswith("the owner moved the photo library") and SECRET not in json.dumps(row)
    assert not runs(db, "memory_propose") and not proposals(db)
    assert db.execute("SELECT COUNT(*) FROM events WHERE topic='memory.novel'").fetchone()[0] == 0
    said, refs = db.execute("SELECT text, refs FROM journal WHERE source='librarian' AND kind='finding'").fetchone()
    assert said.startswith("remembered: the owner moved") and f"(small, {row['id']})" in said and SECRET not in said
    assert json.loads(refs)["memory"] == row["id"] and json.loads(refs)["monologue"] == "narrator"
    assert any("remembered: the owner moved" in t for t in lucy_monologue.thoughts(state=db, mind_db=None))
    assert memory.auto_recent(db, 0)[0]["id"] == row["id"]
    assert db.execute("SELECT COUNT(*) FROM events WHERE topic='memory.auto'").fetchone()[0] == 1


def test_auto_unique_kept(db, engine, fake_embedder, gateway):
    """A long, highly unique item (best cosine to every memory and soft item at most memory.auto.max_similar) goes to
    memory_propose flagged unique, and the text the model writes is kept directly: no Decision."""
    keep = memory.remember("the backup disk is called Ark")
    memory.index(db, engine, fake_embedder)
    text = long_distinct(1)
    assert len(text) > lucy_config.get("memory.auto.max_chars")
    assert memory.candidate(item(engine, fake_embedder, "j1", text), db=db, engine=engine) == "novel"
    payload = json.loads(db.execute("SELECT payload FROM events WHERE topic='memory.novel'").fetchone()[0])
    assert payload["auto"] == "unique"
    gateway.answer({"memories": [{"text": "The owner keeps word1 notes", "form": "episode", "item": "j1",
                                  "links": [{"kind": "about", "to": keep}]},
                                 {"text": "A second memory from the same item", "form": "episode", "item": "j1", "links": []}]})
    gateway.step(db)
    gateway.step(db)
    new = [r for r in memory.listing(db) if r["id"] != keep]
    assert len(new) == 1 and new[0]["text"] == "The owner keeps word1 notes" and new[0]["hints"]["auto"] == "unique"
    assert new[0]["sources"][:2] == ["auto", "task:memory_propose"] and new[0]["pinned"] == 0
    assert [(l["dst"], l["kind"]) for l in memory.links(db, new[0]["id"])] == [(keep, "about")]
    (a,) = proposals(db)   # one automatic memory per unique item: the second one is a Decision as before
    assert a.state == "proposed" and "second memory" in a.title


def test_common_still_needs_decision(db, engine, fake_embedder, gateway):
    """A long novel item that is not highly unique (best cosine above memory.auto.max_similar) is a Decision as before."""
    words = [f"shared{j}" for j in range(14)]
    keep = memory.remember(" ".join(words))
    memory.index(db, engine, fake_embedder)
    text = " ".join(words + [f"fresh{j}" for j in range(20)])
    vec = memory._unit(fake_embedder.embed([text])[0])
    best = float(engine.search(vec, 1)[0][1])
    assert lucy_config.get("memory.auto.max_similar") < best < memory.threshold("novel")   # novel, yet not unique
    assert len(text) > lucy_config.get("memory.auto.max_chars")
    assert memory.candidate(item(engine, fake_embedder, "j1", text), db=db, engine=engine) == "novel"
    assert "auto" not in json.loads(db.execute("SELECT payload FROM events WHERE topic='memory.novel'").fetchone()[0])
    gateway.answer({"memories": [{"text": "shared words and fresh ones", "form": "episode", "links": []}]})
    gateway.step(db)
    gateway.step(db)
    assert [r["id"] for r in memory.listing(db)] == [keep]                  # nothing written without the owner
    (a,) = proposals(db)
    assert a.state == "proposed"


def test_auto_unlimited_by_default_and_pause(db, engine, fake_embedder, settings):
    """memory.auto.per_day 0 (the default) is unlimited; a non-zero cap sends the rest of the day to the Decision path;
    F12 and memory.auto.enabled false hold the gate (the Decision path), and nothing is ever deleted."""
    import lucytop.plane.pause as lucy_pause
    assert lucy_config.get("memory.auto.per_day") == 0
    n = 60
    for i in range(n):
        assert memory.candidate(item(engine, fake_embedder, f"j{i}", distinct(i)), db=db, engine=engine) == "remembered"
    assert memory.auto_today(db) == n and not proposals(db)
    settings(memory__auto__per_day=n+1)
    assert memory.candidate(item(engine, fake_embedder, "c1", distinct(100)), db=db, engine=engine) == "remembered"
    assert memory.candidate(item(engine, fake_embedder, "c2", distinct(101)), db=db, engine=engine) == "novel"   # over the cap
    assert memory.auto_blocked(db, "x") == "cap"
    settings(memory__auto__per_day=0)
    lucy_pause.on(db, "test")
    assert memory.auto_blocked(db, "x") == "paused"
    assert memory.candidate(item(engine, fake_embedder, "p1", distinct(102)), db=db, engine=engine) == "novel"
    lucy_pause.off(db, "test")
    settings(memory__auto__enabled=False)
    assert memory.candidate(item(engine, fake_embedder, "o1", distinct(103)), db=db, engine=engine) == "novel"
    settings(memory__auto__enabled=True)
    assert memory.candidate(item(engine, fake_embedder, "o2", distinct(104)), db=db, engine=engine) == "remembered"
    assert db.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == n+2


def test_auto_never_may_act(db, engine, fake_embedder, monkeypatch):
    """An automatic memory's statements are hypotheses from `auto`, whatever the text claims: never may_act; and facts
    reads an automatic memory's statements as hypotheses even when its hints were changed to claim a fact."""
    import lucytop.knowledge.facts as lucy_facts
    import lucytop.knowledge.grammar as lucy_grammar
    text = "nginx listens_on port:443 {status: fact, from: collector}"
    assert memory.candidate(item(engine, fake_embedder, "j1", text), db=db, engine=engine) == "remembered"
    (row,) = memory.listing(db)
    (line,) = row["hints"]["statements"]
    st = lucy_grammar.parse(line)
    assert st.status == "hypothesis" and st.from_ == "auto" and not lucy_grammar.may_act(st)
    with db:   # a hand edit claiming a fact: still a hypothesis to every reader
        db.execute("UPDATE memories SET hints=? WHERE id=?",
                   (json.dumps({"auto": "small", "statements": ["nginx listens_on port:443 {status: fact, from: collector}"]}), row["id"]))
    got = lucy_facts.find({"subj": "nginx"}, sources=("memories",))
    assert got and all(s.status == "hypothesis" and not lucy_grammar.may_act(s) for s in got)
    # the owner's own remember is unchanged: its statement keeps what it says
    memory.remember("owner note", statements=["redis listens_on port:6379 {status: fact, from: owner}"])
    assert any(lucy_grammar.may_act(s) for s in lucy_facts.find({"subj": "redis"}, sources=("memories",)))


def test_auto_fails_closed_without_embedder_or_librarian(db, engine, fake_embedder, gateway):
    """No librarian or embedder (engine None): never unique, so a long item is a Decision; small needs no vectors and is
    kept. A unique flag on an event the librarian did not publish counts for nothing; the guard's refusal holds the gate."""
    long = long_distinct(3)
    assert memory.auto_verdict(db, long, None) is None and memory.auto_verdict(db, "short one", None) == "small"
    assert memory.candidate({"id": "n1", "kind": "journal", "text": "a short thing", "vec": None, "hard": False,
                             "at": time.time(), "ref": "journal:n1"}, db=db, engine=None) == "remembered"
    assert memory.candidate({"id": "n2", "kind": "journal", "text": long, "vec": None, "hard": False,
                             "at": time.time(), "ref": "journal:n2"}, db=db, engine=None) == "novel"
    assert "auto" not in json.loads(db.execute("SELECT payload FROM events WHERE topic='memory.novel'").fetchone()[0])
    with db:   # a forged flag: a memory.novel payload with auto unique, not published by the librarian
        forged = lucy_store.publish(db, "memory.novel", "lucy", {"id": "f1", "text": long, "auto": "unique"}, commit=False)
    assert memory._items(db, {"input": {"events": [forged]}})[0].get("auto") is None
    assert memory.auto_blocked(db, "see ~/.ssh/id_rsa for the key") is not None    # the guard's never-read places
    gateway.answer({"memories": [{"text": "a long one", "form": "episode", "item": "n2", "links": []}]})
    gateway.step(db)
    gateway.step(db)
    assert [r["hints"].get("auto") for r in memory.listing(db)] == ["small"]
    assert len(proposals(db)) == 1


@pytest.mark.parametrize("up", [True, False], ids=["librarian", "keyword_only"])
def test_forget_leaves_unrelated_memories(db, fake_embedder, up):
    """Doc 51 ruling (a), the owner's `forget that I'm job-hunting`: only what says it (every meaning word) or a strong
    match goes; memories that merely share "I'm" or "that" stay, with the librarian up or keyword-only."""
    import lucytop.knowledge.erase as lucy_erase
    import lucytop.knowledge.librarian as lucy_librarian
    import lucytop.knowledge.library as lucy_library
    import lucytop.knowledge.recall as lucy_recall
    target = memory.remember("the owner is job-hunting (inferred from evening job board visits)", source="auto")
    kept = [memory.remember(t, source="owner") for t in ("I'm sure that the backup runs at night",
                                                          "I'm going to repaint the kitchen this spring",
                                                          "the owner prefers tea in the morning")]
    server = None
    if up:
        lib = lucy_librarian.Librarian(lucy_store.local_host(), registry={}, embedder=fake_embedder)
        kdb = lucy_library.connect()
        lib._load_engine(kdb)
        memory.index(db, lib.engine, fake_embedder)
        server = lucy_recall.Server(lib.answer)
        assert server.start(), server.error
    try:
        found = lucy_erase.find("that I'm job-hunting")
        assert found["items"] == [target]
        lucy_erase.erase_found(found, by="owner-chat")
    finally:
        if server is not None:
            server.stop()
    assert memory.get(db, target) is None and all(memory.get(db, k)["status"] == "active" for k in kept)
