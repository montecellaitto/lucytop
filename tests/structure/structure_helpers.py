"""Shared by the structure guards and record.py: the module map, public surface, security lists and entry points,
read from whichever layout the checkout has (flat before Task 14, src/lucytop after)."""
import ast
import importlib
import json
import os
import re
import select
import shutil
import subprocess
import sys
import time
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
MAP = yaml.safe_load((HERE/"module_map.yaml").read_text(encoding="utf-8"))
MOVED = (REPO/"src"/"lucytop"/"__init__.py").exists()
PY = [old for old in MAP if old.endswith(".py")]


def dotted(new):
    """src/lucytop/core/config.py -> lucytop.core.config"""
    return ".".join(Path(new).with_suffix("").parts[1:])


def modname(old):
    return dotted(MAP[old]) if MOVED else Path(old).stem


def load(old):
    return importlib.import_module(modname(old))


def path(old):
    return REPO/(MAP[old] if MOVED else old)


def surface(file):
    """Public names defined at a module's top level: functions, classes and UPPERCASE constants."""
    names = set()
    for node in ast.parse(Path(file).read_text(encoding="utf-8")).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            for target in (node.targets if isinstance(node, ast.Assign) else [node.target]):
                for name in ast.walk(target):
                    if isinstance(name, ast.Name) and name.id.isupper():
                        names.add(name.id)
    return sorted(n for n in names if not n.startswith("_"))


def _sandbox(mode):
    """Lucy's sandbox block under claude.lucy.sandbox = mode."""
    panes = load("lucy_panes.py")
    from unittest import mock
    get = panes.lucy_config.get
    with mock.patch.object(panes.lucy_config, "get", lambda k, *a, **kw: mode if k == "claude.lucy.sandbox" else get(k, *a, **kw)):
        return panes.sandbox_settings() or {}


def _sandbox_keys(mode):
    block = _sandbox(mode)
    return {k: sorted(v) if isinstance(v, dict) else v for k, v in sorted(block.items())
            if k in ("filesystem", "network")} | {"top": sorted(block)}


def _default_sandbox_mode(panes):
    """The mode an unset or unknown claude.lucy.sandbox gives, and the one lucytop.yaml ships."""
    from unittest import mock
    get = panes.lucy_config.get
    with mock.patch.object(panes.lucy_config, "get", lambda k, *a, **kw: "?" if k == "claude.lucy.sandbox" else get(k, *a, **kw)):
        unknown = panes.sandbox_mode()
    return unknown if unknown == panes.sandbox_mode() else [unknown, panes.sandbox_mode()]


