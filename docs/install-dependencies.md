# LucyTop: dependencies and downloads

Everything LucyTop needs or may fetch, why, whether it is required, where it lands, and what it costs on disk.
`./install.sh --check` (`lucytop.py --install --check`) reports each item's status on this machine: see §8.

Sizes: **measured** = `du` of an installed copy on a macOS arm64 machine (Python 3.13); **documented** = from
docs/design/37_Performance_Estimates.md (§4.3 disk, §4.4 models, §4.5 network; the doc lives on `main`, commit
1c0dc07); **unknown** = neither. Nothing here was downloaded to measure it.

Nothing LucyTop installs needs root: the installer never runs `sudo`. For apt, dnf, pacman and zypper it only prints
the line for the owner (config/data/install.yaml `sudo: true`).

## 1. Python and pip packages

**Python 3.11 or newer** is required (`requires-python = ">=3.11"`; `core/python.py` `MINIMUM`; install.sh checks
`sys.version_info >= (3,11)`). install.sh looks for python3.14, 3.13, 3.12, 3.11 and python3 on PATH, then
`/opt/homebrew/bin`, `/usr/local/bin`, then `<data folder>/tools/env/bin/python3`. If none qualifies it offers
`brew install python@3.12` (only when brew's prefix is user-writable) and then the user-space toolchain (§2, item 9).
Stdlib modules that matter: `tomllib`, `curses`, `sqlite3` (FTS5 is used; not checked on every Python build:
unverified), `fcntl`, `plistlib`, `pwd`, `ctypes`.

The installer creates a private environment `<data folder>/venv` (`paths.venv`) and runs
`python -m pip install --disable-pip-version-check -q <pyproject.toml dependencies>` into it (`install.pip_timeout`
600 s). The dependency list is read from `pyproject.toml`; `requirements.txt` carries the same list for running from
the checkout without the installer.

| Package | Pin / range (pyproject; requirements.txt) | Needed by | Required? | Installed size (measured) | Version measured |
|---|---|---|---|---|---|
| PyYAML | none; `pyyaml>=6` | every config read (`core/config.py`); install.sh bootstrap (a throwaway venv when the chosen Python lacks it) | required (`install.modules`) | 0.9 MB | 6.0.3 |
| mcp | `mcp>=1,<2` (2.x dropped the module the server runs on) | the Lucy MCP server (`lucy/mcp.py`), Lucy Claude's tools (F4, F8), `--claude-access` | required (`install.modules`); imported lazily, `lucy/panes.py has_mcp()` | 2.2 MB, plus its dependency tree (below) | 1.27.0 |
| numpy | none; none | the knowledge library: `knowledge/library.py`, `librarian.py`, `engine.py`, `dream.py` import it at load; `embed.py`, `recall.py`, `memory.py` lazily | in pyproject's dependencies; optional at runtime: without it the knowledge library, the librarian and memories are off (Lazy and recipes say so, never crash) | 32.7 MB | 2.3.0 |
| onnxruntime | none; none | the MiniLM embedder (`knowledge/embed.py`, lazy import) | in pyproject's dependencies; optional at runtime: keyword-only recall without it | 74.3 MB | 1.27.0 |
| tokenizers | none; none | MiniLM's `tokenizer.json` (`knowledge/embed.py`, lazy import) | in pyproject's dependencies; optional at runtime: keyword-only recall without it | 8.5 MB | 0.22.2 |
| sqlite-vec | `==0.1.9`; same | vector tables inside SQLite (`storage/vec.py`); M4 moves the vectors there | in pyproject's dependencies; optional at runtime: numpy searches the vectors where it can't load (some Pythons can't load SQLite extensions) | 0.16 MB | 0.1.9 |
| usearch · haystack-ai, pypdf, python-docx · nats-py | extras `ann` · `ingest` · `team` (`local` has no package) | nothing yet · nothing yet · `storage/bus.py` with `bus.backend: nats` | never installed without your yes | not measured | not measured |
| pytest | test extra, none | the test suite | development only | 3.3 MB | unknown |
| pytest-xdist | test extra, none | parallel tests (serial without it) | development, optional | 0.7 MB | unknown |
| hypothesis | test extra, `==6.173.3` (pinned exactly) | property tests | development only | 8.2 MB | 6.173.3 |

mcp's dependencies (its `Requires-Dist`): anyio, httpx, httpx-sse, jsonschema, pydantic (>=2.11,<3),
pydantic-settings, pyjwt[crypto] (pulls cryptography), python-multipart, sse-starlette, starlette, typing-extensions,
typing-inspection, uvicorn. Measured: cryptography 22.4 MB, pydantic_core 4.4 MB, pydantic 4.1 MB; the whole tree's
total: unknown (not summed).

Notes:
- sqlite-vec is pinned; no other package has an upper bound: pip takes the newest wheels at install time. Wheels for a future Python (3.14) of
  onnxruntime and tokenizers: unverified.
- `install.modules` ([yaml, mcp]) is what decides whether the private environment is "ok"; numpy, onnxruntime and
  tokenizers are reported by `--check` (§8) but a venv without them still counts as ok.
- Total of the six runtime packages plus mcp's tree: about 150 MB (derived from the measured parts, not measured as
  one number). Download: ~40–60 MB of wheels for numpy, onnxruntime and tokenizers (documented, design 37 §4.5).

## 2. System tools

| # | Tool | Required? | Used by | How it is found or offered |
|---|---|---|---|---|
| 1 | bash 3.2+ | required for install | install.sh | macOS system bash |
| 2 | tmux | required | the whole dashboard (socket `lucytop-main`) | on PATH or `paths.tmux`; else `brew install tmux` (user-writable prefix only, asks, default yes); else the user-space toolchain (tmux 3.5); else a printed system line and exit 2. No minimum version is checked in code |
| 3 | swiftc (Xcode Command Line Tools) | optional, macOS | builds `LucySensors.swift` (mic/camera/speaker in-use state; Foundation, CoreAudio, CoreMediaIO) and `LucyApps.swift` (app list; AppKit) into `<data folder>/bin` | `shutil.which("swiftc")`; missing = sensors and the app list are reduced; `xcode-select --install` is the owner's action, never run. Compile bounded by `install.swift_timeout` 300 s |
| 4 | man, mandoc | optional | the knowledge library's manuals/man indexer (`knowledge/guard.py`: `man -w`, `man <page>`, `mandoc -T utf8`) | part of macOS (/usr/bin); each call bounded by `knowledge.tool_timeout` 30 s |
| 5 | mdfind, mdls | optional, macOS | Spotlight's usage signal (`knowledge.usage.spot_files`) | part of macOS; Spotlight off for a volume: no signal from it (effect unverified) |
| 6 | brew | optional | `brew info --json=v2 --installed` (manuals indexer); the installer's `brew install tmux` / `python@3.12` offers | install.sh `brew --prefix` bounded 20 s; used only when the prefix is user-writable |
| 7 | git | optional | knowledge usage score (`git log` of recent changes, `usage.max_repos`); the checkout's version (`install.git_timeout` 5 s) | on PATH. Note: `/usr/bin/git` without the Command Line Tools is a stub |
| 8 | curl | required for downloads | install.sh's micromamba download; the installer's model download | macOS /usr/bin/curl |
| 9 | micromamba toolchain | optional | user-space python 3.12, tmux 3.5, pyyaml 6 from conda-forge when there is no Python 3.11+ or tmux and no writable brew | `install.sh --user-tools` or the offer in the install; micromamba `install.toolchain.version` 2.10.0-0 over HTTPS, sha256 pinned per platform (`install.toolchain.sha256`; empty pin = never downloaded); lands in `<data folder>/tools/`. Download and env size: unknown |
| 10 | launchctl | for the optional login service | `plane/service.py` (LaunchAgent `~/Library/LaunchAgents/<label>.plist`); Linux uses `systemctl --user` | macOS builtin; the service is offered (default yes) or left off |
| 11 | lsof | required for Connections on macOS | `jobs/connections.py`, `cli.py`, `ui/explorer.py`, `models/actions.py` | macOS builtin; Linux falls back to `ss` |
| 12 | docker | optional | the Docker pane (`jobs/metrics.py`, `ui/docker.py`) | `shutil.which("docker")` |
| 13 | tailscale | optional | Tailscale rows in Connections | `shutil.which("tailscale")`, else `tailscale_app` in config/data/connections.yaml (`/Applications/Tailscale.app/Contents/MacOS/Tailscale`) |
| 14 | leaf | optional | Lucy Control's leaf pane (`ui/leafpane.py`: `leaf --watch` on the selected row's document, `leaf <copy>` to edit it; without leaf, `less -R` to view and `$EDITOR` to edit) and the Mind window's Mind pane (`ui/mindwindow.py`: `leaf --inline plain:<width>` draws the Mermaid graph as boxes and arrows, which needs leaf 1.29+; without leaf, or when the call fails, the pane shows the Markdown) | `shutil.which("leaf")`; the 1.29 floor is not checked in code (an older leaf fails the call and falls back); package origin: unknown |
| 15 | ps, top, netstat, ifconfig, scutil, host, file, last, du, pbcopy, open | builtin macOS | read-only snapshots, copy and open | assumed present |
| 16 | venv and pip modules | required for install | `python -m venv`, `python -m pip` | part of the chosen Python (apt systems need python3-venv: printed hint) |
| 17 | Linux extras | optional | xdg-open, wl-copy/xclip, loginctl, systemctl, ss, ip, lsblk | Linux only; printed notes |

