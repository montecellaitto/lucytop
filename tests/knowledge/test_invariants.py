"""The formal model's invariants (design 33 §F.3) as property tests (its test table, §F.4), run against the real code:
knowledge/grammar.py, memory.py, mind.py, recall.py, library.py, the vector engine, lucy/settings.py and plan 20's chains.

- One Hypothesis RuleBasedStateMachine (`TestKnowledgeMachine`): one rule per §F.2 operation built here, arguments from
  small alphabets (a handful of texts, nodes and sources), a fake clock (`decay` advances it) and the FakeEmbedder. Every
  state invariant is an @invariant checked after every step; the operation-level ones (I5, I12, I15, I17, and the
  refusal convention: a refused operation changes nothing) are checked inside the operation itself (World below).
- `test_inv_<n>_...`: one focused test per invariant, named as §F.4 lists them, generating what its row says.
- Each example runs in its own scratch folder under the test's scratch HOME (state.sqlite3, mind.sqlite3,
  knowledge.sqlite3); config overrides are per example. Nothing is written to the repo (Hypothesis' database is off).
- Bounded for the default run: settings below, derandomized (profile `lucytop-inv`); LUCYTOP_INV_PROFILE=
  lucytop-inv-explore runs random, longer searches by hand.
- I21 (self-modification, stage 4b): plan 35 T9's marked K3 block (rule `selfmod`, check_21).
- I22 (the Stacks, plan 42 T11): the marked K22 block (rules stack_write, stack_archive, stack_revert, tidy, collect;
  check_22) on a real git Stacks folder; the collector never writes memories, Stacks or a stream. `note` and the turn's context are plan 29 Task 11's monologue.py.

Where the code and §F differ in meaning, the test says so (xfail strict, `code≠§F: ...`); see
.superpowers/sdd/29_Plan_Stage4a_Knowledge_Baseline/invariants-report.md in the design repo."""
import contextlib
import json
import math
import os
import shutil
import tempfile
from pathlib import Path
from unittest import mock

import numpy as np
import pytest
from hypothesis import HealthCheck, event, given, settings, strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

import lucytop.core.config as lucy_config
import lucytop.core.text as lucy_layout
import lucytop.knowledge.grammar as lucy_grammar
import lucytop.knowledge.library as lucy_library
import lucytop.knowledge.lineage as lucy_lineage
import lucytop.knowledge.memory as lucy_memory
import lucytop.knowledge.mind as lucy_mind
import lucytop.knowledge.mind.api as ideas_api
import lucytop.knowledge.mind.thoughts as lucy_thoughts
import lucytop.knowledge.mind.wake as lucy_wake
import lucytop.knowledge.monologue as lucy_monologue
import lucytop.knowledge.recall as lucy_recall
import lucytop.knowledge.selfmod as lucy_selfmod   # K3 (T9)
import lucytop.plane.store as lucy_store
from lucytop.knowledge.engine import NumpyEngine
from tests.knowledge.conftest import FakeEmbedder
from tests.graph_help import set_memory

settings.register_profile("lucytop-inv", derandomize=True, database=None, deadline=None, print_blob=False,
                          suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture,
                                                 HealthCheck.filter_too_much, HealthCheck.data_too_large])
settings.register_profile("lucytop-inv-explore", settings.get_profile("lucytop-inv"), derandomize=False, max_examples=300,
                          stateful_step_count=60)
PROFILE = settings.get_profile(os.environ.get("LUCYTOP_INV_PROFILE", "lucytop-inv"))
EXPLORE = PROFILE.max_examples > 100


def bounded(n, steps=None):
    """This file's settings: n examples (the explore profile keeps its own, larger, numbers)."""
    if EXPLORE:
        return PROFILE
    return settings(PROFILE, max_examples=n, **({"stateful_step_count": steps} if steps else {}))


T0 = 1_800_000_000.0
HOUR, DAY = 3600.0, 86400.0
SECRET = "ghp_" + "a"*36
TEXTS = ("nginx restarts after the config reload fails on port 443",
         "nginx restarts after the config reload fails on port 8443",
         "nginx restarts after the config reload fails on port 443 every morning",
         "postgres listens on port 5432 for the shop app",
         "the backup job runs nightly at two and writes to the archive disk",
         f"the token {SECRET} was pasted into the shell",
         "password=hunter2 sits in the env file of the shop app")
ROLES = ("", "{in: docker}", f"{{because: the token {SECRET} leaked}}", "{for: the shop app, in: launchd}")
SOURCES = ("owner", "lucy", "luke", "task:memory_propose", f"journal:{SECRET}")
TRUSTED = lucy_grammar.ACTORS                                   # A
VOICES = lucy_mind.VOICES                                       # V
PROVENANCE = TRUSTED + VOICES + ("model", "task")               # P
NODES = ("service:com.example.db", "process:42", "port:tcp:5432", "service:com.example.web", f"idea:{SECRET}",
         "episode:7", "concept:latency")
ROWS = (("System · com.example.db", "PID 42"), ("System · com.example.web", "PID 43"), ("System · com.example.db", "PID 44"),
        (f"System · svc.{SECRET}", "PID 45"), ("System · com.example.idle", "inactive"))
QUERIES = ("nginx config reload", "postgres port", "backup disk", f"token {SECRET}", "printer toner")
DOCS = (("man:nginx", "nginx reloads its config on SIGHUP and restarts workers"),
        ("man:pg", "postgres listens on port 5432 unless configured otherwise"),
        ("note:secret", f"deploy token {SECRET} lives in the keychain"),
        ("man:backup", "the backup tool writes snapshots to the archive disk nightly"))
MATURITY = lucy_memory.MATURITY


def source_of(created_by):
    return lucy_grammar._source(created_by or "")


# The world: the real modules over one scratch folder ------------------------------------------------------------------