def security():
    """The security boundaries as data, so a move can be proven to change none of them."""
    term, panes, mcp, cfg, secrets, claude, cat, guard = (load(m) for m in ("lazy_terminal.py", "lucy_panes.py", "lucy_mcp.py",
                                                                             "lucy_config.py", "lucy_secrets.py", "lucy_llm_claude.py",
                                                                             "lucy_tools.py", "lucy_guard.py"))
    keys = load("lucy_keys.py")
    selfmod, settings = load("lucy_selfmod.py"), load("lucy_settings.py")
    tools = sorted(fn.__name__ for fn in mcp.TOOLS)
    return {"CHECKS": {k: list(v) for k, v in term.CHECKS.items()},
            "claude_args": claude.ClaudeCLI().argv("PROMPT", None, cli="CLI"),   # the provider sandbox flags (llm gateway)
            "ALLOWED": list(panes.ALLOWED),
            "LUKE_ALLOWED": list(panes.LUKE_ALLOWED),   # plan 36 T5: Luke (CC), owner-approved = Lucy's list
            "luke_flags": list(panes.LUKE_FLAGS),       # plan 36 T5: Luke's sandbox flags (no native tools)
            # hotfix: shell calls a voice never runs unprompted (ask rules in --settings); this interpreter shown as PYTHON
            "voice_shell_ask": [r.replace(panes.PYTHON, "PYTHON") for r in panes.VOICE_SHELL_ASK],
            # what a voice may not change unprompted (Edit asks; guard and strict: sandbox denyWrite), besides the root
            # launchers, the venv, the data folder and a worktree's git dirs; strict adds strict_home (hotfix 3, owner)
            "voice_protected": {"whole_checkout": panes.protected_paths()[0] == (os.path.realpath(panes.lucy_config.ROOT), True),
                                "home": list(panes.PROTECTED_HOME), "strict_home": list(panes.STRICT_HOME)},
            # hotfix: Lucy's shell sandbox per mode: what must hold, and which keys exist (no exclusions; strict: no
            # unix-socket allow). Hotfix 3 (owner): guard is the default, strict was
            "voice_sandbox": {"strict": dict(panes.SANDBOX_STRICT),
                              "strictAllowlist": _sandbox("strict").get("network", {}).get("strictAllowlist"),
                              "keys": _sandbox_keys("strict"),
                              "default": _default_sandbox_mode(panes),
                              "superseded": {"default": "strict"},
                              "guard": {"write": list(panes.GUARD_WRITE),
                                        "network": _sandbox("guard").get("network"),
                                        "keys": _sandbox_keys("guard")}},
            "luke_tools": sorted(fn.__name__ for fn in mcp.luke_tools()),
            "DENIED": list(cfg.DENIED),
            "always_ask": [n for n in tools if "mcp__lucytop__"+n not in panes.ALLOWED],
            "tools": tools,
            "native_tools": sorted(fn.__name__ for fn in mcp.native_tools()),
            "BLOCKED_KEYS": sorted(mcp.BLOCKED_KEYS), "NAMED_KEYS": sorted(mcp.NAMED_KEYS),
            "CONFIRMING": mcp.CONFIRMING.pattern,
            "SECRET_RULES": [p.pattern for p, _ in secrets.SECRET_RULES],
            "catalog": {t.name: [t.grade, sorted(t.roles)] for t in cat.CATALOG.values()},   # the tool catalog's grades
            "catalog_deletes": sorted(cat.DELETES),
            "model_start_argv": {k: list(v) for k, v in sorted(load("lucy_models.py").START.items())},   # plan 34: the only server start lines
            "task_tools": [fn.__name__ for fn in mcp.task_tools((), "r")],
            # the only checks hypothesis testing runs itself; any other proposed test becomes a Decision (plan 35 T8)
            "knowledge.hypotest": {"READ_ONLY": list(load("lucy_hypotest.py").READ_ONLY),
                                   "PROPOSED": list(load("lucy_hypotest.py").PROPOSED)},
            # the knowledge indexers' never-read list and fixed tools (argv built with placeholder arguments)
            "knowledge.guard": {"NEVER": list(guard.NEVER), "NAME_RULES": guard.NAME_RULES.pattern,
                                "ROFF_REQUESTS": sorted(guard.ROFF_REQUESTS), "BENIGN_ESCAPES": guard.BENIGN_ESCAPES,
                                "TOOLS": {"man_w": guard.TOOLS["man_w"]("PAGE"), "man": guard.TOOLS["man"]("PAGE"),
                                          "mandoc": guard.TOOLS["mandoc"]("/FILE"),
                                          "mdfind": {q: guard.TOOLS["mdfind"]("/ROOT", q) for q in sorted(guard.QUERIES)},
                                          "mdls": guard.TOOLS["mdls"]("/FILE"), "brew": guard.TOOLS["brew"](),
                                          "git": guard.TOOLS["git"]("/REPO", "2000-01-01")}},
            "KEY_GUARD": {"DESTRUCTIVE": sorted(keys.DESTRUCTIVE), "CONFIRM_YES": sorted(keys.CONFIRM_YES),
                          "VOICE_REFUSED": sorted(keys.VOICE_REFUSED), "MCP_NAMED_KEYS": sorted(mcp.NAMED_KEYS),   # plan 36: the key guard
                          "RESERVED": sorted(keys.RESERVED),
                          "OWNER_ROW_REFUSED": sorted(keys.OWNER_ROW_REFUSED),   # hotfix: approve/reject on owner-only rows
                          "CONFIRM_ARGS": list(__import__("inspect").signature(mcp.dashboard_confirm).parameters)},   # hotfix: expect names the ⚠
            # guarded self-modification (plan 35 T9): what it may change, the code ranges, and what it may never touch
            "knowledge.selfmod": {"PROMPTS": list(selfmod.SCOPE["prompts"]),
                                  "TUNABLES": {k: list(v) for k, v in sorted(selfmod.SCOPE["tunables"].items())},
                                  "PROTECTED_PROMPTS": list(selfmod.PROTECTED_PROMPTS),
                                  "OWNER_PROMPTS": list(selfmod.OWNER_PROMPTS),   # the laws (doc 48): owner-only
                                  "TUNABLE_ROOTS": list(selfmod.TUNABLE_ROOTS),
                                  "PROTECTED_KEYS": list(selfmod.PROTECTED_KEYS), "MAX_STEP_CAP": selfmod.MAX_STEP_CAP,
                                  "WRITERS": [w for w in settings.WRITERS],
                                  "FLAT_FALLBACKS": list(selfmod.FLAT_FALLBACKS), "OWNER_DOORS": list(selfmod.OWNER_DOORS),
                                  "UNFREEZE_DOORS": list(selfmod.UNFREEZE_DOORS),
                                  "SELF_APPLIED": list(load("lucy_actions.py").SELF_APPLIED),
                                  # plan 46 T3: self-tuning's carve-out, classes, the unread-signal watch cap, and signals
                                  "KNOWLEDGE": {k: list(v) for k, v in sorted(selfmod.KNOWLEDGE.items())},
                                  "CLASS": dict(sorted(selfmod.CLASS.items())), "WATCH_DAYS": dict(selfmod.WATCH_DAYS),
                                  "COUNT_RANGE_MAX": selfmod.COUNT_RANGE_MAX, "SIGNAL": dict(sorted(selfmod.SIGNAL.items())),
                                  # plan 46 T4: the research prior each tunable moves toward (45a §2)
                                  "PRIOR": dict(sorted(selfmod.PRIOR.items())),
                                  # doc 51 step 2 (ruling (b)): retired pins, each with its old range, date and why
                                  "superseded": {k: [list(r), when, why] for k, (r, when, why) in sorted(selfmod.SUPERSEDED.items())}},
            # pre-beta security pass: constants that bound what init, approved model actions, MCP keys and embedders may do
            "init": {"TARGETS": list(load("lucy_init.py").TARGETS), "JOBS": sorted(load("lucy_init.py").JOBS)},
            # doc 51 mechanism 12 (owner 39 Q2): a habit step is args-hashed (a command's exact argv; any change refuses),
            # and a step naming one of these irreversible verbs asks the owner every time
            "habits": {"STEP_HASH": {"command": load("lucy_chains.py").step_hash("run_command", {"cmd": "ls -l /tmp"}),
                                     "tool": load("lucy_chains.py").step_hash("snapshot", {"section": "disk"})},
                       "IRREVERSIBLE": {k: sorted(v) for k, v in load("lucy_chains.py").IRREVERSIBLE.items()},
                       # the only command shapes a habit runs alone (besides Lazy's CHECKS, pinned above)
                       "UNDOABLE": [list(x) for x in load("lucy_chains.py").UNDOABLE],
                       # the only service_control a habit runs alone: a restart of your own agent (re-checked live)
                       "SERVICE_ALONE": dict(load("lucy_chains.py").SERVICE_ALONE)},
            "MODEL_VERBS": list(load("lucy_actions.py").MODEL_VERBS),
            "LUCY_REFUSED": list(load("lucy_actions.py").LUCY_REFUSED),   # doc 51: kinds a voice never decides (erase among them)
            "OWNER_KINDS": list(load("lucy_actions.py").OWNER),
            # doc 51 step 2 ruling (a): only these owner doors erase; state tables an erase leaves to their own rules
            "messages": {k: list(getattr(load("lucy_message.py"), k)) for k in ("OWNER_ONLY", "DOORS")},   # who sends the owner's kinds
            "storage.forget": {"ACTS": list(load("lucy_log.py").ACTS)},   # what an owner's forget empties instead of deleting
            "knowledge.erase": {"DOORS": list(load("lucy_erase.py").DOORS), "KEEP": list(load("lucy_erase.py").KEEP)},
            # Beta 3 M1: folder tools: who approves one, what is always heavy, and LucyTop's own by their hash
            "toolhost": {"DOORS": list(load("lucy_toolhost.py").DOORS), "GRADES": list(load("lucy_toolhost.py").GRADES),
                         "HEAVY_NEEDS": list(load("lucy_toolhost.py").HEAVY_NEEDS), "KEEP_ENV": list(load("lucy_toolhost.py").KEEP_ENV),
                         "BUILTIN": dict(load("lucy_toolhost.py").BUILTIN)},
            "LUCY_REFUSED_DRAFTS": list(load("lucy_actions.py").LUCY_REFUSED_DRAFTS),   # plan 42 T5: stack drafts, Control only
            "mcp_keys": {"SEQUENCE": mcp.SEQUENCE.pattern, "GUARDED": sorted(mcp.GUARDED)},
            "embedding": {"SPACES": dict(load("lucy_spaces.py").SPACES), "RUNTIMES": list(load("lucy_embed.py").RUNTIMES)},
            # B16 service control: the only launchctl lines that change a service, the sudo line handed to Lazy for a
            # system daemon, the read-only re-check, the states each action acts on and the never-touch list
            "service_control": _service_control(load("lucy_services.py")),
            # plan 42 T1: Stacks' authors, owner-only kinds and fields, hard caps and the local-only fence marker
            "knowledge.stacks": {"AUTHORS": list(load("lucy_stacks.py").AUTHORS),
                                 "OWNER_KINDS": list(load("lucy_stacks.py").OWNER_KINDS),
                                 "OWNER_FIELDS": list(load("lucy_stacks.py").OWNER_FIELDS),
                                 "CAPS": dict(load("lucy_stacks.py").CAPS),
                                 "LOCAL_FENCE": load("lucy_stacks.py").LOCAL_FENCE,
                                 "LOCAL_FENCE_ASCII": load("lucy_stacks.py").LOCAL_FENCE_ASCII,   # plan 42 T3
                                 "MEMBER": load("lucy_stacks.py").MEMBER.pattern,
                                 "SETS_DEPTH": [load("lucy_stacks.py").SETS_DEPTH_FLOOR, load("lucy_stacks.py").SETS_DEPTH_CAP]},
            # plan 42 T7: Initiative's level gate, hard budget caps, top level, quiet floor and the pause sources
            "plane.initiative": {"MAX_LEVEL": load("lucy_initiative.py").MAX_LEVEL,
                                 "CAPS": dict(load("lucy_initiative.py").CAPS),
                                 "QUIET_FLOOR": load("lucy_initiative.py").QUIET_FLOOR,
                                 "GATE": {str(k): [list(g), list(v)] for k, (g, v) in load("lucy_initiative.py").GATE.items()},
                                 "NEVER_GRADES": list(load("lucy_initiative.py").NEVER_GRADES),
                                 "MARK": load("lucy_initiative.py").MARK,   # plan 42 T8: a prompt so marked is an initiative turn
                                 "NONCE": load("lucy_initiative.py").NONCE.pattern,   # T8: MARK + the mark's own nonce begins it
                                 "TYPING_SECONDS": list(load("lucy_initiative.py").TYPING_SECONDS),
                                 "PRE_TOOL_HOOK": [panes.PRE, panes.OTHER_TOOLS],   # T8: denies outside LucyTop in a marked turn
                                 "PAUSED_SOURCES": list(load("lucy_pause.py").PAUSED_SOURCES),
                                 "SETTINGS_OWNER_ONLY": list(load("lucy_settings.py").OWNER_ONLY)},
            # plan 42 T2: the only git command lines Stacks runs (shell-free, hooks off, "--" before paths), their env
            "stacks.git": _stacks_git(load("lucy_stackgit.py")),
            # plan 44 T4b, the group chat: the only writers of stream.owner, the owner doors that decide (owner-chat
            # among them), the Mind line's decision verbs (never --say, never a voice) and the delivery heads the
            # pane hook writes as unsure (You?) when unmarked
            "group_chat": {"STREAM_DOORS": list(load("lucy_chat.py").DOORS), "DECIDE_DOORS": list(load("lucy_actions.py").DOORS),
                           "DECIDE": load("lucy_chat.py").DECIDE.pattern, "FORGET": load("lucy_chat.py").FORGET.pattern, "DELIVERY_HEADS": list(load("lucy_chat.py").DELIVERY_HEADS),
                           "RELAY_BUDGET": load("lucy_chat.py").RELAY_BUDGET}}