## 3. Models

Models are fetched **only by the installer after the owner's explicit yes** (default no, so `--yes` never downloads;
`--check` never downloads), or, for ollama models, **only after the owner approves a model Decision**. The librarian
never fetches anything: `knowledge/embed.py` loads only local files.

### 3.1 MiniLM (the always-on `fast` space)

| Field | Value |
|---|---|
| Source | Hugging Face `sentence-transformers/all-MiniLM-L6-v2` |
| Revision | `1110a243fdf4706b3f48f1d95db1a4f5529b4d41` (in the resolve URLs) |
| `url_model` | `https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/1110a243fdf4706b3f48f1d95db1a4f5529b4d41/onnx/model.onnx` |
| `sha256_model` | `6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452` |
| `url_tokenizer` | `https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/1110a243fdf4706b3f48f1d95db1a4f5529b4d41/tokenizer.json` |
| `sha256_tokenizer` | `be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037` |
| Size | ~90 MB model + ~0.7 MB tokenizer (documented, design 37 §4.3); a file over 1 GiB is refused (`embed.MAX_FILE`) |
| Lands | `<data folder>/models/minilm/model.onnx` and `tokenizer.json` (folder 0700, files 0600). Data folder default on macOS: `~/Library/Application Support/LucyTop/Lazy` |
| Fetch | `curl -fsSL --proto =https --proto-redir =https --connect-timeout 20 --max-time 300 -o <random .part> <url>`; sha256 checked before `os.replace`; a mismatch is not kept. At load every file is re-hashed, read without following a symlink |
| Settings | 384 dimensions, `knowledge.threads` 2, `max_tokens` 256, `embed_batch` 32, `idle_unload_s` 600 |
| Pinned in | `knowledge.models.minilm` (config/lucytop.yaml, repo-only). An empty pin = never offered, keyword-only recall |

