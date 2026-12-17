"""Embedding spaces (design 38 §3, plan 35 K-d/K-e): each kind of content lives in ONE space, one index whose model is
fixed, and recall fuses the spaces' result lists by rank (knowledge/recall.py), so cosines are never compared across
spaces (I11 and I19 hold per space).

In code, never in config (a security boundary: models and providers stay outside selfmod.SCOPE):
- SPACES, the set of spaces and each one's runtime: `fast` is MiniLM over ONNX on the CPU (today's engine, always on);
  `long` is the ollama embedding model (`knowledge.ollama_model`, nomic-embed-text) over loopback, on the GPU.
- PINNED: memories stay in `fast` for good (clustering, novelty, merging and fragmenting compare memories with each
  other, so they need one model); route() never moves them, whatever the config says.
- The never-mix rule: a kind's vectors come from the space that serves it (knowledge/embed.py active()), and moving a
  kind is a re-embed of that kind only, opened as a `model` Decision (embed.propose_switch) and swapped when complete.

In config: `knowledge.route` (kind -> space; a value naming no space means fast), `knowledge.spaces.<space>.*`. The
`long` space is off by default; `knowledge.spaces.long.enabled` is repo-only (lucy_config.DENIED), and the switch that
first moves a kind to it carries the enabling (library meta space.long.enabled), so only an approved `model` Decision
turns it on. It builds only while idle (the dreaming gate) and only when the GPU is free: no LLM loaded, or free memory
at least models.free_mb_min (plan 34)."""
import json

import lucytop.core.config as lucy_config

SPACES = {"fast": "minilm", "long": "ollama"}   # space -> runtime (fixed here: config can only pick among them)
PINNED = {"memory": "fast"}                     # memories stay in fast for good (design 38 §3.1)
DEFAULT = "fast"
SNAPSHOTS = {"fast": "knowledge-vectors.npz"}   # the fast space keeps plan 29's snapshot name


def names():
    return tuple(SPACES)


def cfg(space):
    """knowledge.spaces.<space> as a dict ({} when not configured)."""
    got = lucy_config.get("knowledge.spaces."+space) if space in SPACES else None
    return dict(got) if isinstance(got, dict) else {}


def route(kind) -> str:
    """The space a kind should live in: PINNED first, then knowledge.embedder ollama (T3's switch: every other kind to
    long), then knowledge.route; anything naming no space means fast."""
    kind = str(kind or "")
    if kind in PINNED:
        return PINNED[kind]
    if str(lucy_config.get("knowledge.embedder") or "") == "ollama":
        return "long"
    got = (lucy_config.get("knowledge.route") or {}).get(kind, DEFAULT)
    return got if got in SPACES else DEFAULT


def serving(kdb, kind) -> str:
    """The space that serves a kind now (its swap done): PINNED, else the library's active map, else fast."""
    import lucytop.knowledge.embed as lucy_embed
    kind = str(kind or "")
    if kind in PINNED:
        return PINNED[kind]
    got = lucy_embed.active(kdb).get(kind, DEFAULT)
    return got if got in SPACES else DEFAULT


def served(kdb, space) -> set:
    """The kinds a space other than fast serves now (fast serves every kind not served elsewhere)."""
    import lucytop.knowledge.embed as lucy_embed
    return {k for k, s in lucy_embed.active(kdb).items() if s == space and k not in PINNED}


def moves(kdb, kinds) -> dict:
    """{kind: space} for the kinds whose wished space (route) differs from the serving one."""
    import lucytop.knowledge.embed as lucy_embed
    out = {}
    for kind in sorted(set(kinds) | set(lucy_embed.active(kdb)) | set(lucy_config.get("knowledge.route") or {})):
        want = route(kind)
        if kind not in PINNED and want != serving(kdb, kind):
            out[kind] = want
    return out


def enabled(kdb, space) -> bool:
    """fast always; another space once an approved Decision turned it on (library meta space.<s>.enabled), or the
    repo's own knowledge.spaces.<s>.enabled."""
    if space == DEFAULT:
        return True
    if space not in SPACES:
        return False
    import lucytop.knowledge.library as lucy_library
    return bool(cfg(space).get("enabled")) or lucy_library.meta(kdb, f"space.{space}.enabled") == "1"


def enable(kdb, space):
    """Carried out only by an approved switch (embed.step_switch on_enable)."""
    import lucytop.knowledge.library as lucy_library
    if space in SPACES and space != DEFAULT:
        with lucy_library.write(kdb):
            lucy_library.set_meta(kdb, f"space.{space}.enabled", "1")


def snapshot(space):
    return lucy_config.data_dir()/SNAPSHOTS.get(space, f"knowledge-vectors-{space}.npz")


def query_wait(space):
    """Seconds recall waits for this space's query embedding (None: the in-process CPU space, never skipped)."""
    if SPACES.get(space) == "minilm":
        return None
    return float(cfg(space).get("query_wait") or 0.05)