def _stacks_git(git):
    return {"PREFIX": list(git.PREFIX), "ARGV": {k: list(v) for k, v in git.ARGV.items()}, "ENV": list(git.ENV), "ERASE_ENV": list(git.ERASE_ENV),
            "REV": git.REV.pattern, "ODD": list(git.ODD), "UNSAFE_CONFIG": git.UNSAFE_CONFIG.pattern}


def _service_control(svc):
    return {"ACTIONS": list(svc.SERVICE_ACTIONS), "VERBS": dict(svc.SERVICE_VERBS),
            "LAUNCHCTL": {k: list(v) for k, v in sorted(svc.LAUNCHCTL.items())}, "PRINT": list(svc.LAUNCHCTL_PRINT),
            "SUDO": list(svc.SUDO), "PLIST_DIRS": {k: list(v) for k, v in sorted(svc.PLIST_DIRS.items())},
            "NEEDS": {k: list(v) for k, v in sorted(svc.NEEDS.items())}, "NEVER_TOUCH": list(svc.NEVER_TOUCH),
            "LABEL_RULE": svc.LABEL_RULE.pattern,
            "argv": {a: [w.replace(svc.user_domain(), "gui/UID") for w in svc.launchctl_argv(a, svc.user_domain(), "LABEL", "/PLIST")]
                     for a in svc.SERVICE_ACTIONS},
            "sudo": {a: svc.sudo_command(a, "LABEL", "/PLIST") for a in svc.SERVICE_ACTIONS}}