The revision and both hashes are read from config; they were not re-checked against Hugging Face (no network).

### 3.2 nomic-embed-text (ollama; the `long` space and `knowledge.embedder: ollama`)

- Set by `knowledge.ollama_model: nomic-embed-text`. The `long` space is off by default (`knowledge.spaces.long.enabled:
  false`) and is turned on by a model Decision; `knowledge.embedder: ollama` changes a kind's vectors only through a
  re-embed Decision.
- Fetch: never by the installer or the librarian. After the owner approves a Decision, `models/servers.py` streams
  `POST /api/pull` on the loopback ollama (`models.pull_seconds` 7200 in total, `models.action_timeout` 120 per read).
  Lands in ollama's own store (`~/.ollama`), outside the data folder.
- Size: 0.3 GB weights, 768 dimensions (documented, design 37 §4.4). Tag, digest and sha256: not pinned by LucyTop.
- Runtime: `POST {base}/api/embed` on 127.0.0.1:11434 only (`knowledge.ollama_timeout` 30 s); the `long` space keeps
  it loaded (`keep_alive: -1`), builds only while idle; loads that would leave less than `models.free_mb_min` 4096 MB
  free ask the owner first.

### 3.3 Local LLMs (optional)

Any model the owner chooses in ollama, LM Studio, llama.cpp or vLLM. LucyTop ships no pinned LLM id or hash. Pulls,
loads, unloads and removals go through Decisions. Sizes (documented estimates, design 37 §4.4, Q4_K_M): 8B 4.9 GB,
14B 9 GB, 32B 19–20 GB, 70B 40–43 GB.

