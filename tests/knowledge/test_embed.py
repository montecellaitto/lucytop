"""The embedder (plan 29 Task 1): FakeEmbedder for every test, the real loader only from pinned local files, never a
download. One test (needs_model) uses real MiniLM files from LUCYTOP_TEST_MODEL_DIR and is skipped without them."""
import builtins
import hashlib
import re
from pathlib import Path

import numpy as np
import pytest

import lucytop.core.config as lucy_config
import lucytop.knowledge.embed as lucy_embed

SRC = Path(lucy_embed.__file__).resolve().parent


@pytest.fixture(autouse=True)
def fresh():
    lucy_embed.unload()
    yield
    lucy_embed.unload()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def files(folder, model=b"not really onnx", tokenizer=b"{}"):
    folder.mkdir(parents=True, exist_ok=True)
    (folder/"model.onnx").write_bytes(model)
    (folder/"tokenizer.json").write_bytes(tokenizer)
    return {"model": sha(model), "tokenizer": sha(tokenizer)}


def test_fake_embedder_deterministic_unit(fake_embedder):
    texts = ["restart the docker daemon", "docker service won't start", "edit my zshrc", ""]
    a, b = fake_embedder.embed(texts), fake_embedder.embed(list(texts))
    assert a.dtype == np.float32 and a.shape == (4, 384) and np.array_equal(a, b)
    assert np.allclose(np.linalg.norm(a, axis=1), 1.0, atol=1e-5)
    assert a[0] @ a[1] > a[0] @ a[2]   # shared token "docker"
    assert fake_embedder.embed([]).shape == (0, 384)
    assert isinstance(fake_embedder, lucy_embed.Embedder)


def test_load_missing_files_none_with_reason(tmp_path):
    assert lucy_embed.load("minilm", folder=tmp_path/"nowhere", digests={"model": "a"*64, "tokenizer": "b"*64}) is None
    assert "missing" in lucy_embed.reason() and "model.onnx" in lucy_embed.reason()
    assert lucy_embed.folder("minilm") == lucy_config.data_dir()/"models"/"minilm"
    assert lucy_embed.load() is None   # the repo pins MiniLM, but the scratch data folder has no model files
    assert "missing" in lucy_embed.reason() and "keyword-only" in lucy_embed.reason()
    assert lucy_embed.load("nosuch") is None and "nosuch" in lucy_embed.reason()


def test_bad_model_hash_keyword_only(tmp_path, monkeypatch):
    built = []
    monkeypatch.setattr(lucy_embed, "_build", lambda *a: built.append(a))
    digests = files(tmp_path/"m")
    bad = dict(digests, model="0"*64)
    assert lucy_embed.load("minilm", folder=tmp_path/"m", digests=bad) is None
    assert "sha256" in lucy_embed.reason() and "model.onnx" in lucy_embed.reason() and not built
    bad = dict(digests, tokenizer="0"*64)
    assert lucy_embed.load("minilm", folder=tmp_path/"m", digests=bad) is None
    assert "sha256" in lucy_embed.reason() and "tokenizer.json" in lucy_embed.reason() and not built


def test_onnxruntime_failure_keyword_only(tmp_path):
    digests = files(tmp_path/"m")   # hashes match, but the bytes are not a model: onnxruntime refuses them
    assert lucy_embed.load("minilm", folder=tmp_path/"m", digests=digests) is None
    assert "could not load" in lucy_embed.reason()