def scratch_env(home):
    """Scratch HOME, PATH without claude, a test collector label, no COLUMNS/LINES (argparse width pinned)."""
    env = {k: v for k, v in os.environ.items() if k not in ("COLUMNS", "LINES")}
    keep = [d for d in env.get("PATH", os.defpath).split(os.pathsep) if d and not os.path.exists(os.path.join(d, "claude"))]
    tmux = shutil.which("tmux")
    env.update(HOME=str(home), PATH=os.pathsep.join(keep), LUCYTOP_COLLECTOR_LABEL="io.lucytop.collector.test",
               LUCYTOP_SOCKET=env.get("LUCYTOP_SOCKET") or f"lucytest-structure-{os.getpid()}")
    if tmux and not shutil.which("tmux", path=env["PATH"]):   # tmux's folder may hold claude too: link tmux alone
        tools = Path(home)/".scratch-bin"
        tools.mkdir(exist_ok=True)
        if not (tools/"tmux").exists():
            (tools/"tmux").symlink_to(tmux)
        env["PATH"] = str(tools)+os.pathsep+env["PATH"]
    env.pop("TMUX", None)
    env.pop("TMUX_PANE", None)
    return env


def run(argv, home, timeout=60, columns=None):
    env = scratch_env(home)
    if columns:
        env["COLUMNS"] = str(columns)
    return subprocess.run(argv, cwd=REPO, env=env, capture_output=True, text=True, timeout=timeout,
                          stdin=subprocess.DEVNULL)