Model roles in config (`llm.profiles`): `lazy_classify` and `log_summary` use `claude` `haiku`; `memory_text` uses
`claude` `sonnet` with an `ollama` fallback (`allow_metered: false`); `memory_judge` `claude` with the same fallback.
`haiku` and `sonnet` are aliases handed to the `claude` CLI; nothing is downloaded for them.

### 3.4 Qwen3-Embedding (future option only)

Not in code or config. `knowledge.spaces.<name>.query_prefix` is the hook an instruction-style embedder would use.
Size, tag, dimension and sha256: unknown.

## 4. Optional external apps (none installed by LucyTop)

| App | What uses it | Detection | Version floor |
|---|---|---|---|
| Claude Code CLI (`claude`) | every AI call today (Lazy, log summary, Lucy Claude F4/F8) via `claude -p`; `--claude-access` edits `~/.claude/settings.json` and `~/.claude.json` only after a separate yes (default no; `--yes` never turns it on) | `shutil.which("claude")`; `--check` runs `claude --version` (bounded) | none in code. Installed from Anthropic, not by LucyTop |
| Ollama | the `ollama` provider, the models pane (pull/load/unload), the `long` space, the ollama embedder | `ollama` on PATH; `GET http://127.0.0.1:11434/api/tags` (1 s) | none |
| LM Studio | provider `lmstudio` | `GET http://127.0.0.1:1234/v1/models` | none |
| llama.cpp `llama-server` | provider `llamacpp` | `GET http://127.0.0.1:8080/v1/models` | none |
| vLLM | provider `vllm` | `GET http://127.0.0.1:8000/v1/models` | none |
| Codex CLI, Gemini CLI | plugin providers (unavailable until their plugin is installed) | `which codex` / `which gemini`, never run | none |
| leaf, Docker, Tailscale | §2 | `which` | none |

The models pane also probes `models.extra_ports` (empty) and listening processes named like ollama, llama-server,
LM Studio, lms or vllm, on loopback only. Provider list: config/data/llm_providers.yaml; setup: docs/llm-providers.md.

## 5. macOS permissions

Possibly prompted (derived from the code; no prompt was triggered to confirm):
- **Files and Folders**: the file map (`knowledge.roots`: `~`, /Applications, /opt/homebrew, /usr/local) and the
  settings, manuals and apps indexers walk `~/Documents`, `~/Desktop`, `~/Downloads`, iCloud Drive, preferences,
  `~/.config`, shell history and app bundles. macOS may ask once per protected folder for the process running the
  librarian (the terminal app, or the login service). A denial leaves that folder out.
