"""The base install stays light (57 §16, 58 R8): six packages, no server but LucyTop's own, and no extra unless chosen."""
import ast
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BASE = {"pyyaml", "mcp", "numpy", "onnxruntime", "tokenizers", "sqlite-vec"}
EXTRAS = {"local": set(), "ann": {"usearch"}, "ingest": {"haystack-ai", "pypdf", "python-docx"}, "team": {"nats-py"}, "desktop":{"mcp"}}
IMPORTS = {"usearch", "haystack", "pypdf", "docx", "nats", "websockets"}   # what the extras are imported as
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


def test_mcp_stays_on_the_version_the_server_runs_on():
    """mcp 2.x has no mcp.server.fastmcp: the server dies at start, and Lucy and Luke have no tools."""
    from lucytop.core import config as lucy_config
    project = tomllib.loads((ROOT/"pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert "mcp>=1,<2" in project["dependencies"]
    assert re.search(r"^mcp>=1,<2\b", (ROOT/"requirements.txt").read_text(encoding="utf-8"), re.M)
    assert "mcp.server.fastmcp" in lucy_config.get("install.modules")   # what --install and --upgrade check for


@pytest.mark.slow
@pytest.mark.parametrize("profile,env,tool", [((), {"LUCY_PANE": "C"}, "brief"), (("--profile", "native"), {}, "brief")])
def test_the_tool_server_starts(tmp_path, profile, env, tool):
    """Started the way Claude starts it: it answers, and lists its tools."""
    import json
    import os
    ask = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "test", "version": "0"}}},
           {"jsonrpc": "2.0", "method": "notifications/initialized"}, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}]
    p = subprocess.Popen([sys.executable, str(ROOT/"src/lucytop/lucy/mcp.py"), *profile],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         env={**os.environ, "HOME": str(tmp_path), **env})
    try:
        answers = []
        for line in ask:
            p.stdin.write(json.dumps(line)+"\n")
            p.stdin.flush()
            if "id" in line:
                got = p.stdout.readline()
                assert got, p.stderr.read()[-800:]
                answers.append(json.loads(got))
    finally:
        p.kill()
        p.communicate()
    assert answers[0]["result"]["serverInfo"]["name"] and tool in {t["name"] for t in answers[1]["result"]["tools"]}