def test_missing_runtime_keyword_only(tmp_path, monkeypatch):
    real = builtins.__import__

    def refuse(name, *a, **k):
        if name.split(".")[0] in ("onnxruntime", "tokenizers"):
            raise ImportError(f"No module named {name!r}")
        return real(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", refuse)
    digests = files(tmp_path/"m")
    assert lucy_embed.load("minilm", folder=tmp_path/"m", digests=digests) is None
    assert "not installed" in lucy_embed.reason() and "keyword-only" in lucy_embed.reason()


def test_symlinked_model_file_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(lucy_embed, "_build", lambda *a: object())
    digests = files(tmp_path/"real")
    (tmp_path/"m").mkdir()
    (tmp_path/"m"/"model.onnx").symlink_to(tmp_path/"real"/"model.onnx")
    (tmp_path/"m"/"tokenizer.json").write_bytes(b"{}")
    assert lucy_embed.load("minilm", folder=tmp_path/"m", digests=digests) is None
    assert "model.onnx" in lucy_embed.reason()


def test_load_caches_one_session_and_unloads(tmp_path, monkeypatch):
    built = []

    class Stub:
        model, dim = "minilm", 384

        def embed(self, texts):
            return np.zeros((len(texts), 384), dtype=np.float32)

    def build(kind, model, tokenizer, threads, max_tokens):
        built.append((kind, model, tokenizer, threads, max_tokens))
        return Stub()
    monkeypatch.setattr(lucy_embed, "_build", build)
    digests = files(tmp_path/"m", model=b"M", tokenizer=b"T")
    one = lucy_embed.load("minilm", folder=tmp_path/"m", digests=digests)
    assert one is not None and lucy_embed.load("minilm", folder=tmp_path/"m", digests=digests) is one
    assert built == [("minilm", b"M", "T", int(lucy_config.get("knowledge.threads")), int(lucy_config.get("knowledge.max_tokens")))]
    assert lucy_embed.reason() == ""   # loaded: nothing to explain
    lucy_embed.idle_check(now=lucy_embed.last_used()+float(lucy_config.get("knowledge.idle_unload_s"))-1)
    assert lucy_embed.load("minilm", folder=tmp_path/"m", digests=digests) is one
    lucy_embed.idle_check(now=lucy_embed.last_used()+float(lucy_config.get("knowledge.idle_unload_s"))+1)
    assert lucy_embed.load("minilm", folder=tmp_path/"m", digests=digests) is not one and len(built) == 2
    lucy_embed.unload()
    assert lucy_embed.load("minilm", folder=tmp_path/"m", digests=digests) is not None and len(built) == 3


def test_minilm_mean_pools_over_the_mask_and_normalises():
    """MiniLM.embed with a stub session (no model file): padding is masked out of the mean, rows are unit float32."""
    from tokenizers import Tokenizer, models, pre_tokenizers
    tok = Tokenizer(models.WordLevel({"[PAD]": 0, "[UNK]": 1, "docker": 2, "restart": 3, "zshrc": 4}, unk_token="[UNK]"))
    tok.pre_tokenizer = pre_tokenizers.Whitespace()
    tok = Tokenizer.from_str(tok.to_str())
    tok.enable_truncation(max_length=3)
    tok.enable_padding(pad_id=0, pad_token="[PAD]")
    seen = {}

    class Port:
        def __init__(self, name, shape=None):
            self.name, self.shape = name, shape

    class Session:
        def get_inputs(self):
            return [Port("input_ids"), Port("attention_mask")]

        def get_outputs(self):
            return [Port("last_hidden_state", ["batch", "seq", 4])]

        def run(self, names, feeds):
            seen.update(feeds)
            ids = feeds["input_ids"]
            return [np.stack([ids*1.0, ids*0.0+1, ids*0.0, ids*0.0], axis=-1).astype(np.float32)]
    emb = lucy_embed.MiniLM("minilm", Session(), tok)
    rows = emb.embed(["restart docker", "zshrc docker restart restart"])
    assert emb.dim == 4 and rows.dtype == np.float32 and rows.shape == (2, 4)
    assert set(seen) == {"input_ids", "attention_mask"} and seen["input_ids"].shape == (2, 3)   # truncated at max_tokens
    mean = np.array([2.5, 1.0, 0, 0])   # (3+2)/2 over the two real tokens; the pad (id 0) is masked out
    assert np.allclose(rows[0], mean/np.linalg.norm(mean), atol=1e-6)
    assert np.allclose(np.linalg.norm(rows, axis=1), 1.0, atol=1e-6)
    assert emb.embed([]).shape == (0, 4)


def test_minilm_embeds_in_bounded_batches(monkeypatch):
    """However many texts, each session run sees at most knowledge.embed_batch of them (bounded peak memory)."""
    from tokenizers import Tokenizer, models, pre_tokenizers
    tok = Tokenizer(models.WordLevel({"[PAD]": 0, "[UNK]": 1, "a": 2, "b": 3}, unk_token="[UNK]"))
    tok.pre_tokenizer = pre_tokenizers.Whitespace()
    tok.enable_padding(pad_id=0, pad_token="[PAD]")
    sizes = []

    class Port:
        def __init__(self, name, shape=None):
            self.name, self.shape = name, shape

    class Session:
        def get_inputs(self):
            return [Port("input_ids"), Port("attention_mask")]

        def get_outputs(self):
            return [Port("out", ["batch", "seq", 2])]

        def run(self, names, feeds):
            ids = feeds["input_ids"]
            sizes.append(len(ids))
            return [np.stack([ids*1.0, ids*0.0+1], axis=-1).astype(np.float32)]
    real = lucy_config.get
    monkeypatch.setattr(lucy_config, "get", lambda key: 4 if key == "knowledge.embed_batch" else real(key))
    texts = [("a " if i % 2 else "b ")*(i % 5+1) for i in range(11)]
    emb = lucy_embed.MiniLM("minilm", Session(), tok)
    rows = emb.embed(texts)
    assert sizes == [4, 4, 3] and rows.shape == (11, 2) and rows.dtype == np.float32
    sizes.clear()
    assert np.allclose(rows, np.concatenate([emb.embed(texts[i:i+1]) for i in range(11)]), atol=1e-6)   # slicing changes no row
    assert np.allclose(np.linalg.norm(rows, axis=1), 1.0, atol=1e-6)


def test_embedder_never_downloads():
    """The knowledge package loads model files from a local folder only: no hub, no URL fetch (preflight F3)."""
    banned = re.compile(r"from_pretrained|urllib|requests|https?:|http\.client|hf_hub")
    for path in sorted(SRC.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        assert not banned.search(text), f"{path.name}: {banned.search(text).group()}"


def test_knowledge_tunables_are_in_schema_and_readme():
    schema = lucy_config.schema()
    readme = (lucy_config.ROOT/"config/README.md").read_text(encoding="utf-8")
    for key in ("threads", "idle_unload_s", "max_tokens", "embed_batch", "max_file_kb", "tool_timeout", "tool_output_kb"):
        entry = schema[f"lucytop.yaml:knowledge.{key}"]
        value = lucy_config.get("knowledge."+key)
        assert lucy_config.validate_value(entry, value) == value
        assert f"`{key}`" in readme, key
    assert not [k for k in schema if k.startswith("lucytop.yaml:knowledge.models")]   # repo-only (preflight F15)
    assert "knowledge.models" in (lucy_config.ROOT/"config/schema.yaml").read_text(encoding="utf-8").split("\n\"", 1)[0]
    assert "`models`" in readme
    assert any(p == "lucytop.yaml:knowledge.models.*" for p in lucy_config.DENIED)
    pins = lucy_config.get("knowledge.models.minilm")
    assert set(pins) == {"url_model", "url_tokenizer", "sha256_model", "sha256_tokenizer"}
    assert all(str(pins[k]).startswith("https://") for k in ("url_model", "url_tokenizer"))
    assert all(re.fullmatch(r"[0-9a-f]{64}", pins[k]) for k in ("sha256_model", "sha256_tokenizer"))   # pinned
    assert all("/resolve/1110a243fdf4706b3f48f1d95db1a4f5529b4d41/" in pins[k] for k in ("url_model", "url_tokenizer"))


def test_empty_pins_still_mean_keyword_only(monkeypatch):
    real = lucy_config.get
    models = {**real("knowledge.models"), "minilm": dict(real("knowledge.models.minilm"), sha256_model="", sha256_tokenizer="")}
    monkeypatch.setattr(lucy_config, "get", lambda key, *a: models if key == "knowledge.models" else real(key, *a))
    assert lucy_embed.load() is None
    assert "not pinned" in lucy_embed.reason() and "keyword-only" in lucy_embed.reason()


@pytest.mark.needs_model
def test_real_minilm_similarity(model_dir):
    digests = {name: sha((model_dir/f).read_bytes()) for name, f in lucy_embed.FILES.items()}
    emb = lucy_embed.load("minilm", folder=model_dir, digests=digests)
    assert emb is not None, lucy_embed.reason()
    rows = emb.embed(["restart the docker daemon", "docker service won't start", "edit my zshrc"])
    assert rows.dtype == np.float32 and rows.shape == (3, emb.dim) and emb.dim == 384
    assert np.allclose(np.linalg.norm(rows, axis=1), 1.0, atol=1e-4)
    assert rows[0] @ rows[1] > rows[0] @ rows[2]
