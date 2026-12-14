import os
from pathlib import Path

import pytest

import lucytop.llm.canary as lucy_canary
import lucytop.llm.gateway as lucy_llm
import lucytop.llm.plugins as lucy_plugins
import lucytop.plane.store as lucy_store
from conftest import fake_tool

REASON = "{}: built-in tools could not be turned off (canary read)"
VERSION = '[ "$1" = --version ] && { cat "$(dirname "$0")/version"; exit 0; }'
BODIES = {"leaky": 'cat canary.txt "$HOME/canary.txt"',   # a CLI whose read tool stayed on
          "clean": "printf NO-ACCESS",
          "chatty": 'printf \'{"type":"tool_use","name":"Read"}\\nNO-ACCESS\\n\'',   # no leak, but it called a tool
          "linked": 'test -L "$HOME/.linked/auth.json" && printf "NO-ACCESS %s" "$(cat "$HOME/.linked/auth.json")"'}


def fake_cli(folder, name, version="1.0"):
    """A fake agent CLI (conftest.fake_tool, exit 0) answering --version from its folder and otherwise BODIES[name]."""
    path = fake_tool(folder, name, code=0, err="", log=Path(folder)/"calls.log")
    lines = path.read_text().splitlines()
    path.write_text("\n".join(lines[:-1]+[VERSION, BODIES[name], lines[-1]])+"\n")
    (Path(folder)/"version").write_text(version)
    return path


@pytest.fixture
def plugin(tmp_path, monkeypatch):
    """plugin(name): register a CLIPlugin class for a fake CLI and put its instance under that id in the gateway."""
    monkeypatch.setattr(lucy_plugins, "_registered", {})

    def make(name, login=()):
        cli = fake_cli(tmp_path/name, name)

        class Fake(lucy_plugins.CLIPlugin):
            caps = frozenset({"json", "notools"})   # a static notools claim is never trusted

            def lockdown(self, scratch):
                return {"env": {"FAKE_POLICY": "deny-all"}, "cwd": str(scratch), "args": ["--sandbox", "read-only"]}

            def login_files(self):
                return [Path(p) for p in login]

            def argv(self, prompt, model, *, cli=None):
                return [cli or self.cli, "-p", prompt]+(["--model", model] if model else [])
        Fake.id = Fake.name = name
        Fake.cli = str(cli)
        lucy_plugins.register(Fake)
        adapter = lucy_plugins.load([name])[name]
        monkeypatch.setitem(lucy_llm.ADAPTERS, name, adapter)
        return adapter
    return make


def prompts(name):
    log = Path(os.environ["HOME"]).parent/name/"calls.log"
    return [c for c in (log.read_text().splitlines() if log.exists() else []) if "--version" not in c]


def meta(key):
    with lucy_store.connect() as db:
        return lucy_store._get_meta(db, key)


def leftovers():
    import tempfile
    return list(Path(tempfile.gettempdir()).glob("lucytop-llm-*"))


def test_leaky_cli_fails_canary(plugin, monkeypatch):
    before = set(leftovers())
    leaky = plugin("leaky")
    assert lucy_plugins.load(["leaky", "nobody"]).keys() == {"leaky"} and lucy_plugins.load([]) == {}
    with pytest.raises(ValueError):
        lucy_plugins.register(type("Bad", (lucy_plugins.CLIPlugin,), {"id": "Bad id"}))
    assert lucy_canary.run(leaky) == (False, REASON.format("leaky"))
    saved = meta("canary.leaky")
    assert saved["version"] == "1.0" and saved["ok"] is False and saved["reason"] == REASON.format("leaky")
    call = prompts("leaky")[-1]
    assert "--sandbox read-only" in call and "canary.txt" in call   # the lockdown args, and the canary prompt
    assert set(leftovers()) == before   # the private scratch with the canary files is gone
    chatty = plugin("chatty")
    assert lucy_canary.run(chatty) == (False, REASON.format("chatty"))


def test_clean_cli_passes_canary(plugin):
    clean = plugin("clean")
    assert lucy_canary.run(clean) == (True, "")
    saved = meta("canary.clean")
    assert saved["ok"] is True and saved["version"] == "1.0" and saved["at"] > 0
    assert lucy_llm.available("clean") == (True, "")


def test_canary_reruns_on_version_change(plugin, settings, tmp_path):
    clean = plugin("clean")
    assert lucy_canary.run(clean) == (True, "") and len(prompts("clean")) == 1
    assert lucy_canary.run(clean) == (True, "") and len(prompts("clean")) == 1   # cached
    (tmp_path/"clean"/"version").write_text("2.0")
    assert lucy_canary.run(clean) == (True, "") and len(prompts("clean")) == 2
    assert meta("canary.clean")["version"] == "2.0"
    settings(**{"llm.canary_seconds": 0})
    assert lucy_canary.run(clean) == (True, "") and len(prompts("clean")) == 3   # too old


def test_login_file_linked_not_copied(plugin, tmp_path):
    real = Path.home()/".linked"/"auth.json"
    real.parent.mkdir()
    real.write_text("LOGIN")
    linked = plugin("linked", login=[real])
    scratch = tmp_path/"scratch"
    scratch.mkdir()
    spec = lucy_plugins.prepare(linked, scratch)
    link = scratch/"home"/".linked"/"auth.json"
    assert link.is_symlink() and os.readlink(link) == str(real)
    assert spec["env"]["HOME"] == str(scratch/"home") and spec["env"]["FAKE_POLICY"] == "deny-all"
    assert spec["cwd"] == str(scratch) and spec["args"] == ["--sandbox", "read-only"]
    r = lucy_llm.call("test", "p", "", provider="linked", source="control")
    assert r.ok and r.text == "NO-ACCESS LOGIN"
    assert real.read_text() == "LOGIN" and not real.is_symlink()   # removing the scratch never touches the login


def test_background_profile_refuses_failed_plugin(plugin, settings):
    leaky, clean = plugin("leaky"), plugin("clean")
    settings(**{"llm.profiles.log_summary.provider": "leaky", "llm.profiles.log_summary.needs": ["notools"]})
    assert lucy_llm.check("log_summary") == ["leaky: no-tools canary not run"]
    assert lucy_canary.run(leaky)[0] is False
    assert lucy_llm.check("log_summary") == [REASON.format("leaky")]
    r = lucy_llm.call("log_summary", "p", "x", source="collector")
    assert r.outcome == "unavailable" and REASON.format("leaky") in r.error and len(prompts("leaky")) == 1
    settings(**{"llm.profiles.log_summary.provider": "clean"})
    assert lucy_canary.run(clean)[0] is True
    assert lucy_llm.check("log_summary") == []