def gpu_free(db) -> tuple:
    """(True, "") when the GPU is free for the long space (design 38 §3.4): no LLM loaded, or free memory (free +
    inactive) at least models.free_mb_min (floor models.light_free_mb_min); from the stored readings (plan 34), never
    probed here. The long space's own embedding model being loaded does not count."""
    import lucytop.models.jobs as lucy_model_jobs
    try:
        st = lucy_model_jobs.state(db)
    except Exception as exc:
        return False, f"GPU state unknown ({type(exc).__name__})"
    own = str(lucy_config.get("knowledge.ollama_model") or "")
    loaded = [m.get("name") for m in st.get("models") or () if isinstance(m, dict) and m.get("loaded")
              and str(m.get("name") or "").split(":")[0] != own.split(":")[0]]
    if not loaded:
        return True, ""
    free, limit = (st.get("memory") or {}).get("free"), lucy_model_jobs.threshold()
    if free is not None and free >= limit:
        return True, ""
    return False, f"GPU busy: {', '.join(map(str, loaded[:3]))} loaded and free memory under models.free_mb_min"


def may_build(space, idle, db) -> tuple:
    """(True, "") when this space may embed now: fast always; long only under the dreaming gate (idle_only) and only
    when the GPU is free."""
    if SPACES.get(space) == "minilm":
        return True, ""
    if cfg(space).get("idle_only", True) and not idle:
        return False, "waiting for idle"
    return gpu_free(db)


def load(space):
    """The space's embedder (None with embed.reason() set): fast is MiniLM (None when knowledge.embedder is none);
    long is the loopback ollama model with the space's keep_alive."""
    import lucytop.knowledge.embed as lucy_embed
    if space not in SPACES:
        return None
    if str(lucy_config.get("knowledge.embedder") or "") == "none":
        return lucy_embed.load("none")
    emb = lucy_embed.load(SPACES[space])
    if emb is not None and SPACES[space] != "minilm":
        emb.keep_alive = cfg(space).get("keep_alive")
    return emb


def cut(space, text):
    """The text a space reads: at most knowledge.spaces.<space>.max_tokens tokens (fast: knowledge.max_tokens, cut by
    the tokenizer itself)."""
    import lucytop.knowledge.embed as lucy_embed
    most = cfg(space).get("max_tokens")
    if not most or lucy_embed.tokens(text) <= int(most):
        return str(text)
    return " ".join(str(text).split()[:int(most)])[:4*int(most)]


def qualified(kdb, model, digest, coverage, baseline, score):
    """A changed digest has its own rows and has to win its own comparison."""
    from lucytop.knowledge import library
    won = coverage == 1 and baseline is not None and score is not None and score > baseline
    state = "active" if won else "filling" if coverage < 1 else "held"
    with library.write(kdb):
        kdb.execute("INSERT OR REPLACE INTO spaces VALUES(?,?,?,?,?)",
                    (model+"@"+digest, model, digest, state, coverage))
    return won


def comparison_index(kdb, emb, kinds):
    """Only rows from this model, including its digest, even on a cold restart."""
    from lucytop.knowledge import engine, recall
    if not emb.dim:
        row = kdb.execute("SELECT dim FROM vecs WHERE model=? LIMIT 1", (emb.model,)).fetchone()
        if not row:
            return None
        emb.dim = row[0]
    index = engine.NumpyEngine(emb.model, emb.dim)
    import numpy as np
    for cid, h, kind, at, hard, blob in kdb.execute("SELECT c.id,c.hash,c.kind,c.at,c.hard,v.vec FROM chunks c JOIN vecs v "
            "ON c.hash=v.hash WHERE v.model=? AND c.archived=0 AND c.kind IN (SELECT value FROM json_each(?))",
            (emb.model, json.dumps(kinds))):
        index.add([recall.engine_id(cid,h)], [np.frombuffer(blob, np.float32)], [{"at": at, "kind": kind, "hard": hard}])
    return index


def compare(kdb, models, kinds, stop):
    """Run the owner's questions over the same library twice. A missing recording or no gain keeps MiniLM."""
    from lucytop.knowledge import evals, recall
    path = lucy_config.data_dir()/"evals"/"questions.yaml"
    if not path.is_file():
        return False
    questions = evals.load_questions(path)
    scores = []
    for name in ("fast", "long"):
        emb = models[name]
        index = comparison_index(kdb, emb, kinds)
        if not index:
            return False
        answers = []
        for q in questions:
            if stop():
                return False
            answers.append((q, recall.search(kdb, q["question"], None, None, kinds=kinds, k=evals.AT,
                                             spaces=[(name, emb, index, None)])))
        scores.append(evals.score(answers))
    before, after = scores
    safe = all(after[m] >= before[m] for m in ("hit_at_5", "all_at_5", "multi_hop_all_at_5") if before[m] is not None)
    return qualified(kdb, emb.name, emb.digest, 1., before["mrr"], after["mrr"] if safe else None)


def rerank(emb, query, hits, deadline):
    """An opted-in local Qwen reranker answers yes/no. Any timeout or malformed answer preserves the ordering."""
    import time
    from lucytop.llm import gateway
    cfg = lucy_config.get("knowledge.qwen")
    model, digest = cfg.get("reranker"), cfg.get("reranker_digest")
    if not model or not digest or not getattr(emb, "digest", None) or not hits:
        return hits
    if not emb.adapter.pinned(model, digest):
        return hits
    labels = []
    for h in hits:
        left = deadline-time.monotonic()
        if left <= 0:
            return hits
        result = gateway.call("memory_judge", "Does the document answer the query? Answer yes or no.",
                              f"<Query>: {query}\n<Document>: {h['text']}", provider="ollama", model=model,
                              timeout=left, source="task")
        answer = (result.text or "").strip().lower()
        if not result.ok or answer not in ("yes", "no"):
            return hits
        labels.append(answer == "yes")
    return [h for _,h in sorted(zip(labels,hits), key=lambda pair: not pair[0])]