def collected(timeout=180):
    """Collected test node ids, the file part normalised to its module name (tests/x/test_a.py -> test_a)."""
    got = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", "tests"],
                         cwd=REPO, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                         env={**{k: v for k, v in os.environ.items() if not k.startswith("PYTEST_XDIST")},
                              "LUCYTOP_FULL_TESTS": "1"})   # every test, slow ones too, even from an xdist worker
    ids = set()
    for line in got.stdout.splitlines():
        if "::" in line and line.startswith("tests/"):
            file, _, rest = line.partition("::")
            ids.add(Path(file).stem+"::"+rest)
    if not ids:
        raise RuntimeError("pytest collected nothing:\n"+got.stdout[-2000:]+got.stderr[-2000:])
    return ids


def mcp_tools(script, profile, home, timeout=30):
    """Tool names a stdio MCP server reports (initialize, initialized, tools/list), bounded by timeout."""
    proc = subprocess.Popen([sys.executable, str(script), "--profile", profile], cwd=REPO, env=scratch_env(home),
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        def send(obj):
            proc.stdin.write(json.dumps(obj)+"\n")
            proc.stdin.flush()
        deadline = time.monotonic()+timeout

        def reply(want):
            while time.monotonic() < deadline:
                ready, _, _ = select.select([proc.stdout], [], [], max(0.0, deadline-time.monotonic()))
                if not ready:
                    break
                line = proc.stdout.readline()
                if not line:
                    break
                msg = json.loads(line)
                if msg.get("id") == want:
                    return msg
            raise TimeoutError(f"no MCP reply {want}: {proc.stderr.read() if proc.poll() is not None else ''}")
        send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "structure-guard", "version": "1"}}})
        reply(1)
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        send({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        return sorted(t["name"] for t in reply(2)["result"]["tools"])
    finally:
        proc.kill()
        proc.wait(timeout=5)
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            stream.close()


def entry_outputs(home):
    """Deterministic entry-point outputs recorded before the move and compared after it."""
    lucytop, lazy = str(REPO/"lucytop.py"), str(REPO/"lazy")
    help_text = run([sys.executable, lucytop, "--help"], home, columns=100).stdout
    route = run([sys.executable, lazy, "route", "ls"], home).stdout
    return {"help": help_text, "route_ls": route}


def normalise(text):
    return re.sub(r"[ \t]+\n", "\n", text)
