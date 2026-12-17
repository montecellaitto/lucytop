"""The base install stays light (57 §16, 58 R8): six packages, no server but LucyTop's own, and no extra unless chosen."""
import ast
import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = {"pyyaml", "mcp", "numpy", "onnxruntime", "tokenizers", "sqlite-vec"}
EXTRAS = {"local": set(), "ann": {"usearch"}, "ingest": {"haystack-ai", "pypdf", "python-docx"}, "team": {"nats-py"}}
IMPORTS = {"usearch", "haystack", "pypdf", "docx", "nats"}   # what the extras are imported as
SERVERS = {"redis", "kafka", "confluent_kafka", "pika", "celery", "psycopg", "psycopg2", "pymongo", "elasticsearch", "opensearchpy",
           "qdrant_client", "chromadb", "pymilvus", "docker", "langchain", "langgraph", "llama_index", "flask", "fastapi", "django"}


def name(dep):
    return re.match(r"[A-Za-z0-9._-]+", dep).group().lower()


def test_what_is_installed():
    project = tomllib.loads((ROOT/"pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert {name(d) for d in project["dependencies"]} == BASE and "sqlite-vec==0.1.9" in project["dependencies"]
    lines = (ROOT/"requirements.txt").read_text(encoding="utf-8").splitlines()
    assert {name(x) for x in lines if x.strip() and not x.startswith("#")} == BASE
    extras = {k: {name(d) for d in v} for k, v in project["optional-dependencies"].items() if k != "test"}
    assert extras == EXTRAS


def test_nothing_imports_an_extra_or_a_servers_client():
    """An extra is imported inside the function that needs it, never when a module loads; a server's client nowhere."""
    for file in sorted((ROOT/"src").rglob("*.py")):
        tree = ast.parse(file.read_text(encoding="utf-8"))
        inside = {id(x) for f in ast.walk(tree) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)) for x in ast.walk(f)}
        for node in ast.walk(tree):
            mods = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) and not node.level else []
            tops = {m.split(".")[0] for m in mods}
            assert not tops & SERVERS, (file.name, tops)
            assert not (tops & IMPORTS and id(node) not in inside), (file.name, tops)


def test_the_base_runs_with_no_extra_installed():
    block = f"import sys\nsys.modules.update(dict.fromkeys({sorted(IMPORTS)!r}))\n"   # None: importing it raises
    code = block+"import lucytop.cli, lucytop.storage.bus, lucytop.storage.vec, lucytop.plane.collector, lucytop.knowledge.librarian"
    got = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env={"PYTHONPATH": str(ROOT/"src"), "PATH": "/usr/bin:/bin", "HOME": "/nonexistent"},
                         capture_output=True, text=True)
    assert got.returncode == 0, got.stderr[-1500:]