- **Network and removable volumes**, when the roots reach them (unverified).
- **Background item added** notification when the collector's LaunchAgent is written (recent macOS; unverified).
- The Command Line Tools dialog: `xcode-select --install` is the owner's action; `--check` never runs the `/usr/bin/swiftc`
  stub when the tools are absent (it asks `xcode-select -p` first).

Microphone and camera: `LucySensors.swift` reads CoreAudio/CoreMediaIO "in use" properties and opens no capture
session, so no prompt is expected (not observed live). The app list is read without Accessibility or automation.

**Never requested**: Full Disk Access (the never-read list in `knowledge/guard.py` keeps out `~/Library/Mail`,
Messages, Safari, Keychains, Containers, Group Containers, Cookies, browser profiles, password managers, `~/.ssh`,
`~/.gnupg`, `~/.aws`, `~/.kube`, `~/.netrc`, `~/.claude`, `~/.docker/config.json`), root/sudo (only printed),
Screen Recording, Accessibility, Input Monitoring, Automation, Contacts, Calendar, Photos.

## 6. Network endpoints

Tests use no network (fakes; `needs_model` tests read `LUCYTOP_TEST_MODEL_DIR` and never download).
`--check` downloads nothing; its only network use is loopback GETs (§8).

| # | Host / URL | When | Why |
|---|---|---|---|
| 1 | `https://github.com/mamba-org/micromamba-releases/releases/download/2.10.0-0/micromamba-<platform>` | only with no Python 3.11+ / tmux and the owner's yes (`install.sh --user-tools`) | micromamba, sha256-pinned |
| 2 | the conda-forge channel (host chosen by micromamba, not in LucyTop's config) | same step | python 3.12, tmux 3.5, pyyaml 6 |
| 3 | PyPI (pip's default index) | venv creation and `--upgrade` when the dependencies changed; install.sh's throwaway PyYAML venv | §1 packages |
| 4 | `huggingface.co` (and its CDN, HTTPS only) | the MiniLM download, after a yes | model.onnx, tokenizer.json |
| 5 | Homebrew's hosts | only after a yes to `brew install tmux` / `python@3.12` | system packages |
| 6 | Anthropic, through the `claude` CLI (hosts decided by Claude Code) | every AI call | prompts and answers; ~3 MB (idle) to ~530 MB (heavy) upstream a day (documented, design 37 §4.5) |
| 7 | `127.0.0.1:11434` | install's provider probe and `--check`'s model probe (GET /api/tags), the models pane, ollama chat/embed/pull/show/ps/delete | Ollama |
| 8 | `127.0.0.1:1234`, `:8080`, `:8000` | probes; chat when a profile names the provider | LM Studio, llama.cpp, vLLM |
| 9 | Unix sockets: event bus, recall socket | always | local only |

Probes never use a proxy and never follow a redirect (`install.py` `_NoRedirect`, `ProxyHandler({})`). A provider base
that is not loopback is treated as metered (docs/llm-providers.md).

## 7. Disk footprint and data-folder caps

| Item | Size | Kind |
|---|---|---|
| Python packages in `<data folder>/venv` (numpy 32.7, onnxruntime 74.3, tokenizers 8.5, PyYAML 0.9, mcp 2.2 MB + tree) | ~150 MB | measured per package; total derived |
| venv base (pip, setuptools) | unknown | |
| MiniLM model + tokenizer | ~91 MB | documented |
| Swift helpers `<data folder>/bin` (with the swiftc module cache `swift-modules`) | 212 MB | measured |
| micromamba + env (optional) | unknown | |
| nomic-embed-text (in `~/.ollama`) | ~0.3 GB | documented |
| Local LLMs (in their server's store) | 4.9 GB (8B) to 43 GB (70B) | documented |

Caps (config/lucytop.yaml; design 37 §4.3):

| Store | Cap | What happens at the cap |
|---|---|---|
| `state.sqlite3` | `store.max_mb` 2048, `target_pct` 80 | `evict_order`, lowest priority first |
| `knowledge.sqlite3` | `knowledge.max_mb` 2048, `target_pct` 90 | only archived soft chunks are evicted; ~6.5 KB per chunk (documented) |
| `knowledge-vectors.npz` | **none** | ~1.5 KB per vector, rewritten whole; 300 MB at 200k vectors (documented) |
| `mind.sqlite3` (ideas) | none, a few MB | unused ideas go quiet, none is deleted |
| `world.sqlite3` (the machine as perceived) | `mind.max_mb` 256 | closed edges, weak links, old episodes pruned |
| Lazy `baseline.sqlite3`, `catalog.sqlite3` | `store.lazy_max_mb` 256 each; `lazy_days` 180, `lazy_keep` 1000 | oldest unreferenced first |
| whole data folder | `store.data_max_mb` 3072, a display ceiling (Control warns; nothing is deleted for it) | none |
| logs | none (no rotation) | none |
| models folder | none (one set of MiniLM files) | none |

The capped files add up to 2048 + 2048 + 256 + 2 × 256 = **4864 MB**, above the 3072 MB display ceiling (design 37
§4.3). Plan for about 0.45 GB at install (venv ~150 MB, MiniLM ~91 MB, Swift helpers ~212 MB) plus up to the caps.
`--check` compares the free disk of the data folder's volume with the 4864 MB.

## 8. What `./install.sh --check` reports

`./install.sh --check` finds a Python, then runs `lucytop.py --install --check`: preflight, tools, data, settings,
venv, commands, swift, service, linger, access, providers, model, and last **dependencies** (`step_dependencies`,
`--check` only). Nothing is written or downloaded; launchctl is only read (`launchctl print`, as before).

The `dependencies` line is `✓` when everything required is present, `→` naming what is missing. Below it, one line
per item with its status: `present <version>`, `present (<path>)`, `missing (...)` for a required item, or
`optional-absent (...)` with what it costs:

| Item | How it is checked | Bound |
|---|---|---|
| PyYAML, mcp, numpy, onnxruntime, tokenizers, sqlite-vec (from pyproject's dependencies) | imported, and their versions read (`importlib.metadata`), in the private environment's Python, or the running Python when there is none yet; `python -B` (no bytecode written) | `install.probe_timeout` 10 s |
| tmux, swiftc, claude | `tmux -V`, `swiftc --version`, `claude --version` (swiftc: `xcode-select -p` first when it is the /usr/bin stub) | `install.probe_timeout` each |
| man, mandoc, mdfind, mdls, git, curl, lsof, leaf, docker, tailscale | looked up on PATH (tailscale: also the app), never run | none needed |
| ollama with `knowledge.ollama_model` | one GET of the registry's ollama `/api/tags`, only when it is plain http on loopback; no proxy, no redirect; skipped cleanly when nothing answers | `install.providers.timeout` 1 s |
| MiniLM | pinned (revision and sha256 in config) and present with matching sha256 | file reads only |
| free disk | `shutil.disk_usage` of the data folder (or its nearest existing parent) against the caps of §7 | none needed |

The probes run in their own process group and are killed whole past their bound. The other steps report the private
environment, the Swift helpers, the login service, Claude Code access, the LLM providers and the knowledge model
offer as before.

Not reported (no detection exists): macOS folder-access denials, Qwen3-Embedding, brew's writability outside the
Python offer, the micromamba toolchain's version.

## Unverified

- Upstream hashes and the MiniLM revision (no network); ollama's nomic-embed-text download size and digest.
- Sizes of the micromamba toolchain and the venv base; versions of pytest and pytest-xdist.
- A minimum tmux version; leaf's package origin.
- The macOS permission prompts (derived from the code, not observed).