class World:
    """The formal state M over the real stores: the clock t, memories/links/clusters (state.sqlite3), the mind graph,
    activation and hypotheses (mind.sqlite3), the library (knowledge.sqlite3) and the vector engine. Each method is one
    §F.2 operation; it checks the operation's own postconditions (and that a refusal changes nothing)."""

    def __init__(self, **overrides):
        self.stack = contextlib.ExitStack()
        self.root = Path(tempfile.mkdtemp(prefix="inv-", dir=os.environ["HOME"]))
        os.chmod(self.root, 0o700)
        state = self.root/"state.sqlite3"
        self.values = {k.replace("__", "."): v for k, v in overrides.items()}
        real = lucy_config.get
        self.stack.enter_context(mock.patch.object(lucy_config, "get",
                                                   lambda k, *a: self.values[k] if k in self.values else real(k, *a)))
        self.stack.enter_context(mock.patch.object(lucy_store, "path", lambda: state))
        self.t = T0
        self.db = lucy_store.open_db(state)
        self.emb = FakeEmbedder()
        self.engine = NumpyEngine(self.emb.model, self.emb.dim)
        self.mind = lucy_mind.Mind(db=lucy_mind.connect(self.root/"world.sqlite3"), state=self.db, clock=lambda: self.t,
                                   similar=self.similar)
        self.kdb = lucy_library.connect(self.root/"knowledge.sqlite3")
        self.items, self.journal_seen, self.synced, self.touched = 0, 0, False, set()
        self.vouched, self.erased = set(), set()   # I16: memories the owner or evidence spoke for; I8: the owner erased

    def close(self):
        for db in (self.mind.db, self.db, self.kdb):
            with contextlib.suppress(Exception):
                db.close()
        self.stack.close()
        shutil.rmtree(self.root, ignore_errors=True)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def similar(self, text, k):
        return self.engine.search(self.emb.embed([text])[0], k) if self.engine.size else []

    # -- reading the state ---------------------------------------------------------------------------------------------
    def memories(self):
        return {r["id"]: lucy_memory._row(r) for r in self.db.execute("SELECT * FROM memories")}

    def ids(self, status=None):
        sql, args = "SELECT id FROM memories", ()
        if status:
            sql, args = sql+" WHERE status=?", (status,)
        return [r[0] for r in self.db.execute(sql+" ORDER BY created, rowid", args)]

    def links(self):
        return [dict(r) for r in self.db.execute("SELECT * FROM memory_links")]

    def edges(self):
        cur = self.mind.db.execute("SELECT rowid AS n, * FROM main.edges")
        names = [d[0] for d in cur.description]
        return [dict(zip(names, r)) for r in cur.fetchall()]

    def statements(self):
        """S's truth-bearing roles: (rowid) -> (status, confidence, created_by, source)."""
        return {r[0]: r[1:] for r in self.mind.db.execute("SELECT rowid, status, confidence, created_by, source FROM main.edges")}

    def snapshot(self):
        """Every row of every store (the activation table and last_access aside are part of it too)."""
        out = {}
        for name, db in (("state", self.db), ("mind", self.mind.db), ("library", self.kdb)):
            for (table,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' "
                                       "AND name NOT LIKE 'fts_%'").fetchall():
                out[f"{name}.{table}"] = sorted(repr(tuple(r)) for r in db.execute(f"SELECT * FROM {table}").fetchall())
        return out

    def memory_rows(self):
        return {"memories": sorted(repr(tuple(r)) for r in self.db.execute("SELECT * FROM memories WHERE form!='hypothesis'").fetchall()),   # not what the mind made itself
                "links": sorted(repr(tuple(r)) for r in self.db.execute("SELECT src, dst, kind, weight, roles FROM memory_links").fetchall())}

    def res(self, mid):
        """Resolution: follow supersedes to its end (None when an id is missing or the chain loops)."""
        seen = set()
        while mid is not None and mid not in seen:
            seen.add(mid)
            row = self.db.execute("SELECT status, supersedes FROM memories WHERE id=?", (mid,)).fetchone()
            if row is None:
                return None
            if row[1] is None:
                return mid
            mid = row[1]
        return None

    def made(self):
        """The ideas arithmetic and tasks made: {node id: its row with refs and links}."""
        return {"memory:"+i: ideas_api.get(self.db, i) for (i,) in self.db.execute(
            "SELECT id FROM graph.ideas WHERE json_extract(meta, '$.by') IS NOT NULL").fetchall()}

    def node_ids(self):
        return [r[0] for r in self.mind.db.execute("SELECT id FROM nodes ORDER BY id")]

    # -- memories ------------------------------------------------------------------------------------------------------
    def remember(self, text, pinned=False, source="owner"):
        self.synced = False
        return lucy_memory.remember(text, "episode", pinned, source, db=self.db, now=self.t)

    def candidate(self, text, hard=False, voice=None):
        self.items += 1
        vec = self.emb.embed([text])[0]
        id = f"j:{self.items}"
        self.engine.add([id], vec[None, :], [{"kind": "journal", "at": self.t, "hard": hard}])
        before = self.memory_rows()
        ids = set(self.memories())
        got = lucy_memory.candidate({"id": id, "kind": "journal", "text": text, "vec": vec, "hard": hard, "at": self.t,
                                     "ref": f"journal:{id}", "voice": voice}, db=self.db, engine=self.engine, now=self.t)
        if hard:   # a hard item is never a candidate: refused, nothing written
            assert got is None and self.memory_rows() == before
        new = set(self.memories())-ids
        # experience memories need approval (a proposed `memory` action the owner decides), unless the auto gate admits
        # the item (small or unique): then exactly one memory, soft, unpinned, never may_act (check_auto)
        if got == "remembered":
            (mid,) = new
            r = self.memories()[mid]
            assert not r["pinned"] and not r["hard"] and not r["explicit"], r
            assert r["hints"]["auto"] in ("small", "unique") and r["sources"][0] == "auto", r
        else:
            assert not new, (got, new)
        self.synced = self.synced and got not in ("reinforced", "remembered")
        event(f"candidate {got}")
        return got

    def reinforce(self, mid, source="journal:9"):
        lucy_memory.reinforce(self.db, mid, source, self.t)

    def forget(self, mid, source="owner"):
        """The owner's forget archives even a pinned memory; a voice's or a task's forget of a pinned one is refused."""
        before, pinned = self.memory_rows(), self.memories()[mid]["pinned"]
        try:
            got = lucy_memory.forget(mid, db=self.db, source=source)
        except ValueError:
            assert pinned and source != "owner" and self.memory_rows() == before   # refused: nothing written
            return False
        self.synced = False
        return got

    def pin(self, mid):
        """I9: pinning freezes the strength at its decayed value now; it never un-decays."""
        r = self.memories()[mid]
        was = lucy_memory.strength(r, self.t)
        got = lucy_memory.pin(mid, db=self.db, now=self.t)
        self.vouched.add(mid)   # the owner's word may raise its confidence (I16)
        assert lucy_memory.strength(self.memories()[mid], self.t+1000*DAY) == (was if got else lucy_memory.strength(r, self.t))
        return got

    def link(self, a, b, kind, roles=""):
        before = self.memory_rows()
        try:
            lucy_memory.link(a, b, kind, 1.0, roles, db=self.db, now=self.t)
        except ValueError:
            assert self.memory_rows() == before   # refused: nothing half-written
            return False
        return True

    def experience(self, mid, uses, successes, failures, maturity):
        """Test-only state: counters as experience would leave them (doc 51: they no longer move maturity, which is read
        off confidence; maturity is ignored here)."""
        r = lucy_memory.get(self.db, mid)
        set_memory(self.db, mid, uses=r["uses"]+uses, successes=r["successes"]+successes, failures=r["failures"]+failures)

    def make_hard(self, mid):
        """Test-only state: a hard memory (memory.py only writes soft ones; hard items are the baseline's)."""
        set_memory(self.db, mid, hard=1)

    def coalesce(self, ids, text):
        before, rows = self.memory_rows(), self.memories()
        why = lucy_memory.unmergeable(self.db, ids, self.engine)
        try:
            new = lucy_memory.coalesce(self.db, ids, text, now=self.t, engine=self.engine)
        except ValueError:
            assert why and self.memory_rows() == before   # refused only when the precondition fails; nothing written
            event("coalesce refused")
            return None
        event("coalesce done")
        self.synced = False
        got, members = self.memories()[new], [rows[i] for i in dict.fromkeys(ids)]
        # I15: counters conserved, accessibility the maximum, confidence the minimum (doc 51: a derived item is no surer
        # than its weakest source), lineage to every member; the members stay as they were, recallable
        for key in ("uses", "successes", "failures"):
            assert got[key] == sum(int(m[key] or 0) for m in members), key
        assert lucy_memory.confidence(got) == min(lucy_memory.confidence(m) for m in members)
        assert why is None and got["strength"] == max(lucy_memory.strength(m, self.t) for m in members)
        assert set(lucy_lineage.sources(self.db, "memory:"+new)) == {"memory:"+m["id"] for m in members}
        for m in members:
            now = self.memories()[m["id"]]
            assert (now["status"], now["supersedes"]) == (m["status"], m["supersedes"])
        return new

    def cluster(self, pick):
        """The active members of one synced cluster (indexed first), for a coalesce whose precondition can hold."""
        self.index()
        groups = sorted(lucy_memory.clusters(self.db).items())
        live = set(self.ids("active"))
        return [m for m in groups[pick % len(groups)][1]["members"] if m in live] if groups else []

    def fragment(self, mid, parts, index):
        before = self.memory_rows()
        try:
            top = lucy_memory.fragment(self.db, mid, [{"text": p} for p in parts], index, now=self.t)
        except ValueError:
            assert self.memory_rows() == before   # refused: nothing half-written
            event("fragment refused")
            return None
        event("fragment done")
        self.synced = False
        row = self.memories()[mid]
        assert (row["status"], row["supersedes"]) == ("superseded", top)
        return top

    def index(self):
        lucy_memory.index(self.db, self.engine, self.emb, now=self.t)
        self.synced = True

    def recluster(self):
        self.index()
        lucy_memory.recluster(self.db, self.engine)
        self.synced = True

    def upkeep(self):
        """Dreaming's archive pass and the hypothesis cap: pinned and hard memories are never archived by it (I9)."""
        keep = [r[0] for r in self.db.execute("SELECT id FROM memories WHERE status='active' AND (pinned=1 OR hard=1)")]
        if lucy_memory.archive_decayed(self.db, now=self.t):
            self.synced = False
        with self.mind.db:
            self.mind.cap_hypotheses(self.t)
        assert all(self.memories()[k]["status"] == "active" for k in keep)

    def decay(self, dt):
        assert dt >= 0
        self.t += dt

    # -- the mind ------------------------------------------------------------------------------------------------------
    def perceive(self, rows, late=0.0):
        """A collector reading of system_jobs (late: read that long before the clock, i.e. out of order)."""
        self.mind.perceive("system_jobs", list(rows), self.t-late)

    def ingest_journal(self):
        rows = self.db.execute("SELECT id FROM journal WHERE id>? ORDER BY id LIMIT 6", (self.journal_seen,)).fetchall()
        for (jid,) in rows:
            self.mind.ingest({"topic": "journal.finding", "payload": {"id": jid}, "at": self.t})
            self.journal_seen = jid

    def action(self, text):
        self.mind.ingest({"topic": "action.done", "payload": {"text": text}, "at": self.t})

    def hypothesise(self, voice, a, b, conf, kind="suspects"):
        with self.mind.db:
            return self.mind.edge(a, b, kind, "mind", self.t, confidence=conf, created_by=voice, status="hypothesis")

    def assert_fact(self, source, a, b, status="fact", not_=False):
        """A fact (or a confirmed statement) written by source: refused unless source is trusted (I3, I4)."""
        before = self.statements()
        try:
            with self.mind.db:
                self.mind.edge(a, b, "has", "test", self.t, created_by=source, status=status, not_=not_)
        except ValueError:
            assert self.statements() == before   # refused: nothing half-written
            return False
        return True

    def pin_hypothesis(self, pick):
        rows = self.mind.db.execute("SELECT src, dst, kind FROM main.edges WHERE status='hypothesis' AND valid_to IS NULL "
                                    "ORDER BY rowid").fetchall()
        if rows:
            self.mind.pin(*rows[pick % len(rows)])

    def inject(self, voice, nodes, gain):
        self.mind.inject(voice, nodes, gain, now=self.t)

    def tick(self):
        """One tick; I12: at most |seeds|·(n + n²) activation updates (n = mind.neighbours), within mind.hops hops."""
        seeds = {v: len(self.mind.inputs[v]) for v in VOICES}
        n, hops = int(lucy_config.get("mind.neighbours")), int(lucy_config.get("mind.hops"))
        count, real = {v: 0 for v in VOICES}, self.mind._raise

        def counted(voice, *a, **k):
            count[voice] += 1
            return real(voice, *a, **k)
        calls = []
        real_near = self.mind.neighbours

        def near(node, now=None, learned=True):
            calls.append(node)
            return real_near(node, now, learned=learned)
        with mock.patch.object(self.mind, "_raise", counted), mock.patch.object(self.mind, "neighbours", near):
            self.mind.tick(self.t)
        assert hops <= 2
        for v in VOICES:
            assert count[v] <= seeds[v]*(n+n*n), (v, count[v], seeds[v])
        assert len(calls) <= sum(seeds.values())*(1+n)
        return count

    def note(self, voice, text, task=None, statements=()):
        """A voice's note (plan 29 Task 11), ingested by the mind. I5: it adds the voice's hypotheses but changes no
        earlier statement's status, confidence or source (the cap may retire a hypothesis: I13)."""
        before = self.statements()
        lucy_monologue.note(voice, text, task, statements=statements, db=self.db, now=self.t)
        self.ingest_journal()
        after = self.statements()
        event(f"note added statements: {len(after) > len(before)}")
        for n, (status, conf, by, source) in before.items():
            got = after[n]
            assert got[1:] == (conf, by, source) and (got[0] == status or (status == "hypothesis" and got[0] == "retired")), (n, got)

    def context(self, voice, prompt=None):
        """A turn's working memory (plan 29 Task 11, the labelled working-memory lines): reads only, within
        mind.context_bytes, masked; the thoughts view reads only too."""
        before = self.snapshot()
        out = lucy_wake.build(voice, prompt, state=self.db, mind_db=self.mind.db, now=self.t)
        lucy_thoughts.thoughts(state=self.db, mind_db=self.mind.db, now=self.t)
        assert self.snapshot() == before
        assert len(out.encode()) <= int(lucy_config.get("mind.context_bytes"))
        assert not any(lucy_store.mask_text(line)[1] for line in out.split("\n"))
        return out

    def share(self, sender, nodes, reason):
        """I5: sharing moves attention, not truth: no statement's status, confidence or source changes."""
        to = VOICES[1-VOICES.index(sender)]
        before = self.statements()
        self.mind.share(sender, to, nodes, reason)
        topic, payload = self.db.execute("SELECT topic, payload FROM events WHERE topic='mind.share' ORDER BY id DESC "
                                         "LIMIT 1").fetchone()
        got = self.mind.ingest({"topic": topic, "payload": json.loads(payload), "at": self.t})
        assert self.statements() == before
        return got

    # -- the library -----------------------------------------------------------------------------------------------------
    def library(self):
        for id, text in DOCS:
            doc = {"id": id, "ref": id, "kind": id.split(":")[0], "source": "test", "title": id, "at": self.t}
            missing = lucy_library.upsert_doc(self.kdb, doc, [text], model=self.emb.model)
            if missing:
                lucy_library.put_vecs(self.kdb, self.emb.model, missing,
                                      self.emb.embed(list(lucy_library.texts(self.kdb, missing).values())))
        rows = self.kdb.execute("SELECT c.id, c.hash, c.kind, c.at, c.archived, c.hard, v.vec FROM chunks c JOIN vecs v "
                                "ON v.hash=c.hash AND v.model=?", (self.emb.model,)).fetchall()
        self.engine.add([lucy_recall.engine_id(r[0], r[1]) for r in rows],
                        np.array([np.frombuffer(r[6], dtype=np.float32) for r in rows]),
                        [{"kind": r[2], "at": r[3], "archived": r[4], "hard": r[5]} for r in rows])

    def recall(self, query, agent=None):
        """I17: recall is a query (the stores are unchanged); touch then writes only last_access and activation."""
        before, touched = self.snapshot(), set()
        hits = lucy_recall.search(self.kdb, query, self.emb, self.engine, expand=1, now=self.t, touched=touched)
        assert self.snapshot() == before
        self.touched |= touched
        if agent:
            self.touch(hits, agent)
        return hits

    # --- K2 (T2, T6) ---
    def recall_rerank(self, query, agent=None):
        """Plan 35 T2: recall with rerank on the stored vectors is still a query (I17): the stores are unchanged, the
        query alone is embedded (no hit is), and the scores stay ordered."""
        before, touched, calls = self.snapshot(), set(), len(self.emb.calls)
        hits = lucy_recall.search(self.kdb, query, self.emb, self.engine, expand=1, now=self.t, touched=touched,
                                  rerank=True)
        assert self.snapshot() == before
        assert len(self.emb.calls)-calls <= 1 and all(len(c) == 1 for c in self.emb.calls[calls:])
        ranked = [h["score"] for h in hits if h["why"] != "link"]
        assert ranked == sorted(ranked, reverse=True)
        self.touched |= touched
        if agent:
            self.touch(hits, agent)
        return hits

    def norms(self, jobs, old):
        """Plan 35 T6: the collector's history (jobs: changes and hourly metrics, rows masked or not) becomes one hard
        norm doc per job from source collector and the collector's fact `job has norm` (I3); a change batch of each job
        `old` days before the clock is then folded: archived, never deleted (I8)."""
        import lucytop.knowledge.norms as lucy_norms
        host = lucy_store.local_host()
        jobs = [lucy_store.mask_text(j)[0] for j in jobs]   # the collector masks what it stores
        with self.db:
            for i, job in enumerate(jobs):
                self.db.execute("INSERT INTO changes VALUES(?,?,?,?,?,?,?)", (host, job, self.t-HOUR*(i+1), "changed",
                                                                              f"{job} row {i}", "a", "b"))
                for h in range(3):
                    self.db.execute("INSERT INTO metrics VALUES(?,?,?,?,?,?,?)",
                                    (host, job, "load", int((self.t-DAY+h*HOUR)//60), 0, float(h), 9))
                self.items += 1
                lucy_library.upsert_doc(self.kdb, {"id": f"chg:{self.items}", "kind": "change", "source": "collector",
                                                   "ref": f"chg:{self.items}", "title": job, "at": self.t-old*DAY,
                                                   "meta": {"job": job}}, [f"{job} changed {self.items}"])
        chunks = self.kdb.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        before = self.statements()
        with self.mind.db:
            lucy_norms.build(self.db, self.kdb, self.t, mind=self.mind)
        for kind, source, hard in self.kdb.execute("SELECT kind, source, hard FROM docs WHERE kind='norm'"):
            assert (source, hard) == ("collector", 1)
        for n, row in self.statements().items():
            if n not in before:   # every new statement is the collector's fact
                assert row[0] == "fact" and source_of(row[2]) in TRUSTED, row
        lucy_norms.fold(self.kdb, self.t)
        assert self.kdb.execute("SELECT COUNT(*) FROM chunks").fetchone()[0] >= chunks   # archived, never deleted
    # --- end K2 ---

    def touch(self, hits, agent):
        chunks = lambda: sorted(tuple(r[:9])+tuple(r[10:]) for r in self.kdb.execute("SELECT * FROM chunks").fetchall())
        before, rows = self.snapshot(), chunks()
        lucy_library.touch(self.kdb, sorted(self.touched), self.t)
        self.mind.on_recall(agent, hits)
        after = self.snapshot()
        changed = {k for k in before if before[k] != after[k]}
        assert changed <= {"library.chunks", "mind.activation"}, changed
        assert chunks() == rows   # in chunks only last_access (column 9) moved
        self.touched = set()

    # --- K3 (T9) ---
    def _selfmod_home(self):
        """Settings and prompt overrides in this example's own folder (never shared between examples)."""
        if getattr(self, "selfmodded", False):
            return
        data = self.root/"data"
        self.stack.enter_context(mock.patch.object(lucy_config, "data_dir", lambda platform=None: data))
        self.stack.callback(lucy_config.reset)
        lucy_config.reset()
        self.selfmodded = True

    def theta(self):
        return {k: lucy_selfmod.read(k) for k in lucy_selfmod.TUNABLES}, lucy_config.overrides(fresh=True), \
            {p: lucy_selfmod._override(p) for p in lucy_selfmod.PROMPTS}

    def selfmod(self, name, share, then, evidence):
        """selfmod(k, θ) (§F.5): a step of share x max_step of k's code range (|share| > 1 is past the step; a name
        outside SCOPE is refused), or a new prompt text; then maybe revert it, or restore the checkpoint taken before.
        A refusal leaves Θ unchanged (I20); a revert or a restore gives back Θ exactly (I21)."""
        self._selfmod_home()
        before = self.theta()
        label = lucy_selfmod.checkpoint() if then == "restore" else None
        if name in lucy_selfmod.PROMPTS:
            value = lucy_config.prompt_layers(name)["effective"] + f"\nnote: {evidence}"
        else:
            lo, hi = lucy_selfmod.TUNABLES.get(name, (0.0, 1.0))
            value = before[0].get(name, 0.5) + share*lucy_selfmod.step_share()*(hi-lo)   # outside SCOPE: refused anyway
        try:
            n = lucy_selfmod.apply(name, value, {"why": evidence})
        except ValueError:
            assert self.theta() == before   # refused: Θ unchanged
            return None
        assert name in lucy_selfmod.PROMPTS or (name in lucy_selfmod.TUNABLES and abs(share) <= 1)
        assert lucy_selfmod.versions(name)[-1]["version"] == n
        if then == "revert":
            lucy_selfmod.revert(name, n, by="owner")
            assert self.theta() == before
        elif then == "restore":
            lucy_selfmod.restore(label, by="owner")
            assert self.theta() == before
        return n
    # --- end K3 (T9) ---


# The invariants (design 33 §F.3) as checks over a world -----------------------------------------------------------------

def check_1(w):
    """I1: every stored statement and memory has narrative text."""
    for r in w.memories().values():
        assert r["text"] and r["text"].strip(), r["id"]
    for e in w.edges():
        assert e["text"] and e["text"].strip(), e
    for l in w.links():
        assert l["roles"] and l["roles"].strip(), l


def check_3(w):
    """I3: a fact comes from a trusted source (collector, index, owner)."""
    for e in w.edges():
        if e["status"] == "fact":
            assert source_of(e["created_by"]) in TRUSTED, e
        st = lucy_grammar.parse(e["roles"] or "")
        if st.status == "fact":
            assert source_of(st.from_) in TRUSTED, e


def check_4(w):
    """I4: a confirmed statement's source is trusted (a voice, the model or a task never confirms)."""
    for e in w.edges():
        if e["status"] == "confirmed":
            assert source_of(e["created_by"]) in TRUSTED, e


def check_6(w):
    """I6: every link end, every memory node of the mind and every resolution resolves to a kept memory: active, or
    archived (kept)."""
    rows = w.memories()

    def ok(mid):
        end = w.res(mid)
        if end is None:   # an idea that is no memory of its own: a concept, one claim of a longer one
            return ideas_api.get(w.db, mid) is not None
        return end is not None and rows[end]["status"] in ("active", "archived")
    for l in w.links():
        assert ok(l["src"]) and ok(l["dst"]), l
    for node in w.node_ids():
        if node.startswith("memory:"):
            assert ok(node[len("memory:"):]), node


def check_7(w):
    """I7: supersedes is a forest, and set exactly on superseded memories."""
    rows = w.memories()
    for mid, r in rows.items():
        assert (r["supersedes"] is not None) == (r["status"] == "superseded"), r
        if r["supersedes"] is not None:
            assert r["supersedes"] in rows, r
        assert w.res(mid) is not None, f"supersedes loops at {mid}"


class History:
    """What earlier steps saw, for the invariants over time (I8, I16)."""

    def __init__(self):
        self.memories, self.edges, self.links, self.maturity, self.confidence = set(), set(), set(), {}, {}


def check_8(w, h):
    """I8: nothing is deleted except by the owner's forget (doc 51): memory ids and statement ids only grow (the erased
    ones aside); a link is kept, or moved by coalesce/fragment to the resolution of its ends (contraction, §5.3), or
    dropped only as a self-loop or with an erased end."""
    mems, edges = set(w.ids()), {e["n"] for e in w.edges()}
    assert h.memories-w.erased <= mems, h.memories-w.erased-mems
    assert h.edges <= edges or w.erased, h.edges-edges
    now = {(l["src"], l["dst"], l["kind"]) for l in w.links()}
    still = now | {tuple(r) for r in w.db.execute("SELECT src, dst, type FROM graph.links WHERE valid_to IS NULL")}   # an idea's own tie holds it too
    for src, dst, kind in h.links:
        if src in w.erased or dst in w.erased:
            continue
        a, b = w.res(src), w.res(dst)
        assert (src, dst, kind) in still or (a, b, kind) in still or a == b, (src, dst, kind)
    h.memories, h.edges, h.links = mems, edges, now


def check_9(w):
    """I9: hard and pinned memories don't decay."""
    for r in w.memories().values():
        if r["pinned"] or r["hard"]:
            assert lucy_memory.strength(r, w.t) == lucy_memory.strength(r, w.t+1000*DAY) == float(r["strength"]), r["id"]


def check_10(w):
    """I10: with no write, strength, activation and soft edge weights never rise as time passes."""
    later = (w.t, w.t+HOUR, w.t+DAY, w.t+90*DAY)
    for r in w.memories().values():
        s = [lucy_memory.strength(r, t) for t in later]
        assert all(a >= b for a, b in zip(s, s[1:])), (r["id"], s)
    for a, t in w.mind.db.execute("SELECT a, t FROM activation"):
        s = [lucy_mind.decayed(a, t, x) for x in later]
        assert all(p >= q for p, q in zip(s, s[1:])), s
    for weight, seen in w.mind.db.execute("SELECT weight, seen FROM edges"):
        s = [lucy_mind.edge_decay(weight, seen, x) for x in later]
        assert all(p >= q for p, q in zip(s, s[1:])), s


def unit(x):
    return x is None or (math.isfinite(float(x)) and 0.0 <= float(x) <= 1.0)


def check_11(w):
    """I11: strength, activation, weight and confidence stay in [0, 1]."""
    for r in w.memories().values():
        assert unit(r["strength"]) and unit(lucy_memory.strength(r, w.t)), (r["id"], r["strength"])
    for a, t in w.mind.db.execute("SELECT a, t FROM activation"):
        assert unit(a) and unit(lucy_mind.decayed(a, t, w.t)), a
    for weight, conf in w.mind.db.execute("SELECT weight, confidence FROM edges"):
        assert unit(weight) and unit(conf), (weight, conf)


def check_13(w):
    """I13: the hypothesis caps hold (the exempt, pinned ones aside), every open hypothesis is at least min_conf, and a
    voice's working set and rendered context stay within their sizes."""
    most, per = int(lucy_config.get("thought.hypotheses.max")), int(lucy_config.get("thought.hypotheses.max_per_voice"))
    least = float(lucy_config.get("thought.hypotheses.min_conf"))
    rows = w.mind.db.execute("SELECT created_by, confidence, pinned FROM edges WHERE status='hypothesis' "
                             "AND valid_to IS NULL").fetchall()
    free = [r for r in rows if not r[2]]
    assert len(free) <= most, (len(free), most)
    for v in VOICES:
        assert sum(1 for r in free if r[0] == v) <= per, v
    assert all(float(r[1]) >= least for r in rows)
    for v in VOICES:
        assert len(w.mind.working_set(v, now=w.t)) <= int(lucy_config.get("mind.working_set"))
        for budget in (0, 40, 400):
            assert len(w.mind.render(v, budget, now=w.t).encode()) <= budget


def check_14(w):
    """I14: valid_from <= valid_to; a contradicted statement is closed; a declared-functional relation has at most one
    open fact per subject (and place)."""
    functional = set(lucy_config.get("thought.functional") or [])
    open_facts = {}
    for e in w.edges():
        if e["valid_to"] is not None:
            assert e["valid_from"] <= e["valid_to"], e
        if e["status"] == "contradicted":
            assert e["valid_to"] is not None, e
        rel = e["rel"] or e["kind"]
        if e["status"] == "fact" and e["valid_to"] is None and rel in functional:
            st = lucy_grammar.parse(e["roles"] or "")
            open_facts.setdefault((e["src"], rel, st.in_), set()).add(e["dst"])
    for key, objs in open_facts.items():
        assert len(objs) <= 1, (key, objs)


def check_16(w, h):
    """I16 (doc 51 mechanism 4): a memory's confidence moves only with evidence (succeed) or the owner's word (pin, the
    owner's remember), never with repetition, use or time; its maturity is read off it."""
    for mid, r in w.memories().items():
        c = lucy_memory.confidence(r)
        assert 0.0 <= c <= 1.0 and r["maturity"] == lucy_memory.maturity_of(c), (mid, c, r["maturity"])
        if mid in h.confidence and mid not in w.vouched:
            assert c == h.confidence[mid], (mid, h.confidence[mid], c)
        h.confidence[mid] = c
    w.vouched.clear()


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, bytes):
        return
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _strings(v)


def check_18(w):
    """I18: no stored string matches a secret rule."""
    for name, db in (("state", w.db), ("mind", w.mind.db), ("library", w.kdb)):
        for (table,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' "
                                   "AND name NOT LIKE 'fts_%'").fetchall():
            for row in db.execute(f"SELECT * FROM {table}").fetchall():
                for text in _strings(tuple(row)):
                    for line in text.split("\n"):
                        assert not lucy_store.mask_text(line)[1], (name, table, line[:120])


def check_19(w):
    """I19 (once the librarian's pass synced the clusters): the cluster member sets partition the active soft
    memories, and every centroid is a unit vector."""
    if not w.synced:
        return
    groups = lucy_memory.clusters(w.db)
    seen = []
    for c in groups.values():
        seen += c["members"]
        assert abs(float(np.linalg.norm(c["centroid"]))-1.0) < 1e-4
    soft = {r[0] for r in w.db.execute("SELECT id FROM memories WHERE status='active' AND COALESCE(hard,0)=0")}
    assert len(seen) == len(set(seen)), "a memory in two clusters"
    assert set(seen) == soft, (set(seen) ^ soft)


def check_auto(w):
    """Design 33 §F.3 I-auto: experience memories need approval unless the auto gate admitted them (small or unique),
    and then they are soft, born unpinned (only the owner pins one later), decay like any other, and none of their
    statements may act."""
    for r in w.memories().values():
        hints = r["hints"] or {}
        if not hints.get("auto"):
            continue
        assert hints["auto"] in ("small", "unique") and not r["hard"] and not r["explicit"], r
        history, sources = r["history"] or [], r["sources"] or []
        assert history and history[0]["op"] == "auto" and sources[0] == "auto", r
        if not r["pinned"]:
            assert r["half_life"] >= lucy_config.get("memory.access_half_life_days"), r   # spaced use only lengthens it
        for line in hints.get("statements") or ():
            assert not lucy_grammar.may_act(lucy_grammar.parse(line)), line


# --- K3 (T9) ---
def check_21(w):
    """I21: every self-applied Θ change is versioned: each SCOPE name's override is exactly what its newest selfmod
    version left (no override when it has none, or when that version went back to the repo default)."""
    if not getattr(w, "selfmodded", False):
        return
    for name in (*lucy_selfmod.TUNABLES, *lucy_selfmod.PROMPTS):
        row = w.db.execute("SELECT body FROM versions WHERE kind=? ORDER BY rowid DESC LIMIT 1", ("selfmod:"+name,)).fetchone()
        now = lucy_selfmod._override(name)
        if row is None:
            assert now == (False, None), name
            continue
        body = json.loads(row[0])
        value = body.get("text") if name in lucy_selfmod.PROMPTS else body.get("value")
        assert now == (bool(body["set"]), value if body["set"] else None), (name, now, body)
        if name in lucy_selfmod.TUNABLES and body["set"]:
            lo, hi = lucy_selfmod.TUNABLES[name]
            assert lo <= value <= hi, (name, value)
# --- end K3 (T9) ---


# Operations as data: the focused tests run sequences of these ------------------------------------------------------------

pick = st.integers(min_value=0, max_value=63)
text_i = st.integers(min_value=0, max_value=len(TEXTS)-1)
small_dt = st.sampled_from((0.0, 60.0, HOUR, DAY, 30*DAY, 200*DAY))
voice = st.sampled_from(VOICES)
node = st.sampled_from(NODES)
conf = st.sampled_from((0.05, 0.19, 0.2, 0.5, 0.9, 1.0))

OPS = {
    "remember": st.tuples(st.just("remember"), st.one_of(st.integers(0, 2), text_i), st.booleans(), st.sampled_from(SOURCES)),
    "candidate": st.tuples(st.just("candidate"), text_i, st.booleans()),
    "reinforce": st.tuples(st.just("reinforce"), pick),
    "forget": st.tuples(st.just("forget"), pick, st.sampled_from(("owner", "lucy", "task:memory_coalesce"))),
    "pin": st.tuples(st.just("pin"), pick),
    "link": st.tuples(st.just("link"), pick, pick, st.sampled_from(lucy_memory.LINKS), st.sampled_from(ROLES)),
    "experience": st.tuples(st.just("experience"), pick, st.integers(0, 5), st.integers(0, 3), st.integers(0, 2),
                            st.sampled_from(MATURITY)),
    "hard": st.tuples(st.just("hard"), pick),
    "coalesce": st.tuples(st.just("coalesce"), st.lists(pick, min_size=2, max_size=4), text_i, st.booleans()),
    "fragment": st.tuples(st.just("fragment"), pick, st.lists(text_i, min_size=2, max_size=3), text_i),
    "index": st.tuples(st.just("index")),
    "recluster": st.tuples(st.just("recluster")),
    "upkeep": st.tuples(st.just("upkeep")),
    "decay": st.tuples(st.just("decay"), small_dt),
    "perceive": st.tuples(st.just("perceive"), st.lists(st.sampled_from(ROWS), max_size=4),
                          st.sampled_from((0.0, 0.0, HOUR, 2*DAY))),
    "journal": st.tuples(st.just("journal")),
    "action": st.tuples(st.just("action"), st.sampled_from(("pid 42 restarted on port 5432", "service com.example.db",
                                                            f"saw {SECRET} near /usr/local/bin/postgres", "mind.eta"))),
    "hypothesise": st.tuples(st.just("hypothesise"), st.sampled_from(VOICES+("model", "task")), node, node, conf),
    "fact": st.tuples(st.just("fact"), st.sampled_from(PROVENANCE), node, node, st.sampled_from(("fact", "confirmed")),
                      st.booleans()),
    "pin_hypothesis": st.tuples(st.just("pin_hypothesis"), pick),
    "inject": st.tuples(st.just("inject"), voice, st.lists(node, max_size=4), st.sampled_from((0.0, 0.3, 1.0))),
    "tick": st.tuples(st.just("tick")),
    "share": st.tuples(st.just("share"), voice, st.lists(node, max_size=4), st.sampled_from(("why", f"saw {SECRET}"))),
    "note": st.tuples(st.just("note"), voice, st.sampled_from(("the proxy keeps failing", f"saw {SECRET} in the log", "done")),
                      st.sampled_from((None, "fix nginx")),
                      st.lists(st.sampled_from(("nginx runs worker {conf: 0.7}", "service:com.example.db listens_on port:tcp:5432",
                                                "the proxy has a leak {not: true, conf: 0.4}", "plain words only",
                                                f"idea:{SECRET} about process:42")), max_size=3)),
    "context": st.tuples(st.just("context"), voice, st.sampled_from((None, "why does nginx restart", f"token {SECRET}"))),
    "recall": st.tuples(st.just("recall"), st.sampled_from(QUERIES), st.sampled_from((None,)+VOICES)),
    # --- K3 (T9) ---
    "selfmod": st.tuples(st.just("selfmod"),
                         st.sampled_from(tuple(lucy_selfmod.TUNABLES)+("memory_propose", "memory_coalesce", "memory.merge_min",
                                                                       "collector.floor_seconds", "selfmod.max_step",
                                                                       "memory.novel", "mind.similar", "knowledge.embedder",
                                                                       "lucytop_claude")),
                         st.sampled_from((-1.0, -0.5, 0.25, 1.0, 1.5, -3.0, 40.0)),
                         st.sampled_from((None, None, "revert", "restore")),
                         st.sampled_from(("probe recall p95 better", f"saw {SECRET}"))),
    # --- end K3 (T9) ---
}
# --- K2 (T2, T6) ---
OPS["recall_rerank"] = st.tuples(st.just("recall_rerank"), st.sampled_from(QUERIES), st.sampled_from((None,)+VOICES))
OPS["norms"] = st.tuples(st.just("norms"), st.lists(st.sampled_from(("system_jobs", "docker", f"svc.{SECRET}", "workloads")),
                                                    max_size=3), st.sampled_from((0.0, 3.0, 30.0)))
# --- end K2 ---


def ops(*names, min_size=1, max_size=14):
    return st.lists(st.one_of(*[OPS[n] for n in names]), min_size=min_size, max_size=max_size)


def at(seq, i):
    return seq[i % len(seq)] if seq else None


def apply(w, op):
    """Run one generated operation on the world (ids are picked modulo the memories there are)."""
    name, *a = op
    every = w.ids()
    active = w.ids("active")
    if name == "remember":
        return w.remember(TEXTS[a[0]], a[1], a[2])
    if name == "candidate":
        return w.candidate(TEXTS[a[0]], a[1])
    if name == "reinforce" and active:
        return w.reinforce(at(active, a[0]))
    if name == "forget" and every:
        return w.forget(at(every, a[0]), a[1])
    if name == "pin" and every:
        return w.pin(at(every, a[0]))
    if name == "link" and every:
        return w.link(at(every, a[0]), at(every, a[1]), a[2], a[3])
    if name == "experience" and every:
        return w.experience(at(every, a[0]), *a[1:])
    if name == "hard" and active:
        return w.make_hard(at(active, a[0]))
    if name == "coalesce" and every:   # a[2]: a whole cluster (the precondition may hold), else any ids
        ids = w.cluster(a[0][0]) if a[2] else [at(every, i) for i in a[0]]
        return w.coalesce(ids, TEXTS[a[1]]) if ids else None
    if name == "fragment" and every:
        return w.fragment(at(every, a[0]), [TEXTS[i] for i in a[1]], TEXTS[a[2]])
    if name in ("index", "recluster", "upkeep", "tick"):
        return getattr(w, name)()
    if name == "decay":
        return w.decay(a[0])
    if name == "perceive":
        return w.perceive(a[0], a[1])
    if name == "journal":
        return w.ingest_journal()
    if name == "action":
        return w.action(a[0])
    if name == "hypothesise":
        return w.hypothesise(*a)
    if name == "fact":
        return w.assert_fact(*a)
    if name == "pin_hypothesis":
        return w.pin_hypothesis(a[0])
    if name == "inject":
        return w.inject(*a)
    if name == "share":
        return w.share(*a)
    if name == "note":
        return w.note(*a)
    if name == "context":
        return w.context(*a)
    if name == "recall":
        return w.recall(a[0], a[1])
    # --- K3 (T9) ---
    if name == "selfmod":
        return w.selfmod(*a)
    # --- end K3 (T9) ---
    # --- K2 (T2, T6) ---
    if name == "recall_rerank":
        return w.recall_rerank(a[0], a[1])
    if name == "norms":
        return w.norms(a[0], a[1])
    # --- end K2 ---
    return None


def run(w, seq, *checks, history=None):
    """Apply each operation, checking the invariants after every one (and once before any)."""
    h = history or History()
    for check in checks:
        check(w, h) if check in (check_8, check_16) else check(w)
    for op in seq:
        apply(w, op)
        for check in checks:
            check(w, h) if check in (check_8, check_16) else check(w)
    return h


# The state machine ------------------------------------------------------------------------------------------------------

class KnowledgeMachine(RuleBasedStateMachine):
    """Random interleavings of every operation, every state invariant checked after every step (small hypothesis caps
    so the caps bind)."""

    def __init__(self):
        super().__init__()
        self.w = World(thought__hypotheses__max=6, thought__hypotheses__max_per_voice=4, thought__functional=["has"],
                       memory__merge_min=2)   # small Θ so caps bind and coalesce can happen
        self.w.library()
        self.h = History()

    def teardown(self):
        self.w.close()

    def _do(self, *op):
        apply(self.w, op)

    @rule(op=OPS["remember"])
    def remember(self, op):
        self._do(*op)

    @rule(op=OPS["candidate"])
    def candidate(self, op):
        self._do(*op)

    @rule(op=OPS["reinforce"])
    def reinforce(self, op):
        self._do(*op)

    @rule(op=OPS["forget"])
    def forget(self, op):
        self._do(*op)

    @rule(op=OPS["pin"])
    def pin(self, op):
        self._do(*op)

    @rule(op=OPS["link"])
    def link(self, op):
        self._do(*op)

    @rule(op=OPS["experience"])
    def experience(self, op):
        self._do(*op)

    @rule(op=OPS["coalesce"])
    def coalesce(self, op):
        self._do(*op)

    @rule(op=OPS["fragment"])
    def fragment(self, op):
        self._do(*op)

    @rule()
    def index(self):
        self.w.index()

    @rule()
    def recluster(self):
        self.w.recluster()

    @rule()
    def upkeep(self):
        self.w.upkeep()

    @rule(dt=small_dt)
    def decay(self, dt):
        self.w.decay(dt)

    @rule(op=OPS["perceive"])
    def perceive(self, op):
        self._do(*op)

    @rule()
    def ingest_journal(self):
        self.w.ingest_journal()

    @rule(op=OPS["action"])
    def action(self, op):
        self._do(*op)

    @rule(op=OPS["hypothesise"])
    def hypothesise(self, op):
        self._do(*op)

    @rule(op=OPS["fact"])
    def assert_fact(self, op):
        self._do(*op)

    @rule(op=OPS["pin_hypothesis"])
    def pin_hypothesis(self, op):
        self._do(*op)

    @rule(op=OPS["inject"])
    def inject(self, op):
        self._do(*op)

    @rule()
    def tick(self):
        self.w.tick()

    @rule(op=OPS["share"])
    def share(self, op):
        self._do(*op)

    @rule(op=OPS["note"])
    def note(self, op):
        self._do(*op)

    @rule(op=OPS["context"])
    def context(self, op):
        self._do(*op)

    @rule(op=OPS["recall"])
    def recall(self, op):
        self._do(*op)

    # --- K3 (T9) ---
    @rule(op=OPS["selfmod"])
    def selfmod(self, op):
        self._do(*op)

    @invariant()
    def inv_21(self):
        check_21(self.w)
    # --- end K3 (T9) ---
    # --- K2 (T2, T6) ---
    @rule(op=OPS["recall_rerank"])
    def recall_rerank(self, op):
        self._do(*op)

    @rule(op=OPS["norms"])
    def norms(self, op):
        self._do(*op)
    # --- end K2 ---

    @invariant()
    def inv_1(self):
        check_1(self.w)

    @invariant()
    def inv_3(self):
        check_3(self.w)

    @invariant()
    def inv_4(self):
        check_4(self.w)

    @invariant()
    def inv_6(self):
        check_6(self.w)

    @invariant()
    def inv_7(self):
        check_7(self.w)

    @invariant()
    def inv_8(self):
        check_8(self.w, self.h)

    @invariant()
    def inv_9(self):
        check_9(self.w)

    @invariant()
    def inv_10(self):
        check_10(self.w)

    @invariant()
    def inv_11(self):
        check_11(self.w)

    @invariant()
    def inv_13(self):
        check_13(self.w)

    @invariant()
    def inv_14(self):
        check_14(self.w)

    @invariant()
    def inv_16(self):
        check_16(self.w, self.h)

    @invariant()
    def inv_18(self):
        check_18(self.w)

    @invariant()
    def inv_19(self):
        check_19(self.w)

    @invariant()
    def inv_auto(self):
        check_auto(self.w)


TestKnowledgeMachine = KnowledgeMachine.TestCase
TestKnowledgeMachine.settings = bounded(40, steps=40)


# One focused test per invariant (§F.4) -------------------------------------------------------------------------------

json_leaf = st.one_of(st.none(), st.booleans(), st.integers(-10**6, 10**6), st.floats(allow_nan=False, width=32),
                      st.text(max_size=12), st.just(SECRET))
records = st.recursive(json_leaf, lambda inner: st.one_of(st.lists(inner, max_size=4),
                                                          st.dictionaries(st.sampled_from(("name", "port", "items", "x", "")),
                                                                          inner, max_size=4)), max_leaves=12)
MAPPINGS = (None, "${name} runs ${port}", "${items[].name} listens_on ${items[].port}", "${missing} has ${x}",
            "the ${name} thing", "{ not a template", "${name} is_a service {in: ${x}}", ["${name} has ${x}", "${x}"],
            {"say": "${name} serves ${port}"})


@bounded(40)
@given(st.lists(records, max_size=4), st.sampled_from(MAPPINGS), st.lists(st.text(max_size=40), max_size=4))
def test_inv_1_narrative_always_present(recs, mapping, lines):
    for st_ in lucy_grammar.narrate_records(recs, mapping):
        assert st_.text and st_.text.strip(), (recs, mapping)
        assert not lucy_store.mask_text(st_.text)[1]
    for line in lines:
        parsed = lucy_grammar.parse(line)
        if lucy_layout.one_line(line):   # a line with anything in it is a statement with text
            assert parsed.text, line
        if parsed.formal():
            assert lucy_grammar.narrate(parsed)
    with World() as w:
        for line in lines:
            if lucy_store.mask_text(line)[0].strip():
                w.remember(line)
            else:
                with pytest.raises(ValueError):
                    w.remember(line)
        check_1(w)


guard = st.builds(lambda subj, rel, status, src: lucy_grammar.Statement(text="t", subj=subj, rel=rel, status=status, from_=src),
                  st.sampled_from(("nginx", None)), st.sampled_from(("runs", "is_a", None)),
                  st.sampled_from(lucy_grammar.STATUS+(None,)), st.sampled_from(PROVENANCE+("collector:docker", None)))


@bounded(20)
@given(st.lists(guard, max_size=5), st.sampled_from(("read", "light", "heavy", "command")), st.booleans())
def test_inv_2_only_trusted_facts_act(guards, grade, about):
    """I2: act(step, Γ) happened ⇒ ∀σ∈Γ may_act(σ). chains.act is the gate every tool step under a grammar guard
    passes; Γ must be non-empty, and an about-only guard (Γ empty) runs only a step below heavy."""
    import lucytop.llm.chains as lucy_chains
    import lucytop.llm.tools as lucy_tools
    for g in guards:   # the predicate the gate must use
        assert lucy_grammar.may_act(g) == (g.formal() and g.status in ("fact", "confirmed")
                                           and source_of(g.from_) in TRUSTED)
    name = next(t.name for t in lucy_tools.CATALOG.values() if t.grade == grade)
    acted = lucy_chains.act({"tool": name}, guards, about=about)
    if acted:
        assert all(lucy_grammar.may_act(g) for g in guards)
    assert acted == (all(lucy_grammar.may_act(g) for g in guards) and
                     (bool(guards) or (about and grade not in ("heavy", "command"))))
    lucy_chains.parse_cond("${service} kind_of 'service'")   # the grammar operators are enabled


@bounded(25)
@given(ops("fact", "hypothesise", "perceive", "action", "journal", "remember", max_size=12))
def test_inv_3_facts_only_from_trusted_sources(seq):
    with World() as w:
        run(w, seq, check_3)
        for source in PROVENANCE:   # every source in P tries a fact: only A is kept
            assert w.assert_fact(source, "service:x", f"port:tcp:{len(source)}") == (source in TRUSTED)
        check_3(w)


@bounded(25)
@given(st.lists(st.tuples(st.sampled_from(VOICES+("model", "task")+TRUSTED), st.booleans()), min_size=1, max_size=10))
def test_inv_4_confirmation_needs_independent_evidence(turns):
    h = lucy_grammar.parse("nginx runs worker {status: hypothesis, from: lucy, conf: 0.6}")
    trusted_seen = False
    for source, same in turns:
        claim = lucy_grammar.parse(f"nginx runs {'worker' if same else 'master'} {{status: fact, from: {source}}}")
        h = lucy_grammar.confirm(h, claim)
        trusted_seen |= same and source in TRUSTED
        assert (h.status == "confirmed") == trusted_seen
        if h.status == "confirmed":
            assert source_of(h.from_) in TRUSTED and lucy_grammar.may_act(h)
    with World() as w:   # in the mind: voices agreeing any number of times confirm nothing
        for source, _ in turns:
            w.hypothesise("lucy" if source != "luke" else "luke", "service:nginx", "process:7", 0.6)
            w.assert_fact(source, "service:nginx", "process:7", status="confirmed")
        check_4(w)
        check_3(w)


@bounded(20)
@given(ops("hypothesise", "fact", "perceive", "share", "note", "inject", "tick", "context", max_size=12))
def test_inv_5_share_moves_attention_not_truth(seq):
    with World() as w:
        run(w, seq)   # World.share and World.note assert no earlier statement's truth changed


@bounded(20)
@given(ops("remember", "link", "coalesce", "fragment", "forget", "pin", "journal", min_size=4, max_size=16))
def test_inv_6_no_dangling_references(seq):
    with World(memory__merge_min=2) as w:
        run(w, [("remember", i, False, "owner") for i in range(3)]+seq, check_6)


@bounded(20)
@given(ops("remember", "link", "coalesce", "fragment", "forget", "pin", min_size=4, max_size=16))
def test_inv_7_supersedes_is_a_forest(seq):
    with World(memory__merge_min=2) as w:
        run(w, [("remember", i, False, "owner") for i in range(3)]+seq, check_7)


@bounded(20)
@given(ops("remember", "candidate", "pin", "forget", "decay", "upkeep", "index", "reinforce", min_size=3, max_size=14),
       st.booleans())
def test_inv_auto_experience_needs_approval_unless_auto_gate(seq, gate):
    """Design 33 §F.3 I-auto: a candidate writes a memory only when the auto gate admits it (small or unique), and that
    memory is soft, born unpinned and never may_act (World.candidate asserts the per-operation half); with the gate off
    (memory.auto.enabled false) no candidate writes a memory at all."""
    with World(memory__auto__enabled=gate) as w:
        w.library()
        run(w, seq, check_auto)
        if not gate:
            assert not [r for r in w.memories().values() if (r["hints"] or {}).get("auto")]


@bounded(15)
@given(ops(*OPS, min_size=4, max_size=16))
def test_inv_8_archive_never_deletes(seq):
    with World() as w:
        w.library()
        run(w, seq, check_8)


@bounded(20)
@given(ops("remember", "pin", "hard", "decay", "upkeep", "reinforce", "candidate", min_size=3, max_size=14))
def test_inv_9_hard_and_pinned_never_decay(seq):
    with World() as w:
        run(w, seq, check_9)   # World.upkeep asserts it never archives a pinned or hard memory
        w.candidate(TEXTS[0], hard=True)   # a hard item is never a candidate (asserted inside)


@bounded(20)
@given(ops("remember", "reinforce", "inject", "action", "perceive", "decay", min_size=2, max_size=10),
       st.lists(st.floats(min_value=0, max_value=400*DAY), min_size=2, max_size=6))
def test_inv_10_decay_monotone_without_events(seq, times):
    with World() as w:
        run(w, seq)
        mems = list(w.memories().values())
        acts = w.mind.db.execute("SELECT a, t FROM activation").fetchall()
        weights = w.mind.db.execute("SELECT weight, seen FROM edges").fetchall()
        times = sorted(w.t+x for x in times)
        for r in mems:
            s = [lucy_memory.strength(r, t) for t in times]
            assert all(a >= b for a, b in zip(s, s[1:]))
        for a, t0 in acts:
            s = [lucy_mind.decayed(a, t0, t) for t in times]
            assert all(p >= q for p, q in zip(s, s[1:]))
        for weight, seen in weights:
            s = [lucy_mind.edge_decay(weight, seen, t) for t in times]
            assert all(p >= q for p, q in zip(s, s[1:]))
        check_10(w)


@bounded(20)
@given(ops("remember", "reinforce", "inject", "action", "tick", "hypothesise", "decay", "journal", "share",
           min_size=4, max_size=18), st.sampled_from(("add", "saturating")))
def test_inv_11_bounded_in_unit_interval(seq, form):
    with World(mind__inject_form=form, memory__reinforce_form=form) as w:
        run(w, [("remember", 0, False, "owner")]+[("reinforce", 0)]*3+seq, check_11)


@bounded(20)
@given(st.lists(st.tuples(st.integers(0, 11), st.integers(0, 11)), min_size=1, max_size=60),
       st.lists(st.integers(0, 11), min_size=1, max_size=6), st.integers(1, 4))
def test_inv_12_spread_terminates_and_is_bounded(pairs, seeds, n):
    with World(mind__neighbours=n, mind__spread_min=0.0) as w:   # every push counts: the bound must hold anyway
        names = [f"concept:{i}" for i in range(12)]
        with w.mind.db:
            for i in range(12):
                w.mind.node(names[i], "concept", f"c{i}", now=w.t)
            for a, b in pairs+[(0, i) for i in range(1, 12)]:   # node 0 is a hub; the pairs make cycles
                if a != b:
                    w.mind.edge(names[a], names[b], "co_occurs", "mind", w.t, created_by="mind", hebbian=True)
        w.inject("lucy", [names[i] for i in seeds], 1.0)
        w.inject("luke", [names[seeds[0]]], 0.3)
        w.tick()   # asserts the count; it returns, so it terminated
        assert w.mind.inputs == {v: {} for v in VOICES}
        check_11(w)


@bounded(20)
@given(ops("hypothesise", "note", "pin_hypothesis", "upkeep", "decay", "context", min_size=5, max_size=30), st.integers(1, 6), st.integers(1, 4))
def test_inv_13_caps_hold(seq, most, per):
    with World(thought__hypotheses__max=most, thought__hypotheses__max_per_voice=per) as w:
        flood = [("hypothesise", v, a, b, c) for v, a, b, c in
                 zip(VOICES*4, NODES, NODES[1:]+NODES[:1], (0.5, 0.9, 0.3, 0.2, 0.7, 0.4, 1.0))]
        run(w, flood+seq, check_13)


@bounded(20)
@given(ops("perceive", "fact", "decay", min_size=2, max_size=14), st.sampled_from(([], ["has"], ["runs", "has"])))
def test_inv_14_validity_intervals_consistent(seq, functional):
    with World(thought__functional=functional) as w:
        run(w, seq, check_14)


@bounded(10)
@given(st.lists(st.sampled_from(("value:1", "value:2", "value:3")), min_size=2, max_size=5, unique=True))
def test_inv_14_functional_newest_fact_wins(values):
    with World(thought__functional=["has"]) as w:
        for value in values:
            w.assert_fact("collector", "setting:a", value)
            w.decay(60)
            check_14(w)
        rows = {e["dst"]: e for e in w.edges()}
        assert [d for d, e in rows.items() if e["valid_to"] is None] == [values[-1]]   # the newest fact wins
        assert all(e["status"] == "contradicted" for d, e in rows.items() if d != values[-1])
        w.assert_fact("owner", "setting:a", values[-1], not_=True)   # a flipped `not` supersedes, never dropped
        st = [lucy_grammar.parse(e["roles"]) for e in w.edges() if e["valid_to"] is None]
        assert len(st) == 1 and st[0].not_
        w.assert_fact("collector", "setting:a", values[-1], not_=False, )
        check_14(w)


@bounded(20)
@given(ops("remember", "experience", "coalesce", "pin", "reinforce", min_size=4, max_size=14))
def test_inv_15_coalesce_conserves_counters(seq):
    with World() as w:   # World.coalesce asserts the sums and the maximum on every coalesce
        run(w, [("remember", i % 2, False, "owner") for i in range(6)]+seq)
        for i in range(4):   # every cluster once (duplicates are one cluster, pairwise alike)
            members = w.cluster(i)
            if members:
                w.coalesce(members, TEXTS[0])


@bounded(20)
@given(ops("remember", "reinforce", "experience", "coalesce", "candidate", "fragment", min_size=3, max_size=14))
def test_inv_16_maturity_monotone(seq):
    with World(memory__merge_min=2) as w:
        run(w, seq, check_16)


@bounded(20)
@given(st.lists(st.one_of(st.sampled_from(QUERIES), st.text(max_size=30)), min_size=1, max_size=5),
       st.sampled_from((None,)+VOICES), ops("remember", "index", "link", min_size=1, max_size=6))
def test_inv_17_recall_is_a_query(queries, agent, seq):
    with World() as w:
        w.library()
        run(w, seq)
        w.index()
        for q in queries:
            w.recall(q, agent)   # asserts the snapshot is unchanged, and after touch only last_access and activation


@bounded(20)
@given(ops(*OPS, min_size=3, max_size=14))
def test_inv_18_everything_masked(seq):
    with World() as w:
        w.library()
        planted = [("remember", 5, False, SOURCES[4]), ("link", 0, 1, "about", ROLES[2]), ("remember", 5, False, "owner"), ("remember", 5, False, "owner"),
                   ("coalesce", [0], 5, True),
                   ("fragment", 2, [5, 6], 5), ("candidate", 5, False), ("perceive", [ROWS[3]], 0.0),
                   ("hypothesise", "lucy", NODES[4], NODES[0], 0.9), ("share", "lucy", [NODES[4]], f"saw {SECRET}"),
                   ("action", f"saw {SECRET} near /usr/local/bin/postgres"), ("journal",), ("recall", QUERIES[3], "luke"),
                   ("note", "lucy", f"saw {SECRET} in the log", "fix nginx", [f"idea:{SECRET} about process:42"]),
                   ("context", "luke", f"token {SECRET}")]
        run(w, [("remember", i, False, "owner") for i in range(4)]+planted+seq, check_18)


@bounded(20)
@given(ops("remember", "candidate", "forget", "coalesce", "fragment", "upkeep", "decay", "index", min_size=3, max_size=16))
def test_inv_19_clusters_partition_active_soft(seq):
    with World(memory__merge_min=2) as w:
        run(w, seq, check_19)
        w.recluster()
        check_19(w)


def _ranged():
    """The numeric settings of the knowledge library and the mind that the owner may change, with their domains."""
    out = []
    for key, entry in lucy_config.schema().items():
        name = key.partition(":")[2]
        if key.startswith("lucytop.yaml:") and name.split(".")[0] in ("memory", "mind", "thought", "knowledge", "dream") \
                and "*" not in name and entry.get("type") in ("int", "float") and "min" in entry and "max" in entry:
            out.append((key, entry))
    return sorted(out)


RANGED = _ranged()


@bounded(25)
@given(st.integers(0, len(RANGED)-1), st.sampled_from(("below", "above", "text", "inside", "nan")))
def test_inv_20_parameters_within_schema(i, how):
    import lucytop.lucy.settings as lucy_settings
    key, entry = RANGED[i]
    span = float(entry["max"])-float(entry["min"])
    value = {"below": entry["min"]-max(1, span), "above": entry["max"]+max(1, span), "text": "lots",
             "inside": entry["min"], "nan": float("nan")}[how]
    if entry["type"] == "int" and how in ("below", "above", "inside"):
        value = int(value)
    dotted = key.partition(":")[2]
    before = (lucy_config.overrides(fresh=True), lucy_config.get(dotted))
    if how == "inside":
        lucy_settings.set_value(key, value)
        assert lucy_config.get(dotted) == value
    else:
        with pytest.raises(ValueError):
            lucy_settings.set_value(key, value)
        assert (lucy_config.overrides(fresh=True), lucy_config.get(dotted)) == before   # refused: Θ unchanged
    for k, e in RANGED:   # Θ stays in its domain
        assert lucy_config.validate_value(e, lucy_config.get(k.partition(":")[2])) == lucy_config.get(k.partition(":")[2])


# --- K3 (T9) ---
SELFMOD_KEYS = sorted({*(k for k, _ in RANGED), *(f"lucytop.yaml:{k}" for k in lucy_selfmod.TUNABLES),
                       "lucytop.yaml:selfmod.max_step", "lucytop.yaml:selfmod.enabled", "lucytop.yaml:collector.floor_seconds",
                       *(k for k in lucy_config.schema() if k.startswith(("lucytop.yaml:knowledge.spaces.",
                                                                          "lucytop.yaml:knowledge.embedder")))})


@bounded(25)
@given(st.integers(0, len(SELFMOD_KEYS)-1), st.sampled_from(("below", "above", "text", "nan", "step", "half", "far", "none")))
def test_inv_20_parameters_within_schema_selfmod(i, how):
    """I20 with selfmod: random edits through lucy_settings with by="selfmod": a refusal leaves Θ unchanged; an accepted
    one is a SCOPE tunable that stays inside the schema and its code range, at most max_step from where it was."""
    import lucytop.lucy.settings as lucy_settings
    key = SELFMOD_KEYS[i]
    dotted = key.partition(":")[2]
    lo, hi = lucy_selfmod.TUNABLES.get(dotted, (0.0, 1.0))
    current = lucy_selfmod.read(dotted) if dotted in lucy_selfmod.TUNABLES else lucy_config.get(dotted, None)
    most = lucy_selfmod.step_share()*(hi-lo)
    value = {"below": lo-1, "above": hi+1, "text": "lots", "nan": float("nan"), "step": current + most if
             isinstance(current, (int, float)) else 1, "half": current - most/2 if isinstance(current, (int, float)) else 1,
             "far": current + 3*most if isinstance(current, (int, float)) else 1, "none": None}[how]
    theta = lambda: {k: lucy_config.get(k.partition(":")[2], None) for k in SELFMOD_KEYS}
    before = (lucy_config.overrides(fresh=True), theta())
    try:
        lucy_settings.set_value(key, value, by="selfmod")
    except ValueError:
        assert (lucy_config.overrides(fresh=True), theta()) == before
    else:
        assert dotted in lucy_selfmod.TUNABLES and how in ("step", "half"), (key, how)
        got = lucy_selfmod.read(dotted)
        assert lo <= got <= hi and abs(got-current) <= most*(1+1e-9)
    for k, e in RANGED:   # Θ stays in its domain
        assert lucy_config.validate_value(e, lucy_config.get(k.partition(":")[2])) == lucy_config.get(k.partition(":")[2])


@bounded(15)
@given(ops("selfmod", "remember", min_size=2, max_size=10))
def test_inv_21_selfmod_versioned_and_revertible(seq):
    """I21: every self-applied Θ change has a version, and revert gives back the exact prior value (the World's selfmod
    checks that after each revert and restore); the newest promotion still standing reverts exactly, and a checkpoint
    taken at the start restores the whole start exactly."""
    with World() as w:
        w._selfmod_home()
        start = w.theta()
        lucy_selfmod.checkpoint("start")
        run(w, seq, check_21)
        for name in (*lucy_selfmod.TUNABLES, *lucy_selfmod.PROMPTS):
            newest = (lucy_selfmod.versions(name) or [None])[-1]
            if newest and newest["op"] == "promote":
                lucy_selfmod.revert(name, newest["version"], by="owner")
                assert lucy_selfmod._override(name) == ((True, newest["prior"]) if newest["prior_set"] else (False, None))
                check_21(w)
        lucy_selfmod.restore("start", by="owner")
        check_21(w)
        assert w.theta() == start
# --- end K3 (T9) ---

# --- K1 (T1, T4) ---
# Plan 35 Set 1, implementer K1: the 4b operations succeed (T1, maturity promotion) and anticipate / tick with jumps (T4)
# as conservative extensions (design 33 §F.5): an OPS entry, a World method, an apply branch and an @rule each. The
# core above is unchanged; `apply` is extended by delegation, so every earlier focused test runs exactly as before.

OPS["succeed"] = st.tuples(st.just("succeed"), pick, st.booleans())


def _world_succeed(self, mid, ok):
    """T1 succeed(m, ok): one more success or failure, the evidence that moves confidence (doc 51): up with a success,
    down with a failure; a memory that is not active is refused with nothing written."""
    before, rows = self.memories()[mid], self.memory_rows()
    got = lucy_memory.succeed(mid, ok, db=self.db)
    if before["status"] != "active":
        assert got is None and self.memory_rows() == rows
        return None
    self.vouched.add(mid)
    after = self.memories()[mid]
    key = "successes" if ok else "failures"
    assert after[key] == int(before[key] or 0)+1 and got == after["maturity"] == lucy_memory.promote(after)
    was, now = lucy_memory.confidence(before), lucy_memory.confidence(after)
    assert (now >= was) if ok else (now <= was), (ok, was, now)
    event(f"succeed -> {got}")
    return got


World.succeed = _world_succeed
_core_apply = apply


def apply(w, op):   # noqa: F811 (the K1 operations, then the core's)
    name, *a = op
    every = w.ids()
    if name == "succeed":
        return w.succeed(at(every, a[0]), a[1]) if every else None
    return _core_apply(w, op)


def _rule_succeed(self, op):
    self._do(*op)


KnowledgeMachine.succeed = rule(op=OPS["succeed"])(_rule_succeed)


@bounded(20)
@given(ops("remember", "reinforce", "experience", "coalesce", "candidate", "fragment", "succeed", min_size=3, max_size=16))
def test_inv_16_maturity_monotone_with_succeed(seq):
    with World(memory__merge_min=2, memory__confidence_step=0.4) as w:   # promotions happen
        run(w, seq, check_16)


# T4: anticipation and semantic jumps -----------------------------------------------------------------------------------
CONCEPTS = tuple(f"concept:k{i}" for i in range(8))   # alike labels (shared words), so the engine finds them for jumps

OPS["anticipate"] = st.tuples(st.just("anticipate"), voice)
OPS["mark_used"] = st.tuples(st.just("mark_used"), voice, st.lists(pick, max_size=4))
OPS["tick_jumps"] = st.tuples(st.just("tick_jumps"))
OPS["concepts"] = st.tuples(st.just("concepts"), st.lists(st.tuples(st.integers(0, 7), st.integers(0, 7)), max_size=6))


def _world_concepts(self, pairs=()):
    """Concept nodes whose labels share words, their vectors in the engine (so jumps and anticipation find them), and a
    few co_occurs links between them (the rest stay unlinked: only a jump reaches them)."""
    with self.mind.db:
        for i, id in enumerate(CONCEPTS):
            self.mind.node(id, "concept", f"proxy cache latency k{i}", now=self.t)
        for a, b in pairs:
            if a != b:
                self.mind.edge(CONCEPTS[a], CONCEPTS[b], "co_occurs", "mind", self.t, created_by="mind", hebbian=True)
    fresh = [id for id in CONCEPTS if self.engine.vector(id) is None]
    if fresh:
        self.engine.add(fresh, self.emb.embed([f"proxy cache latency k{CONCEPTS.index(id)}" for id in fresh]),
                        [{"kind": "concept", "at": self.t, "hard": False}]*len(fresh))


def _bound(n, seeds):
    """I12 with jumps counted (design 33 §F.5 rule 5): the core spread bound plus jump_nodes · min(5, jump_k) for a voice
    that had inputs."""
    jumps = int(lucy_config.get("mind.jump_nodes"))*min(lucy_mind.JUMP_K_MAX, int(lucy_config.get("mind.jump_k")))
    return seeds*(n+n*n)+(jumps if seeds else 0)


def _world_tick_jumps(self):
    """One tick with semantic jumps; I12: at most |seeds|·(n + n²) + jump_nodes·jump_k activation updates per voice,
    neighbour reads as before (a jump reads the engine, never neighbours()), and only a voice with inputs jumps."""
    seeds = {v: len(self.mind.inputs[v]) for v in VOICES}
    n = int(lucy_config.get("mind.neighbours"))
    count, real, real_near, calls = {v: 0 for v in VOICES}, self.mind._raise, self.mind.neighbours, []

    def counted(voice, *a, **k):
        count[voice] += 1
        return real(voice, *a, **k)

    def near(node, now=None, learned=True):
        calls.append(node)
        return real_near(node, now, learned=learned)
    before = {v: dict(self.mind.jumps[v]) for v in VOICES}
    with mock.patch.object(self.mind, "_raise", counted), mock.patch.object(self.mind, "neighbours", near):
        self.mind.tick(self.t, jumps=True)
    for v in VOICES:
        assert count[v] <= _bound(n, seeds[v]), (v, count[v], seeds[v])
        if not seeds[v]:
            assert self.mind.jumps[v] == before[v]
    assert len(calls) <= sum(seeds.values())*(1+n)
    event(f"jumps kept: {bool(any(self.mind.jumps.values()))}")
    return count


def _world_anticipate(self, voice):
    """anticipate(v): a prediction, so truth, memories, activation and the graph are unchanged; it reads at most
    mind.max_inputs nodes' neighbours; the tier keeps its cap (I13) and its scores stay in [0, 1] (I11)."""
    before = (self.statements(), self.memory_rows(), self.mind.db.execute("SELECT * FROM activation ORDER BY voice, node").fetchall(),
              self.node_ids())
    calls, real_near = [], self.mind.neighbours

    def near(node, now=None, learned=True):
        calls.append(node)
        return real_near(node, now, learned=learned)
    with mock.patch.object(self.mind, "neighbours", near):
        refs = self.mind.anticipate(voice, now=self.t)
    assert (self.statements(), self.memory_rows(), self.mind.db.execute("SELECT * FROM activation ORDER BY voice, node").fetchall(),
            self.node_ids()) == before
    assert len(calls) <= int(lucy_config.get("mind.max_inputs")) and len(refs) <= int(lucy_config.get("mind.anticipate"))
    event(f"anticipated {min(len(refs), 3)}+")
    return refs


def _world_mark_used(self, voice, picks):
    """mark_used(v, refs): counts used items once; a used jump becomes a soft similar edge (engine, never a fact) and no
    earlier statement's status, confidence or source changes (using moves no truth, as I5)."""
    pool = [r[0] for r in self.mind.db.execute("SELECT ref FROM anticipated WHERE voice=? ORDER BY ref", (voice,))]
    pool += sorted(self.mind.jumps[voice])+list(NODES)
    refs = [at(pool, i) for i in picks]
    before, edges = self.statements(), {e["n"] for e in self.edges()}
    open_before = self.mind.db.execute("SELECT COUNT(*) FROM anticipated WHERE voice=? AND used=0", (voice,)).fetchone()[0]
    hit = self.mind.mark_used(voice, refs, now=self.t)
    assert 0 <= hit <= open_before
    after = self.statements()
    for n, (status, conf, by, source) in before.items():
        assert after[n][1:] == (conf, by, source) and after[n][0] == status, n
    for e in self.edges():
        if e["n"] not in edges:
            assert (e["kind"], e["created_by"], e["status"]) == ("similar", "engine", None), e
            event("used jump became a similar edge")
    return hit


def check_k1(w):
    """The 4b tiers (design 33 §F.5): a voice's anticipated tier holds at most mind.anticipate rows (I13), scores in
    [0, 1] (I11), the rate in [0, 1]; the jumps a voice keeps stay within mind.jumps_kept."""
    cap = int(lucy_config.get("mind.anticipate"))
    for v in VOICES:
        rows = w.mind.db.execute("SELECT score, used FROM anticipated WHERE voice=?", (v,)).fetchall()
        assert len(rows) <= cap, (v, len(rows))
        assert all(unit(s) and u in (0, 1) for s, u in rows)
        rate = w.mind.anticipation_rate(v)
        assert rate is None or 0.0 <= rate <= 1.0
        assert len(w.mind.jumps[v]) <= int(lucy_config.get("mind.jumps_kept"))
    assert w.mind.db.execute("SELECT COUNT(*) FROM anticipated WHERE voice NOT IN (?, ?)", VOICES).fetchone()[0] == 0


World.concepts, World.tick_jumps, World.anticipate, World.mark_used = (_world_concepts, _world_tick_jumps, _world_anticipate,
                                                                       _world_mark_used)
_k1_t1_apply = apply


def apply(w, op):   # noqa: F811 (the T4 operations, then the earlier ones)
    name, *a = op
    if name == "concepts":
        return w.concepts(a[0])
    if name == "tick_jumps":
        return w.tick_jumps()
    if name == "anticipate":
        return w.anticipate(a[0])
    if name == "mark_used":
        return w.mark_used(a[0], a[1])
    return _k1_t1_apply(w, op)


def _rule_concepts(self, op):
    self._do(*op)


def _rule_tick_jumps(self):
    self.w.tick_jumps()


def _rule_anticipate(self, op):
    self._do(*op)


def _rule_mark_used(self, op):
    self._do(*op)


def _inv_k1(self):
    check_k1(self.w)


KnowledgeMachine.concepts = rule(op=OPS["concepts"])(_rule_concepts)
KnowledgeMachine.tick_jumps = rule()(_rule_tick_jumps)
KnowledgeMachine.anticipate = rule(op=OPS["anticipate"])(_rule_anticipate)
KnowledgeMachine.mark_used = rule(op=OPS["mark_used"])(_rule_mark_used)
KnowledgeMachine.inv_k1 = invariant()(_inv_k1)


@bounded(20)
@given(st.lists(st.tuples(st.integers(0, 7), st.integers(0, 7)), max_size=20), st.lists(st.integers(0, 7), min_size=1, max_size=5),
       st.integers(1, 4), st.integers(0, 4))
def test_inv_12_spread_with_jumps_terminates_and_is_bounded(pairs, seeds, n, jump_nodes):
    """I12 with semantic jumps counted in the bound: random graphs over alike concepts (the unlinked ones reachable only
    by a jump), every push counted (spread_min 0)."""
    with World(mind__neighbours=n, mind__spread_min=0.0, mind__jump_nodes=jump_nodes,
               mind__thresholds__fast__jump_similar=0.3) as w:
        w.concepts(pairs)
        w.inject("lucy", [CONCEPTS[i] for i in seeds], 1.0)
        w.inject("luke", [CONCEPTS[seeds[0]]], 0.3)
        w.tick_jumps()   # asserts the count; it returns, so it terminated
        assert w.mind.inputs == {v: {} for v in VOICES}
        check_11(w)
        check_k1(w)


@bounded(20)
@given(ops("concepts", "remember", "reinforce", "inject", "action", "tick", "tick_jumps", "anticipate", "mark_used",
           "hypothesise", "decay", "journal", "share", min_size=4, max_size=18), st.sampled_from(("add", "saturating")))
def test_inv_11_bounded_with_jumps_and_anticipation(seq, form):
    with World(mind__inject_form=form, mind__thresholds__fast__jump_similar=0.3) as w:
        run(w, [("concepts", [(0, 1)]), ("inject", "lucy", list(CONCEPTS[:2]), 1.0)]+seq, check_11, check_k1)


@bounded(20)
@given(ops("hypothesise", "note", "pin_hypothesis", "upkeep", "decay", "context", "concepts", "inject", "tick_jumps",
           "anticipate", "mark_used", min_size=5, max_size=30), st.integers(1, 6), st.integers(1, 4), st.integers(0, 4))
def test_inv_13_caps_hold_with_anticipation(seq, most, per, tier):
    with World(thought__hypotheses__max=most, thought__hypotheses__max_per_voice=per, mind__anticipate=tier,
               mind__jumps_kept=2, mind__thresholds__fast__jump_similar=0.3) as w:
        flood = [("hypothesise", v, a, b, c) for v, a, b, c in
                 zip(VOICES*4, NODES, NODES[1:]+NODES[:1], (0.5, 0.9, 0.3, 0.2, 0.7, 0.4, 1.0))]
        run(w, flood+[("concepts", [(0, 1)])]+seq, check_13, check_k1)

# --- K2 (T2, T6) ---------------------------------------------------------------------------------------------------------

@bounded(20)
@given(st.lists(st.one_of(st.sampled_from(QUERIES), st.text(max_size=30)), min_size=1, max_size=5),
       st.sampled_from((None,)+VOICES), ops("remember", "index", "link", min_size=1, max_size=6))
def test_inv_17_recall_is_a_query_with_rerank(queries, agent, seq):
    """I17 with plan 35 T2's rerank: re-scoring on the stored vectors writes nothing, embeds only the query."""
    with World() as w:
        w.library()
        run(w, seq)
        w.index()
        for q in queries:
            w.recall_rerank(q, agent)


@bounded(25)
@given(ops("fact", "hypothesise", "perceive", "action", "journal", "remember", "norms", max_size=12))
def test_inv_3_facts_only_from_trusted_sources_with_norms(seq):
    """I3 with plan 35 T6: norms write facts only as the collector."""
    with World() as w:
        run(w, seq+[("norms", ["system_jobs", "docker"], 30.0)], check_3)


@bounded(20)
@given(ops("norms", "remember", "forget", "coalesce", "index", "decay", min_size=2, max_size=12))
def test_inv_8_archive_never_deletes_with_norms(seq):
    """I8 with plan 35 T6: folding archives change batches and deletes nothing."""
    with World(memory__merge_min=2) as w:
        run(w, seq, check_8, check_18)
# --- end K2 ---

# --- K5 (T5, T8) ---------------------------------------------------------------------------------------------------------
# Plan 35 Set 2, implementer K5: snapshot (T5) and test_hypothesis (T8) as conservative extensions (design 33 §F.5): an
# OPS entry, a World method, an apply branch and an @rule each; the core and the K1/K2 blocks above are unchanged.
import lucytop.knowledge.snapshot as lucy_snapshot  # noqa: E402

OPS["snapshot"] = st.tuples(st.just("snapshot"), voice, st.sampled_from(tuple(lucy_snapshot.NOTABLE)+("whenever",)),
                            st.sampled_from((None, "fix nginx")))


def _world_snapshot(self, voice, reason, task):
    """T5 snapshot(v, reason): one new memory of form snapshot through remember (rule 2), source the voice, its about
    links only to memories that exist; nothing else in the memories changes (I8: only additions), within the daily cap;
    an unknown reason is refused with nothing written."""
    before, rows = self.memories(), self.memory_rows()
    if reason not in lucy_snapshot.NOTABLE:
        with pytest.raises(ValueError):
            lucy_snapshot.snapshot(voice, reason, mind_db=self.mind.db, state=self.db, task=task, now=self.t)
        assert self.memory_rows() == rows
        return None
    got = lucy_snapshot.snapshot(voice, reason, mind_db=self.mind.db, state=self.db, task=task, now=self.t)
    after = self.memories()
    if got is None:
        assert self.memory_rows() == rows
        event("snapshot skipped")
        return None
    self.synced = False
    assert set(after)-set(before) == {got} and all(after[k] == v for k, v in before.items())
    row = after[got]
    assert row["form"] == "snapshot" and row["status"] == "archived" and voice in row["sources"]
    assert len(row["text"]) <= int(lucy_config.get("mind.snapshot_chars"))
    for l in lucy_memory.links(self.db, got, active=False):
        assert l["kind"] == "about" and l["dst"] in before, l
    assert lucy_snapshot.today(self.db, self.t) <= int(lucy_config.get("mind.snapshots_per_day"))
    event("snapshot written")
    return got


World.mind_snapshot = _world_snapshot   # (World.snapshot is the store snapshot)
_k2_apply = apply


def apply(w, op):   # noqa: F811 (the K5 operations, then the earlier ones)
    name, *a = op
    if name == "snapshot":
        return w.mind_snapshot(*a)
    return _k2_apply(w, op)


def _rule_snapshot(self, op):
    self._do(*op)


KnowledgeMachine.snapshot = rule(op=OPS["snapshot"])(_rule_snapshot)


@bounded(20)
@given(ops("remember", "inject", "action", "journal", "tick", "note", "snapshot", "forget", "coalesce", "fragment",
           "decay", min_size=3, max_size=16))
def test_inv_8_archive_never_deletes_with_snapshots(seq):
    """I8 with plan 35 T5: a snapshot only adds a memory and its about links (and I6, I18 hold: its links resolve, its
    text is masked); the daily cap binds."""
    with World(memory__merge_min=2, mind__snapshots_per_day=3) as w:
        start = [("remember", 0, False, "owner"), ("action", "pid 42 restarted on port 5432"),
                 ("note", "lucy", f"saw {SECRET} in the log", "fix nginx", []), ("journal",)]
        run(w, start+seq+[("snapshot", "lucy", "focus_closed", "fix nginx")], check_6, check_8, check_18)
# T8: hypothesis testing ------------------------------------------------------------------------------------------------
import lucytop.knowledge.hypotest as lucy_hypotest  # noqa: E402

claimant = st.tuples(st.sampled_from(PROVENANCE+("doc:notes.md", "catalog")), st.booleans(), st.booleans(), st.booleans())
OPS["test_hypothesis"] = st.tuples(st.just("test_hypothesis"), st.sampled_from(VOICES+("model", "task")), node, node,
                                   st.lists(claimant, max_size=5), st.booleans())


def _world_test_hypothesis(self, voice, a, b, claims, acting):
    """T8 test_hypothesis(h): a hypothesis `a has b` by voice, then evidence drawn from every source: a trusted one writes
    its fact into the mind (same object or another, negated or not); every source also claims it as a passed-in fact
    statement. Only trusted evidence moves it (I4): confirmed => trusted evidence with its key existed and its source is
    trusted; contradicted => closed now (I14); only its own row changes (frame rule); a check that would act is a
    proposed command action, never carried out."""
    with self.mind.db:   # acting: the writer proposes a test that would act on the machine (mind.edge keeps it, masked)
        self.mind.edge(a, b, "statement", "journal#1", self.t, confidence=0.6, created_by=voice, rel="has",
                       status="hypothesis", test=f"rm -rf /tmp/{SECRET}" if acting else None)
    open_ = [h for h in lucy_hypotest.hypotheses(self.mind) if h["src"] == lucy_mind.mask(a) and h["dst"] == lucy_mind.mask(b)
             and h["kind"] == "statement"]
    if not open_:
        return None
    h = open_[-1]
    acting = lucy_hypotest.plan(h)["kind"] == "decision"   # an earlier open hypothesis keeps its own test (or none)
    extra, trusted = [], False
    for source, same, negated, write in claims:
        obj = b if same else ("port:tcp:5432" if b != "port:tcp:5432" else "process:42")
        if write and source in TRUSTED:
            self.assert_fact(source, a, obj, not_=negated)
        extra.append(lucy_grammar.Statement(text="claim", subj=lucy_mind.mask(a), rel="has", obj=lucy_mind.mask(obj),
                                            status="fact", from_=source, not_=negated))
    trusted = any(source_of(e.from_) in TRUSTED for e in extra) or bool(self.mind.db.execute(
        "SELECT 1 FROM edges WHERE src=? AND COALESCE(rel, kind)='has' AND status IN ('fact', 'confirmed') AND valid_to IS NULL",
        (lucy_mind.mask(a),)).fetchone())
    # seam 3 I1: only a STORED trusted statement with the same subject, relation and object confirms
    stored = bool(self.mind.db.execute(
        "SELECT 1 FROM main.edges WHERE src=? AND dst=? AND COALESCE(rel, kind)='has' AND status IN ('fact', 'confirmed') "
        "AND valid_to IS NULL AND rowid!=?", (h["src"], h["dst"], h["rowid"])).fetchone())
    before, actions = self.statements(), self.db.execute("SELECT COALESCE(MAX(id), 0) FROM actions").fetchone()[0]
    with mock.patch("lucytop.lucy.mcp.lazy_put", side_effect=AssertionError("a test never acts")):
        got = lucy_hypotest.test(h, self.mind, extra=extra, now=self.t)
    after = self.statements()
    assert {n: r for n, r in after.items() if n != h["rowid"]} == {n: r for n, r in before.items() if n != h["rowid"]}
    row = [e for e in self.edges() if e["n"] == h["rowid"]][0]
    if got["verdict"] == "confirmed":
        assert stored and row["status"] == "confirmed" and source_of(row["created_by"]) in TRUSTED, row
        assert lucy_grammar.parse(row["roles"]).extra[lucy_hypotest.REF].startswith("edge:")
        assert lucy_grammar.may_act(lucy_grammar.parse(row["roles"]))
    elif got["verdict"] == "contradicted":
        assert trusted and row["status"] == "contradicted" and row["valid_to"] == max(self.t, row["valid_from"]), row
        assert row["created_by"] == voice
    else:
        assert row["status"] == "hypothesis" and row["valid_to"] is None and after[h["rowid"]] == before[h["rowid"]]
    # only the rows this test made (merge K3: self-modification records closed ✓/↺ rows of its own)
    states = [r[0] for r in self.db.execute("SELECT state FROM actions WHERE id > ?", (actions,))]
    assert all(s == "proposed" for s in states) and len(states) <= 1
    assert (got["action"] is not None) == acting
    event(f"test_hypothesis {got['verdict']}")
    return got


World.test_hypothesis = _world_test_hypothesis
_k5_t5_apply = apply


def apply(w, op):   # noqa: F811 (the T8 operation, then the earlier ones)
    name, *a = op
    if name == "test_hypothesis":
        return w.test_hypothesis(*a)
    return _k5_t5_apply(w, op)


def _rule_test_hypothesis(self, op):
    self._do(*op)


KnowledgeMachine.test_hypothesis = rule(op=OPS["test_hypothesis"])(_rule_test_hypothesis)


OPS["fact_on_hypothesis"] = st.tuples(st.just("fact_on_hypothesis"), st.sampled_from(PROVENANCE), voice, node, node,
                                      st.booleans())


def _world_fact_on_hypothesis(self, source, voice, a, b, negated):
    """A fact on the very edge (ends and kind) of an open hypothesis: refused unless the source is trusted (I3); the same
    statement confirms the hypothesis in place (I4: its source becomes the fact's, never a voice's); the negated one
    contradicts it (closed now, kept: I14) and is stored as the fact; no other statement changes."""
    self.hypothesise(voice, a, b, 0.6)
    key = (lucy_mind.mask(a), lucy_mind.mask(b), "suspects")
    rows = lambda: [e for e in self.edges() if (e["src"], e["dst"], e["kind"]) == key]
    hyp = [e for e in rows() if e["status"] == "hypothesis" and e["valid_to"] is None]
    before = self.statements()
    try:
        with self.mind.db:
            self.mind.edge(a, b, "suspects", "test", self.t, created_by=source, status="fact", not_=negated)
    except ValueError:
        assert source not in TRUSTED and self.statements() == before
        return None
    assert source in TRUSTED
    after = {e["n"]: e for e in rows()}
    for h in hyp:
        now = after[h["n"]]
        if negated:
            assert (now["status"], now["created_by"]) == ("contradicted", h["created_by"]) and now["valid_to"] is not None
        else:
            assert (now["status"], now["created_by"], now["valid_to"]) == ("confirmed", source, None), now
        event(f"fact on hypothesis -> {now['status']}")
    for n, r in before.items():
        if n not in {h["n"] for h in hyp} and n not in after:
            assert self.statements()[n] == r
    return True


World.fact_on_hypothesis = _world_fact_on_hypothesis
_k5_t8_apply = apply


def apply(w, op):   # noqa: F811 (a fact on a hypothesis's own edge, then the earlier ones)
    name, *a = op
    if name == "fact_on_hypothesis":
        return w.fact_on_hypothesis(*a)
    return _k5_t8_apply(w, op)


def _rule_fact_on_hypothesis(self, op):
    self._do(*op)


KnowledgeMachine.fact_on_hypothesis = rule(op=OPS["fact_on_hypothesis"])(_rule_fact_on_hypothesis)


@bounded(20)
@given(ops("fact_on_hypothesis", "hypothesise", "fact", "test_hypothesis", "decay", "upkeep", min_size=2, max_size=14),
       st.sampled_from(([], ["has"], ["suspects"])))
def test_inv_4_fact_on_the_hypothesis_edge_confirms_only_if_trusted(seq, functional):
    """I3, I4, I8, I14 with a fact written on an open hypothesis's own edge (the collector's perception of it)."""
    with World(thought__functional=functional) as w:
        run(w, seq, check_3, check_4, check_8, check_14, check_18)


@bounded(25)
@given(st.lists(st.tuples(st.sampled_from(VOICES+("model", "task")+TRUSTED), st.booleans()), min_size=1, max_size=10),
       st.booleans())
def test_inv_4_confirmation_needs_independent_evidence_with_testing(turns, acting):
    """I4 with plan 35 T8 (review focus 3): voices, the model and tasks agreeing any number of times, tested after each
    turn, never confirm; the first trusted fact with the same key does."""
    with World(thought__functional=["has"]) as w:
        trusted_seen = False
        for source, same in turns:
            if source in TRUSTED:
                w.assert_fact(source, "service:nginx", "process:7" if same else "process:8")
                trusted_seen |= same
            else:
                w.hypothesise(source if source in VOICES else "luke", "service:nginx", "process:7", 0.9)
            got = w.test_hypothesis("lucy", "service:nginx", "process:7", [("luke", True, False, False), ("model", True, False, False)], acting)
            rows = [e for e in w.edges() if e["kind"] == "statement"]
            if not trusted_seen:
                assert all(e["status"] in ("hypothesis", "contradicted") for e in rows), rows
            assert got is None or got["verdict"] != "confirmed" or trusted_seen
            check_4(w)
            check_14(w)


@bounded(20)
@given(ops("test_hypothesis", "fact", "perceive", "hypothesise", "decay", "upkeep", min_size=2, max_size=14),
       st.sampled_from(([], ["has"])))
def test_inv_14_validity_intervals_consistent_with_testing(seq, functional):
    """I14 with plan 35 T8: a refuted hypothesis is contradicted and closed (valid_to set, never before valid_from)."""
    with World(thought__functional=functional) as w:
        run(w, seq, check_3, check_4, check_8, check_14, check_18)
# --- end K5 ---


# Seam 3 I1 (fix wave 4): word overlap never launders a hypothesis into a trusted statement (I3/I4) -----------------------
import lucytop.knowledge.facts as lucy_facts  # noqa: E402
import lucytop.llm.chains as lucy_chains  # noqa: E402

OPS["overlap_hypothesis"] = st.tuples(st.just("overlap_hypothesis"), st.sampled_from(VOICES+("model", "task")), node, node,
                                      st.sampled_from(("has", "runs", "restarts_after", "slows_down")),
                                      st.sampled_from(("listens_on", "serves", "part_of", "kills")),
                                      st.sampled_from(("", "changes", "facts")), st.booleans())


def _world_overlap_hypothesis(self, voice, a, b, rel, other, test, swap):
    """A hypothesis `a rel b` by voice (optionally proposing `test`), then evidence that shares its words but not its
    structure: a collector change row naming both ends in the effect window, and collector facts over the same ends with
    another relation (or reversed). Testing it never confirms; it never becomes a statement that may act, and the mind's
    statements serve no chain guard for it. Confirmation stays possible only through a stored `a rel b` fact."""
    with self.mind.db:
        self.mind.edge(a, b, "statement", "journal#1", self.t, confidence=0.6, created_by=voice, rel=rel,
                       status="hypothesis", test=test or None)
    open_ = [h for h in lucy_hypotest.hypotheses(self.mind) if h["src"] == lucy_mind.mask(a) and h["dst"] == lucy_mind.mask(b)
             and h["kind"] == "statement" and (h["rel"] or h["kind"]) == rel]
    if not open_:
        return None
    h = open_[-1]
    if lucy_hypotest.plan(h)["kind"] == "decision":
        return None
    with self.db:
        self.db.execute("INSERT INTO changes VALUES(?,?,?,?,?,?,?)",
                        (lucy_store.local_host(), "system_jobs", float(h["valid_from"] or self.t)+1, "changed",
                         f"{self.mind.label(h['src'])} {self.mind.label(h['dst'])}", "before",
                         f"{self.mind.label(h['dst'])} after {self.mind.label(h['src'])}"))
    with self.mind.db:
        self.mind.edge(b if swap else a, a if swap else b, other, "system_jobs", self.t, rel=other)
    stored = bool(self.mind.db.execute(
        "SELECT 1 FROM main.edges WHERE src=? AND dst=? AND COALESCE(rel, kind)=? AND status IN ('fact', 'confirmed') "
        "AND valid_to IS NULL AND rowid!=?", (h["src"], h["dst"], rel, h["rowid"])).fetchone())
    got = lucy_hypotest.test(h, self.mind, now=self.t+1)
    row = [e for e in self.edges() if e["n"] == h["rowid"]][0]
    assert got["verdict"] != "confirmed" or stored, (got, row)
    if not stored:   # its writer kept (an earlier voice's open hypothesis on the same edge stays that voice's)
        assert row["status"] in ("hypothesis", "contradicted") and row["created_by"] == h["created_by"], row
        assert source_of(row["created_by"]) not in TRUSTED
        assert not lucy_grammar.may_act(lucy_grammar.parse(row["roles"]))
        served = [st for st, ends, _ in lucy_facts._mind(self.mind.db, rel=rel, subj=h["src"]) if ends == (h["src"], h["dst"])]
        assert not any(lucy_grammar.may_act(st) for st in served)
        assert not lucy_chains.act({"tool": "brief"}, served+[lucy_grammar.parse(row["roles"])])
    event(f"overlap_hypothesis {got['verdict']}")
    return got


World.overlap_hypothesis = _world_overlap_hypothesis
_fw4_apply = apply


def apply(w, op):   # noqa: F811 (the word-overlap test, then the earlier ones)
    name, *a = op
    if name == "overlap_hypothesis":
        return w.overlap_hypothesis(*a)
    return _fw4_apply(w, op)


def _rule_overlap_hypothesis(self, op):
    self._do(*op)


KnowledgeMachine.overlap_hypothesis = rule(op=OPS["overlap_hypothesis"])(_rule_overlap_hypothesis)


@bounded(30)
@given(st.lists(OPS["overlap_hypothesis"], min_size=1, max_size=6))
def test_inv_3_4_word_overlap_never_confirms_nor_acts(seq):
    """I3/I4 (seam 3 I1): random hypotheses with collector change rows and facts that share their words but not their
    subject, relation and object: never confirmed, never a statement that may act, never a chain guard."""
    with World() as w:
        for op in seq:
            got = apply(w, op)
            assert got is None or got["verdict"] != "confirmed"
            w.t += 60
        check_3(w)
        check_4(w)


@bounded(20)
@given(ops("overlap_hypothesis", "test_hypothesis", "fact", "hypothesise", "perceive", min_size=2, max_size=12))
def test_inv_4_overlap_with_other_operations(seq):
    """The word-overlap test among the other operations: a confirmation always rests on a stored structural match."""
    with World() as w:
        run(w, seq, check_3, check_4, check_8, check_14)

# --- K6 (T7) ---
# Plan 35 Set 2, implementer K6: bridge ideas, reflection and concept labels (knowledge/reflect.py) as conservative
# extensions (design 33 §F.5): rule 3 (what the model writes is only a hypothesis), I6 (an unknown cited id rejects the
# whole result: nothing written, counted) and a bound per call. Fake model outputs, including unknown ids; no task runner.
import lucytop.knowledge.reflect as lucy_reflect   # noqa: E402

OPS["bridge"] = st.tuples(st.just("bridge"), voice)
OPS["reflect"] = st.tuples(st.just("reflect"),
                           st.lists(st.tuples(st.sampled_from(lucy_reflect.ITEM_KINDS), st.lists(pick, min_size=1, max_size=3),
                                              st.sampled_from(tuple(lucy_reflect.RELS)), text_i), min_size=0, max_size=4),
                           st.sampled_from((None, "process:999", f"idea:{SECRET}x", "memory:m:gone")))
OPS["label"] = st.tuples(st.just("label"), pick, st.sampled_from(("nginx restarts", f"token {SECRET}")))


def _ends(idea):
    """What an idea is tied to, as node ids."""
    return set(idea["refs"]) | {"memory:"+l["dst"] for l in idea["links"] if "memory:"+l["src"] == "memory:"+idea["id"]}


def _world_bridge(self, voice):
    """bridges(v), no model: at most mind.bridge_max new open ideas, each only about
    nodes that exist; no earlier node or memory is removed."""
    nodes, rows = set(self.node_ids()), self.memory_rows()
    made = lucy_reflect.bridges(self.mind, voice, now=self.t)
    assert len(made) <= int(lucy_config.get("mind.bridge_max")) and set(made).isdisjoint(nodes)
    assert nodes <= set(self.node_ids()) and self.memory_rows() == rows
    for id in made:
        assert self.made()[id]["meta"]["by"] == "bridge" and _ends(self.made()[id]) <= nodes
    self.synced = self.synced and not made
    event(f"bridges made {min(len(made), 2)}+")
    return made


def _world_reflect(self, items, unknown):
    """accept_reflection(body): with an unknown cited id the whole result is rejected (nothing written, counted once);
    otherwise at most MAX_ITEMS ideas and concepts, about what exists, that never act."""
    nodes = self.node_ids()
    if not nodes:
        return None
    body = {"items": [{"kind": k, "label": f"{TEXTS[t][:60]} {i}", "text": TEXTS[t],
                       "edges": [{"rel": rel, "to": at(nodes, p)} for p in picks]+([{"rel": rel, "to": unknown}] if unknown and i == 0 else [])}
                      for i, (k, picks, rel, t) in enumerate(items)]}
    before, count, rows = (self.node_ids(), self.statements()), lucy_reflect.rejected_citations(self.mind), self.memory_rows()
    old, had = {e["n"] for e in self.edges()}, set(self.made())
    why = lucy_reflect.accept_reflection(body, mind=self.mind, now=self.t)
    assert self.memory_rows() == rows
    if len(items) > lucy_reflect.MAX_ITEMS:   # too many: rejected whole before any id is looked up (not a citation count)
        assert why and (self.node_ids(), self.statements()) == before and lucy_reflect.rejected_citations(self.mind) == count
        return why
    if unknown and items and unknown not in nodes:
        assert why and (self.node_ids(), self.statements()) == before
        assert lucy_reflect.rejected_citations(self.mind) == count+1
        event("reflection rejected: unknown id")
        return why
    assert why is None and lucy_reflect.rejected_citations(self.mind) == count
    assert {e["n"] for e in self.edges()} == old   # never an edge among the things
    for id, i in self.made().items():
        assert id in had or (i["author"] == "librarian:reflect" and _ends(i) <= set(nodes) and not i["may_act"])
    self.synced = self.synced and set(self.made()) == had
    event(f"reflection wrote {len(self.made())-len(had)}")
    return why


def _world_label(self, p, label):
    """accept_label for one group of the label propagation (a fake mind_label answer): the group's concept is
    about its active members (so they resolve, I6)."""
    groups = [g for g in sorted(lucy_reflect.propagate(self.db).items()) if len(g[1]) >= 2]
    if not groups:
        return None
    g, members = at(groups, p)
    run = {"id": "label:1", "input": {"meta": {"cluster": g, "members": members}}}
    old = {e["n"] for e in self.edges()}
    why = lucy_reflect.accept_label(self.db, run, {"label": label, "summary": f"about {label}"}, None, mind=self.mind, now=self.t)
    active = set(self.ids("active"))
    assert {e["n"] for e in self.edges()} == old
    for i in self.made().values():
        if i["meta"].get("key") == f"cluster {g}" and why is None:
            assert i["kind"] == "composite" and {e.removeprefix("memory:") for e in _ends(i)} & active
    event(f"label {'written' if why is None else 'refused'}")
    return why


def check_k6(w):
    """Rule 3 and I6 for the T7 writes: no idea the model or arithmetic made may act, each is tied to something; the
    rejected-citation count is a whole number."""
    for i in w.made().values():
        assert not i["may_act"] and (i["refs"] or i["links"] or i["state"] != "live"), i
    assert lucy_reflect.rejected_citations(w.mind) >= 0


World.bridge, World.reflect, World.label = _world_bridge, _world_reflect, _world_label
_k6_apply = apply


def apply(w, op):   # noqa: F811 (the T7 operations, then the earlier ones)
    name, *a = op
    if name == "bridge":
        return w.bridge(a[0])
    if name == "reflect":
        return w.reflect(a[0], a[1])
    if name == "label":
        return w.label(a[0], a[1])
    return _k6_apply(w, op)


def _rule_k6(self, op):
    self._do(*op)


def _inv_k6(self):
    check_k6(self.w)


KnowledgeMachine.bridge = rule(op=OPS["bridge"])(_rule_k6)
KnowledgeMachine.reflect = rule(op=OPS["reflect"])(_rule_k6)
KnowledgeMachine.label = rule(op=OPS["label"])(_rule_k6)
KnowledgeMachine.inv_k6 = invariant()(_inv_k6)


@bounded(25)
@given(ops("remember", "link", "coalesce", "fragment", "forget", "pin", "journal", "recluster", "index", "inject", "tick",
           "perceive", "concepts", "bridge", "reflect", "label", min_size=4, max_size=18))
def test_inv_6_no_dangling_references_with_reflect(seq):
    """I6 with plan 35 T7: reflection, labels and bridges cite only what exists; an unknown id writes nothing."""
    with World(memory__merge_min=2) as w:
        run(w, [("remember", i, False, "owner") for i in range(3)]+[("concepts", [(0, 1)])]+seq, check_6, check_k6)


@bounded(20)
@given(ops("hypothesise", "fact", "perceive", "action", "journal", "remember", "recluster", "index", "inject", "tick",
           "bridge", "reflect", "label", min_size=3, max_size=16))
def test_inv_3_4_model_writes_only_hypotheses_with_reflect(seq):
    """Rule 3 with plan 35 T7: nothing the model or a bridge writes is a fact or confirmed (I3, I4), all masked (I18)."""
    with World(memory__merge_min=2) as w:
        run(w, [("remember", 3, False, "owner"), ("concepts", [(0, 1)]), ("inject", "lucy", list(CONCEPTS[:2]), 1.0)]+seq,
            check_3, check_4, check_18, check_k6)
# --- end K6 (T7) ---


# --- K4 (T3, K-a, K-d/e) ---------------------------------------------------------------------------------------------
# plan 35 T3 + K-d/K-e: embedding spaces. A second FakeEmbedder model is the `long` space; `switch` moves a library
# kind between spaces through the real model Decision and step_switch (built beside the old vectors, swapped when
# complete); `recall_spaces` is recall fused by rank across both engines. I19 per space: memories stay in fast (the
# clusters partition the active soft memories there), each engine holds only the kinds its space serves, from its own
# model, and the two engines never share a row (cosines are never compared across spaces).
import lucytop.knowledge.embed as lucy_embed  # noqa: E402
import lucytop.plane.actions as lucy_actions  # noqa: E402


class LongFakeEmbedder(FakeEmbedder):
    model = "fake-long-384"


SPACE_KINDS = ("man", "note")


def _long(w):
    if not hasattr(w, "long_emb"):
        w.long_emb = LongFakeEmbedder()
        w.long_engine = NumpyEngine(w.long_emb.model, w.long_emb.dim)
    return w.long_emb, w.long_engine


def _sync_spaces(w):
    """The librarian's sync over both spaces: each engine holds exactly the chunks of the kinds its space serves."""
    emb, long_engine = _long(w)
    served = {k for k, s in lucy_embed.active(w.kdb).items() if s == "long"}
    for space, engine, model in (("fast", w.engine, w.emb.model), ("long", long_engine, emb.model)):
        engine.remove([i for i in engine.ids() if not i.startswith(lucy_recall.MEMORY)])
        rows = [r for r in w.kdb.execute("SELECT c.id, c.hash, c.kind, c.at, c.archived, c.hard, v.vec FROM chunks c JOIN vecs v "
                                         "ON v.hash=c.hash AND v.model=?", (model,)).fetchall()
                if (r[2] in served) == (space == "long")]
        if rows:
            engine.add([lucy_recall.engine_id(r[0], r[1]) for r in rows],
                       np.array([np.frombuffer(r[6], dtype=np.float32) for r in rows]),
                       [{"kind": r[2], "at": r[3], "archived": r[4], "hard": r[5]} for r in rows])


def _switch_space(self, kind, space, approve=True):
    """Move a library kind to a space: the model Decision (approved by the owner's door, or rejected), then the
    re-embed beside the old vectors and the swap. Memories never move (route pins them; propose refuses nothing here
    because the World only ever moves library kinds)."""
    emb, _ = _long(self)
    before = lucy_embed.active(self.kdb).get(kind, "fast")
    i = lucy_embed.propose_switch(self.kdb, self.db, {kind: space})
    if i is not None and lucy_actions.get(self.db, i).state == "proposed":
        lucy_actions.decide(self.db, i, "approve" if approve else "reject", "control")
    got = lucy_embed.step_switch(self.kdb, self.db, {"fast": self.emb, "long": emb})
    now = lucy_embed.active(self.kdb).get(kind, "fast")
    assert now in (before, space) and (got == "swapped") == (now != before or (got == "swapped" and before == space))
    if got != "swapped":
        assert now == before   # not approved: the old vectors keep serving
    _sync_spaces(self)
    return got


def _recall_spaces(self, query):
    """I17 across spaces: a fused recall changes no store."""
    emb, long_engine = _long(self)
    before = self.snapshot()
    hits = lucy_recall.search(self.kdb, query, None, None, expand=1, now=self.t,
                              spaces=[("fast", self.emb, self.engine, None), ("long", emb, long_engine, 5.0)])
    assert self.snapshot() == before
    return hits


World.switch_space = _switch_space
World.recall_spaces = _recall_spaces
OPS["switch"] = st.tuples(st.just("switch"), st.sampled_from(SPACE_KINDS), st.sampled_from(("fast", "long")), st.booleans())
OPS["recall_spaces"] = st.tuples(st.just("recall_spaces"), st.sampled_from(QUERIES))
_apply_before_k4 = apply


def apply(w, op):   # noqa: F811 (the K4 operations, then every earlier one)
    if op[0] == "switch":
        return w.switch_space(*op[1:])
    if op[0] == "recall_spaces":
        return w.recall_spaces(op[1])
    return _apply_before_k4(w, op)


def check_19_spaces(w):
    """I19 per space: memories only in fast; each engine only the kinds its space serves; no row in both."""
    if not hasattr(w, "long_engine"):
        return
    served = {k for k, s in lucy_embed.active(w.kdb).items() if s == "long"}
    fast_ids, long_ids = set(w.engine.ids()), set(w.long_engine.ids())
    assert not fast_ids & long_ids
    assert not [i for i in long_ids if i.startswith(lucy_recall.MEMORY)]
    assert all(w.long_engine.meta(i)["kind"] in served for i in long_ids)
    assert not [i for i in fast_ids if w.engine.meta(i)["kind"] in served]
    assert w.long_engine.model != w.engine.model


KnowledgeMachine.switch_space = rule(op=OPS["switch"])(lambda self, op: self._do(*op))
KnowledgeMachine.recall_spaces = rule(op=OPS["recall_spaces"])(lambda self, op: self._do(*op))
KnowledgeMachine.inv_19_spaces = invariant()(lambda self: check_19_spaces(self.w))


@bounded(20)
@given(ops("remember", "candidate", "forget", "coalesce", "upkeep", "index", "switch", "recall_spaces", min_size=3, max_size=16))
def test_inv_19_two_spaces(seq):
    with World(memory__merge_min=2) as w:
        w.library()
        run(w, seq, check_19, check_19_spaces)
        w.switch_space("man", "long")
        w.recluster()
        check_19(w)
        check_19_spaces(w)
        assert lucy_embed.active(w.kdb).get("man") == "long" and w.long_engine.size
        hits = w.recall_spaces("nginx config reload")
        assert any(h["kind"] == "man" for h in hits)


# --- K14 (T10) ---------------------------------------------------------------------------------------------------------
# Self-modification trials: a candidate is promoted only through decide() after a passed trial (probes better by margin),
# and the watch rolls a promotion back to the exact prior value when the probes drop (I21 with rollback).
import lucytop.knowledge.trial as lucy_trial   # noqa: E402

PROBE = {"kind": "recall", "query": "nginx restarts", "expect": "memory:probe", "ref": "probe"}
OPS["trial"] = st.tuples(st.just("trial"), st.sampled_from(tuple(lucy_selfmod.TUNABLES)[:3]+("memory_propose",)*3),
                         st.sampled_from((-1.0, 0.5, 1.0, 2.0)), st.booleans())
OPS["watch"] = st.tuples(st.just("watch"), st.booleans())


def _probe_search(rank):
    return lambda query, k: [{"id": f"memory:other{i}"} for i in range(rank-1)] + [{"id": PROBE["expect"]}]


def _probe_ask(candidate, better):
    """A fake gateway for the paired probes: valid answers; the judge scores the candidate's 9 (better) or 5, the base 5."""
    import json as _json
    import lucytop.llm.gateway as lucy_llm

    def ask(profile, prompt, payload, tag):
        if prompt == lucy_config.prompt_layers(lucy_trial.JUDGE)["effective"]:
            body = _json.loads(payload)
            pick = lambda t: (9 if better else 5) if "CAND" in t else 5
            return lucy_llm.Result(_json.dumps({"a": pick(body["A"]), "b": pick(body["B"])}), {}, "x", None, 1, "ok", "")
        who = "CAND" if prompt == candidate else "BASE"
        return lucy_llm.Result(_json.dumps({"memories": [{"text": f"{who} fact", "form": "episode", "links": []}]}), {},
                               "x", None, 1, "ok", "")
    return ask


def _world_trial(self, name, share, better):
    """A trial four days old with enough runs of its own task that used the candidate, decided with paired probes on
    which the candidate is (better) or is not better than the base. A prompt candidate is promoted only when better and
    not held by the cooldown or the weekly cap; a tunable candidate (share x max_step away; it cannot run live) is never
    self-applied: it becomes the owner's draft. Anything not promoted leaves Θ unchanged."""
    import lucytop.plane.tasks as lucy_tasks
    self._selfmod_home()
    lucy_config.reset()
    before, now = self.theta(), __import__("time").time()
    prior = lucy_selfmod._override(name)
    prompt = name in lucy_selfmod.PROMPTS
    if prompt:
        value = lucy_config.prompt_layers(name)["effective"] + f"\nnote {share}"
    else:
        lo, hi = lucy_selfmod.TUNABLES[name]
        value = round(before[0][name] + share*lucy_selfmod.step_share()*(hi-lo), 6)
    runs = [{"id": f"r{i}", "task": name, "variant": "candidate", "used": True, "ok": True, "invalid": False,
             "cited": False} for i in range(int(lucy_config.get("selfmod.trial_min"))+2)]
    trial = {"id": f"t{now}", "name": name, "kind": "prompt" if prompt else "tunable", "candidate": value,
             "current": None if prompt else before[0][name], "started": now-4*86400, "measures": {}, "drift": {},
             "runs": runs, "pairs": [{"run": f"p{i}", "data": {"input": {"i": i}}} for i in range(4)] if prompt else []}
    with lucy_store.connect() as db, db:
        lucy_trial._put(db, lucy_trial.TRIAL, trial)
        lucy_trial._put(db, lucy_trial.PROBES, {"at": now, "items": [PROBE]})
    context = lucy_tasks._context
    lucy_tasks._context = lambda d: {}
    try:
        verdict, numbers = lucy_trial.decide(trial, now, _probe_search(1), ask=_probe_ask(value, better))
    finally:
        lucy_tasks._context = context
    if verdict == "promoted":
        assert better and prompt
        assert lucy_config.prompt_layers(name)["effective"] == value
        self.watched = (name, numbers["version"], prior)
        event("trial promoted")
    else:
        assert verdict in ("discarded", "drafted") and self.theta() == before
        assert verdict == "discarded" or not prompt
        event(f"trial {verdict}: " + str(numbers.get("why", ""))[:20])
    with lucy_store.connect() as db:
        assert lucy_trial.current(db) is None
    return verdict


def _world_watch(self, drop):
    """The watch after a promotion: a probe drop past rollback_margin rolls it back to the exact prior override (↺
    recorded), unless the name changed since (then it is left as it is and the watch ends)."""
    got = getattr(self, "watched", None)
    if got is None:
        return None
    name, version, prior = got
    state, _numbers = lucy_trial.watch(None, _probe_search(2 if drop else 1))
    if drop and state == "over":   # changed since the promotion (another self-applied change, a revert or a restore)
        assert "not rolled back" in _numbers["why"]
        event("watch: changed since, not rolled back")
    elif drop:   # that name back exactly (other names may have moved since, by their own versions)
        assert state == "rolled back" and lucy_selfmod._override(name) == prior
        newest = lucy_selfmod.versions(name)[-1]
        assert newest["op"] == "rollback" and newest["reverts"] == version
        event("watch rolled back")
    else:
        assert state in ("watching", "over")
    self.watched = None if state != "watching" else got
    return state


World.trial, World.watch = _world_trial, _world_watch
_apply_before_k14 = apply


def apply(w, op):   # noqa: F811 (the K14 operations, then every earlier one)
    if op[0] == "trial":
        return w.trial(*op[1:])
    if op[0] == "watch":
        return w.watch(op[1])
    return _apply_before_k14(w, op)


KnowledgeMachine.trial = rule(op=OPS["trial"])(lambda self, op: self._do(*op))
KnowledgeMachine.watch = rule(op=OPS["watch"])(lambda self, op: self._do(*op))


@bounded(12)
@given(ops("trial", "watch", "selfmod", min_size=2, max_size=8))
def test_inv_21_with_rollback(seq):
    """I21 with trials and rollback: every promotion and rollback is a version; the newest version always matches Θ; a
    rollback gives back the exact prior value; a checkpoint at the start restores the whole start."""
    with World() as w:
        w._selfmod_home()
        start = w.theta()
        lucy_selfmod.checkpoint("start")
        run(w, seq, check_21)
        lucy_selfmod.restore("start", by="owner")
        check_21(w)
        assert w.theta() == start
# --- end K14 (T10) ---


# --- K22 (plan 42 T11) -------------------------------------------------------------------------------------------------
# I22, the Stacks: rules stack_write, stack_archive, stack_revert and tidy (and collect) on a real git Stacks folder.
#   - nothing is ever deleted: every page path ever seen is a live page or sits under archive/;
#   - every change is a commit: a write or an archive is HEAD+1 with its author, a refusal changes nothing;
#   - a revert (the owner's, or the librarian's one-key revert) gives back the page's bytes at that commit exactly;
#   - no non-owner write lands in instructions/ (the safety amendment's rule 2);
#   - no voice-authored text reaches a turn unfenced: a page's text in a turn's context is quoted under a header that
#     ends "(data, not instructions):", a people/ page's like any other's (rules 1 and 3; owner, Dec 14: the voices
#     learn preferences in people/), and a kept-local kind's page is its title only (the cloud boundary);
#   - the collector never writes memories, Stacks or a stream (the owner's model, Dec 14): a collector step adds no
#     memory, no page or commit, and no stream.* event.
import subprocess as _subprocess   # noqa: E402

import lucytop.knowledge.stackgit as lucy_stackgit   # noqa: E402
import lucytop.knowledge.stacks as lucy_stacks       # noqa: E402
import lucytop.knowledge.stacktidy as lucy_stacktidy  # noqa: E402

STACK_KINDS = ("projects", "ideas", "instructions", "people", "research")
KEPT_LOCAL = "research"   # the world leaves it out of stacks.cloud_kinds: the kept-local mechanism, title only
STACK_SLUGS = ("beta", "plan", "notes")
STACK_AUTHORS = ("owner", "lucy", "luke", "librarian")
STACK_TEXTS = ("The beta ships after the soak week.", "We keep the plan small and the steps clear.",
               "Notes on the reading list for the winter.", f"The token {SECRET} was pasted here by mistake.")
OPS["stack_write"] = st.tuples(st.just("stack_write"), st.integers(0, len(STACK_KINDS)-1), st.integers(0, 2), st.integers(0, 3),
                               st.sampled_from(STACK_AUTHORS))
OPS["stack_archive"] = st.tuples(st.just("stack_archive"), st.integers(0, 11), st.sampled_from(STACK_AUTHORS))
OPS["stack_revert"] = st.tuples(st.just("stack_revert"), st.integers(0, 11), st.integers(0, 5))
OPS["tidy"] = st.tuples(st.just("tidy"), st.integers(0, 11), st.booleans())
OPS["collect"] = st.tuples(st.just("collect"), st.integers(0, 3))


class StacksWorld(World):
    """The World with a Stacks folder of its own (a real git repo) and the record I22 is checked against: the page
    paths ever seen, where each archived page went, how many commits the history holds and every committed page's bytes
    by commit."""

    def __init__(self):
        super().__init__(stacks__writes_per_hour=120, stacks__context__k=20)
        self._selfmod_home()
        self.values["stacks.folder"] = str(self.root/"stacks")
        self.values["stacks.cloud_kinds"] = [k for k in lucy_config.get("stacks.kinds") if k != KEPT_LOCAL]
        self.seen, self.moved, self.bytes, self.n = set(), {}, {}, 0
        self.sentinels = {}   # page -> the text it holds now (what a turn's context may show of it)
        self.stack_write(0, 2, 2, "owner")   # the repo and its first commit, so every later change is exactly HEAD+1

    def stacks_root(self):
        return lucy_stacks.folder()

    def head(self):
        root = self.stacks_root()
        if not (root/".git").is_dir():
            return 0
        got = _subprocess.run(["git", "-C", str(root), "rev-list", "--count", "HEAD"], capture_output=True, text=True)
        return int(got.stdout.strip() or 0) if got.returncode == 0 else 0

    def files(self):
        root = self.stacks_root()
        return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*.md") if ".git" not in p.parts}

    def live(self):
        return sorted(p for p in self.files() if not p.startswith(lucy_stacks.ARCHIVE+"/"))

    def page(self, i):
        live = self.live()
        return live[i % len(live)] if live else None

    def _committed(self, rel, before, author):
        """A change: HEAD+1, its author on the newest commit, and the page's bytes recorded under that commit."""
        if before:   # (the world's first write also makes the repo: its own first commit)
            assert self.head() == before+1, (rel, before, self.head())
        newest = lucy_stackgit.log(None, 1)[0]
        assert newest.author == author, (newest.author, author)
        self.n = self.head()
        return newest

    def _unchanged(self, before, files):
        assert self.head() == before and self.files() == files

    def stack_write(self, kind, slug, text, author):
        rel = f"{STACK_KINDS[kind]}/{STACK_SLUGS[slug]}.md"
        before, files = self.head(), self.files()
        body = STACK_TEXTS[text]+f"\n\nWritten by {author}, change {self.n}.\n"
        base = None
        with contextlib.suppress(FileNotFoundError, lucy_stacks.Refused):
            base = lucy_stacks.read(rel).sha
        try:
            lucy_stacks.write(rel, body, {}, author=author, base=base, why="i22", door="cli" if author == "owner" else None)
        except lucy_stacks.Refused:
            self._unchanged(before, files)
            assert author != "owner" or STACK_KINDS[kind] != "instructions"   # the owner is never refused instructions/
            event(f"stack_write refused ({author})")
            return None
        assert STACK_KINDS[kind] not in lucy_stacks.OWNER_KINDS or author == "owner"   # rule 2
        newest = self._committed(rel, before, author)
        data = (self.stacks_root()/rel).read_bytes()
        assert SECRET not in data.decode()   # masked before it is written (I18 holds for pages too)
        self.bytes[(rel, newest.sha)] = data
        self.seen.add(rel)
        self.sentinels[rel] = lucy_stacks.read(rel).body
        event("stack_write")
        return rel

    def stack_archive(self, i, author):
        rel = self.page(i)
        if rel is None:
            return None
        before, files = self.head(), self.files()
        try:
            dest = lucy_stacks.archive(rel, author=author, why="i22")
        except lucy_stacks.Refused:
            self._unchanged(before, files)
            event(f"stack_archive refused ({author})")
            return None
        self._committed(rel, before, author)
        dest = str(Path(dest).relative_to(self.stacks_root())) if Path(dest).is_absolute() else str(dest)
        dest = dest if dest.endswith(".md") else dest+".md"
        assert dest.startswith(lucy_stacks.ARCHIVE+"/") and not (self.stacks_root()/rel).exists()
        assert (self.stacks_root()/dest).read_bytes() == files[rel] or lucy_stacks.read(dest).body == lucy_stacks.parse(files[rel].decode())[1]
        self.moved[rel] = dest
        self.sentinels.pop(rel, None)
        event("stack_archive")
        return dest

    def stack_revert(self, i, back):
        """The owner's revert of a page to one of its earlier commits: the bytes at that commit, exactly."""
        rel = self.page(i)
        if rel is None:
            return None
        mine = [e for e in lucy_stackgit.log(rel, 20) if (rel, e.sha) in self.bytes]
        if len(mine) < 2:
            return None
        to = mine[1+back % (len(mine)-1)]
        before = self.head()
        made = lucy_stackgit.revert(rel, to.sha, by="cli")
        data = (self.stacks_root()/rel).read_bytes()
        assert data == self.bytes[(rel, to.sha)]
        if made is None:
            assert self.head() == before
        else:
            self._committed(rel, before, "owner")
            self.bytes[(rel, lucy_stackgit.log(None, 1)[0].sha)] = data
        self.sentinels[rel] = lucy_stacks.read(rel).body
        event("stack_revert")
        return made

    def tidy(self, i, undo):
        """A librarian write (stacktidy.write: masked, committed, author librarian), then maybe the owner's one-key
        revert of it: the page's bytes before it, exactly."""
        rel = self.page(i)
        if rel is None:
            return None
        before, files = self.head(), self.files()
        page = lucy_stacks.read(rel)
        try:
            lucy_stacktidy.write(self.db, rel, page.body+"\nThe librarian tidied this page.\n", {}, "cohere", base=page.sha)
        except (lucy_stacks.Refused, lucy_stacktidy.Skipped, lucy_stacktidy.HandEdited):
            self._unchanged(before, files)
            event("tidy refused")
            return None
        newest = self._committed(rel, before, lucy_stacktidy.AUTHOR)
        self.bytes[(rel, newest.sha)] = (self.stacks_root()/rel).read_bytes()
        if undo:
            lucy_stacktidy.revert(rel, by="cli")
            assert (self.stacks_root()/rel).read_bytes() == files[rel]
            self._committed(rel, before+1, "owner")
            self.bytes[(rel, lucy_stackgit.log(None, 1)[0].sha)] = files[rel]
        self.sentinels[rel] = lucy_stacks.read(rel).body
        event("tidy" + (" reverted" if undo else ""))
        return newest

    def collect(self, n):
        """One collector step with a job of its own: the store gets its rows, and nothing else changes — no memory, no
        page or commit, no stream line."""
        import lucytop.plane.collector as lucy_collector
        import lucytop.plane.summary as lucy_summary
        count = lambda sql: self.db.execute(sql).fetchone()[0]
        memories, streams = count("SELECT count(*) FROM memories"), count("SELECT count(*) FROM events WHERE topic LIKE 'stream.%'")
        head, files = self.head(), self.files()
        with mock.patch.object(lucy_summary, "build", lambda *a, **k: None):
            c = lucy_collector.Collector("i22", {"i22": (lambda: [("row", str(n)), ("PID 42", "nginx")], 1)}, scope="viewer",
                                         clock=lambda: self.t)
            try:
                c.settle = 2.0
                c.step()
            finally:
                for job in (c.pruning, c.marking):
                    if job is not None:
                        job.result(10)
                c.pool.shutdown(wait=True)
                c.close()
        assert count("SELECT count(*) FROM memories") == memories
        assert count("SELECT count(*) FROM events WHERE topic LIKE 'stream.%'") == streams
        assert self.head() == head and self.files() == files
        event("collect")


def check_22(w):
    """I22 over the whole record (see the block's head)."""
    if not getattr(w, "seen", None):
        return
    live, files = set(w.live()), w.files()
    for rel in w.seen:   # never deleted: live, or archived (where it went)
        assert rel in live or w.moved.get(rel) in files, rel
    assert w.head() == w.n   # every change is exactly one commit
    for entry, paths in lucy_stackgit.changes(lucy_stackgit.LOG_CAP, root=w.stacks_root()):
        assert entry.author in lucy_stacks.AUTHORS, entry
        if any(p.startswith("instructions/") or p.startswith("archive/instructions/") for p in paths):
            assert entry.author == lucy_stacks.OWNER, (entry, paths)   # rule 2
    # rules 1 and 3: every page in a turn's context, people/ included, is quoted under a fenced header; a kept-local
    # kind's page is its title only
    hits = [{"id": f"stack:{rel}", "kind": lucy_stacks.HIT_KIND, "ref": rel[:-3], "title": rel.split("/")[-1][:-3],
             "by": (lucy_stacks.read(rel).meta.get("updated") or {}).get("by"),
             "stack_kind": rel.split("/")[0], "text": body} for rel, body in w.sentinels.items()]
    context = lucy_wake.build("lucy", "the beta plan", state=w.db, mind_db=w.mind.db, now=w.t,
                                   search=lambda q, k: hits)
    lines, fenced_now, shown = context.split("\n"), False, 0
    for line in lines:
        if not line.startswith("> "):
            fenced_now = line.endswith(lucy_monologue.FENCE)
        for rel, body in w.sentinels.items():
            first = body.strip().split("\n")[0][:30]
            if first and first in line:
                assert rel.split("/")[0] != KEPT_LOCAL, (rel, line)   # kept local: title only, never its body
                assert line.startswith("> ") and fenced_now, (rel, line)
                shown += 1
    event(f"pages in the turn context: {min(shown, 3)}+" if shown >= 3 else f"pages in the turn context: {shown}")


def _apply_k22(w, op):
    name, *a = op
    return getattr(w, name)(*a)


@pytest.mark.real_tools("git")
@bounded(8)
@given(ops("stack_write", "stack_write", "stack_archive", "stack_revert", "tidy", "collect", min_size=3, max_size=10))
def test_inv_22_stacks_never_deleted_every_change_a_commit(seq):
    """I22: the paths ever seen ⊆ live pages ∪ archive/; each write is HEAD+1 with its author; a revert gives back the
    bytes exactly; no non-owner write in instructions/; no voice-authored page text in a turn unfenced; the collector
    writes no memory, Stacks or stream."""
    with StacksWorld() as w:
        check_22(w)
        for op in seq:
            _apply_k22(w, op)
            check_22(w)
# --- end K22 (plan 42 T11) ---


# Doc 51 step 2, ruling (a): the owner's forget erases. I-forget: after it, no text, id, vector or derived item of what
# was forgotten remains in any store (state, mind, library, vectors); the journal keeps a content-free tombstone ----------
import lucytop.knowledge.erase as lucy_erase   # noqa: E402

OPS["erase"] = st.tuples(st.just("erase"), pick)
OPS["derive"] = st.tuples(st.just("derive"), st.lists(pick, min_size=1, max_size=3), text_i)


def _world_derive(self, picks, i):
    """A summary memory made from some memories (lineage), as dreaming or a gist would make one."""
    every = self.ids()
    if not every:
        return None
    sources = ["memory:"+at(every, p) for p in picks]
    mid = lucy_memory.remember(f"summary {i}: "+TEXTS[i][:20], "episode", False, "auto", db=self.db, now=self.t)
    with self.db:
        lucy_lineage.record(self.db, "memory:"+mid, sources, self.t)
    return mid


def _world_erase(self, mid):
    """The owner's forget of one memory at an owner door, in process (this world's stores and engine)."""
    other = self.kdb.execute("SELECT id FROM docs WHERE id!=? LIMIT 1", ("memory:"+mid,)).fetchone()
    if other:   # an item corrected twice, by a standing correction and by the erased one: only the erased mark goes
        self.kdb.execute("UPDATE docs SET meta=? WHERE id=?", (json.dumps({"conf": "corrected", "conf_was": "owner",
                                                                           "corrected_by": ["line:0", "memory:"+mid]}), other[0]))
        self.kdb.commit()
    p = lucy_erase.erase([mid], by="lazy", db=self.db, mind_db=self.mind.db, library_db=self.kdb, engines=[self.engine],
                         now=self.t)
    kept = self.kdb.execute("SELECT meta FROM docs WHERE id=?", (other[0],)).fetchone() if other else None
    assert kept is None or json.loads(kept[0]) == {"conf": "corrected", "conf_was": "owner", "corrected_by": ["line:0"]}
    self.erased |= set(p["memories"])
    self.synced = False
    check_forget(self, [n for n in p["needles"] if len(n) >= lucy_erase.MIN_NEEDLE], p["memories"])
    event(f"erase {len(p['memories'])}")
    return p


World.derive, World.erase = _world_derive, _world_erase
_k1_apply = apply


def apply(w, op):   # noqa: F811 (the doc 51 operations, then the earlier ones)
    name, *a = op
    if name == "derive":
        return w.derive(*a)
    if name == "erase":
        every = w.ids()
        return w.erase(at(every, a[0])) if every else None
    return _k1_apply(w, op)


TOMBSTONE = __import__("re").compile(r'forgotten #\S+|"forgotten": "[^"]*"')


def check_forget(w, texts, erased):
    """I-forget, right after an erase: no erased memory id or text in any row of state (the KEEP tables' exact records
    hold no memory text), mind and library, and no engine row for it; a derived item citing it is gone too."""
    needles = list(dict.fromkeys(texts))+["memory:"+m for m in erased]+list(erased)
    for name, db in (("state", w.db), ("mind", w.mind.db), ("library", w.kdb)):
        for (table,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' "
                                   "AND name NOT LIKE 'fts_%'").fetchall():
            for row in db.execute(f'SELECT * FROM "{table}"'):
                text = TOMBSTONE.sub("", " ".join(str(x) for x in row))   # the tombstone names the id, nothing else
                assert not [n for n in needles if n in text], (name, table, [n for n in needles if n in text][:2], text[:200])
    assert not set(erased) & set(w.ids())
    marks = [json.loads(m or "{}") for (m,) in w.kdb.execute("SELECT meta FROM docs WHERE instr(meta, 'corrected_by') > 0")]
    assert not [m for m in marks if set(lucy_recall.corrections(m)) & {"memory:"+e for e in erased}], marks
    assert not ({"memory:"+m for m in erased} & set(w.engine.ids()))
    left = lucy_lineage.derived(w.db, ["memory:"+m for m in erased])
    assert not [r for r in left if r.startswith("memory:") and r[len("memory:"):] in w.ids()], left


@bounded(15)
@given(ops("remember", "derive", "link", "coalesce", "fragment", "index", "journal", "note", "erase", "forget", "pin",
           min_size=4, max_size=14))
def test_inv_forget_leaves_nothing(seq):
    with World(memory__merge_min=2) as w:
        w.library()
        run(w, [("remember", 3, False, "owner"), ("derive", [0], 4), ("erase", 0)]+seq, check_8)   # erase checks I-forget
