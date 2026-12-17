"""Opt-in real comparison. Run python3 -m tests.knowledge.compare_models with both models installed."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

import numpy as np

from lucytop.core import config
from lucytop.knowledge import embed, evals, librarian, library, recall, spaces
from lucytop.knowledge.indexers.base import chunk_markdown
from lucytop.plane import actions
from lucytop.ui import sources

TAG = "qwen3-embedding:0.6b"
DIGEST = "ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d"
KIND = "lucytop"


def corpus(db):
    spec = json.loads(Path(__file__).with_name("ollama-docs-corpus.json").read_text())
    rev = spec["revision"]

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=config.ROOT, text=True)

    files = git("ls-tree", "-r", "--name-only", rev, "--", "docs").splitlines()
    for ref in sorted(f for f in files if f.endswith(".md")):
        chunks = chunk_markdown(git("show", rev+":"+ref))
        library.upsert_doc(db, {"id": ref, "ref": ref, "kind": KIND, "hard": True, "title": Path(ref).stem}, chunks)
    docs, chunks = db.execute("SELECT count(DISTINCT doc),count(*) FROM chunks").fetchone()
    print(rev, docs, "docs", chunks, "chunks")
    assert (docs, chunks) == (84, 3783) and spec["limit"] == evals.AT
    questions = [dict(id=str(i), question=q, type="single", expect=[{"ref": ref}])
                 for i, (ref, q) in enumerate(spec["questions"].items(), 1)]
    (evals.folder()/"questions.yaml").write_text(json.dumps({"questions": questions}))
    return questions


def measure(label, questions, ask, worker=None):
    answers, elapsed, skips = [], [], 0
    warmed = []
    for q in questions:
        cold = worker is not None and not getattr(worker, "ready", False)
        start = time.perf_counter()
        hits = ask(q["question"])
        ms = 1000*(time.perf_counter()-start)
        assert hits and all(np.isfinite(h["score"]) for h in hits)
        elapsed.append(ms)
        if not cold:
            warmed.append(ms)
        skipped = any("+long skipped" in h["why"] for h in hits)
        skips += skipped
        answers.append((q, hits))
        refs = [h["ref"] for h in hits]
        expected = q["expect"][0]["ref"]
        rank = refs.index(expected)+1 if expected in refs else None
        print(json.dumps(dict(run=label, question=q["id"], rank=rank, ms=round(ms, 2), skipped=skipped, cold=cold, refs=refs)))
    if worker:
        print(label, "first ms", round(elapsed[0], 2), "warm p50/p95", np.round(np.percentile(warmed, [50,95]), 2) if warmed else None,
              "over deadline", sum(ms > 1000*config.get("knowledge.recall_deadline") for ms in elapsed))
    scores = evals.score(answers)
    print(label, "first", sum(r["rr"] == 1 for r in scores["rows"]), "hit@5", scores["hit_at_5"], "MRR", scores["mrr"],
          "p50/p95 ms", np.round(np.percentile(elapsed, [50, 95]), 2), "skips", skips)


def paired(db, name, emb, questions):
    start = time.perf_counter()
    while todo := embed._missing(db, KIND, emb.model, int(config.get("knowledge.embed_batch"))):
        texts = library.texts(db, todo)
        vectors = embed.embed_texts(emb, [texts[h] for h in todo], [KIND]*len(todo))
        if library.put_vecs(db, emb.model, todo, vectors):
            raise ValueError("invalid embedding")
    index = spaces.comparison_index(db, emb, [KIND])
    assert index.size == 3783 and index.model == emb.model and index.dim == emb.dim
    print(name, emb.model, emb.dim, "prefix", repr(spaces.cfg(name)["query_prefix"]), "index seconds", round(time.perf_counter()-start, 2))
    measure(name+" offline", questions, lambda q: recall.search(
        db, q, None, None, kinds=[KIND], k=evals.AT, spaces=[(name, emb, index, None)]))
    measure(name+" demand", questions, lambda q: recall.answer(
        {"query": q, "kinds": [KIND], "k": evals.AT}, library.path(), None, None, None,
        spaces=[(name, emb, index, spaces.query_wait(name))])["hits"])


def main(home, model):
    os.environ.update(HOME=home, XDG_DATA_HOME=home, PATH="/usr/bin:/bin", LUCYTOP_SOCKET="m4-comparison",
                      LUCYTOP_COLLECTOR_LABEL="io.lucytop.collector.test")
    config.reset()
    if not config.data_dir().is_relative_to(Path(home)):
        raise SystemExit("requires scratch data directory")
    # Pinned config only for this process. The owner's route still goes through Settings and Decisions.
    real = config.get
    from lucytop.lucy import settings
    settings.set_value("lucytop.yaml:knowledge.ollama_model", TAG)
    config.reset()
    assert config.get("knowledge.ollama_model") == TAG
    pins = {"knowledge.qwen.digest": DIGEST}
    config.get = lambda key, *a: pins[key] if key in pins else real(key, *a)
    fast, long = embed.load("minilm", folder=model), embed.load("ollama")
    if not fast or not long or not long.adapter.pinned(TAG, DIGEST):
        raise SystemExit(embed.reason() or "missing pinned Qwen model")
    long.timeout = 120
    db = library.connect()
    questions = corpus(db)
    for name, emb in (("fast", fast), ("long", long)):
        paired(db, name, emb, questions)
    lib = librarian.Librarian("comparison", registry={}, embedder=fast)
    lib._load_engine(db)
    lib.long = long
    lib.idle = lambda: True
    for target in ("long", "fast"):
        current = spaces.serving(db, KIND)
        worker = lib.engines[current].worker
        def ask(q):
            return lib.answer({"query": q, "k": evals.AT})["hits"]

        measure(current+" cold app", questions, ask, worker)
        if worker:
            # The 12 questions can finish before a child imports SQLite. Wait outside the timed sample.
            until = time.monotonic()+10
            while not getattr(worker, "ready", False) and time.monotonic() < until:
                time.sleep(.05)
                ask(questions[0]["question"])
            assert worker.ready
        measure(current+" warm app", questions, ask, worker)
        measure(current+" packet", questions, lambda q: lib.packet_search(q, evals.AT)["hits"], worker)
        sources.set_route(KIND, target)
        config.reset()
        lib.spaces_step(db, lambda: False)
        switch = embed.switching(db)["switch"]
        assert switch["moves"] == {KIND: target} and spaces.serving(db, KIND) == current
        actions.decide(lib._state(), switch["action"], "approve", "control")
        result = lib.spaces_step(db, lambda: False)
        print("Decision", target, result, "serving", spaces.serving(db, KIND))
        if result == "declined":
            assert target == "long" and spaces.serving(db, KIND) == "fast"
            break
        assert result == "swapped" and spaces.serving(db, KIND) == target
    assert spaces.serving(db, KIND) == "fast"
    measure("final fast app", questions, lambda q: lib.answer({"query": q, "k": evals.AT})["hits"])
    measure("final fast packet", questions, lambda q: lib.packet_search(q, evals.AT)["hits"])
    for engine in lib.engines.values():
        if engine.worker:
            engine.worker.close()
    lib._state().close()
    db.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="lucytop-paired-") as scratch:
        main(scratch, evals._model())
