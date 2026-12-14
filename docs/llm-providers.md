# LLM providers in LucyTop

LucyTop works without any model: the Dashboard, Connections, Rail, Logs (raw stream), Lucy Control and the collector need none. Models power the AI parts: Lazy Terminal's answers, the Logs summary, Lazy's optimizer and the two Lucy Claude panes.

**Today every model call goes through the `claude` CLI (Claude Code).** Other providers (Codex, Gemini, Ollama, local OpenAI-compatible servers) become usable when the Stage 3 gateway ships (`docs/design/19_Plan_Stage3_Bus_Journal_Gateway.md`, gateway core and the `claude` adapter; plan 20, the `codex`, `gemini`, `ollama` and OpenAI-compatible adapters). Installing one now does no harm; nothing switches until then.

## How LucyTop uses models (roles)

| Role | What it does | Today | After Stage 3 |
|---|---|---|---|
| Lazy planner / checker (`lazy_answer`) | Lazy Terminal's PLAN → CHECK → FINDING → NOTE / COMMAND / ASK stages; tools disabled, only allowlisted read-only checks, you approve every command | `claude -p` | any provider, through a profile |
| Lazy classifier (`lazy_classify`) | decides whether an unclear line is a command or a request | `claude -p` (haiku) | any provider |
| Log summary (`log_summary`) | the Logs pane (F7) Live summary | `claude -p` | any provider |
| Optimizer (`optimize`) | `lazy optimize`: improves Lazy's guidance from its catalog | `claude -p` | any provider |
| Lucy Claude panes (F4, F8 right column) | interactive Claude Code with LucyTop's MCP tools | Claude Code | stays Claude Code in plan 19; a provider switch for this role comes with plan 20 |
| Plain Claude Code access (`--claude-access on`) | your own Claude Code sessions read LucyTop's state (brief, summary, changes) | Claude Code | unchanged |

Lazy Terminal and the log summary send masked text: secrets are redacted (`lucy_secrets`) before it is sent, and the gateway will cap each payload by its profile's byte limits. The Lucy Claude panes are interactive Claude Code sessions: what Claude Code reads there (files, command output) goes to Anthropic as Claude Code sends it, unmasked by LucyTop.

## What the installer detects

`./install.sh` (or `python3 lucytop.py --install`) detects, read-only, and records in `<data folder>/install.json`:

- the `claude`, `codex` and `gemini` CLIs on PATH (looked up, never run);
- Ollama: the `ollama` CLI, or a server answering `GET http://127.0.0.1:11434/api/tags`;
- OpenAI-compatible local servers answering `GET /v1/models`: LM Studio (`:1234`), llama.cpp server (`:8080`), vLLM (`:8000`).

Each probe is one GET with a 1 s timeout (`install.providers.timeout`), all of them bounded together (`install.providers.total_seconds`); no prompt, no credential and no request body is ever sent. The endpoints are data in `config/data/llm_providers.yaml`, so a server on another port is one line there. The install prints, per provider found, what it enables now and after Stage 3.

## Setting up each provider

### Claude Code (works today)

Install Claude Code (`npm install -g @anthropic-ai/claude-code`, or the installer from Anthropic), run `claude` once and sign in. LucyTop looks for it in `claude.search_paths` (`~/.local/bin`) and then on PATH. `lazy doctor` shows whether it was found. Optional: `python3 lucytop.py --claude-access on` gives your own Claude Code sessions read-only access to LucyTop's state; the installer offers it with default no, and `--yes` never turns it on.

### Codex CLI (Stage 3)

Install the Codex CLI (`npm install -g @openai/codex`, or Homebrew `brew install codex`) and sign in with `codex login` (ChatGPT account or an API key in `OPENAI_API_KEY`, kept by Codex itself; LucyTop never stores it).

### Gemini CLI (Stage 3)

Install the Gemini CLI (`npm install -g @google/gemini-cli`, or `brew install gemini-cli`) and run `gemini` once to sign in with a Google account, or set `GEMINI_API_KEY` in your shell (kept by Gemini CLI, not by LucyTop).

### Ollama (Stage 3; local)

Install Ollama (`brew install ollama` on macOS; the Linux install from ollama.com, which itself needs admin rights for a system service — or run `ollama serve` as your user). Pull a model: `ollama pull llama3.1` (or any model you prefer), and keep `ollama serve` running. It listens on `127.0.0.1:11434`.

### LM Studio, llama.cpp server, vLLM (Stage 3; local OpenAI-compatible)

- **LM Studio:** load a model, open the Developer tab and start the server (`:1234`), or `lms server start`.
- **llama.cpp:** `llama-server -m <model.gguf> --port 8080`.
- **vLLM:** `vllm serve <model> --port 8000`.

All three answer `GET /v1/models`, which is how they are detected and how the OpenAI-compatible adapter will list models.

## Pointing a role at a provider (after Stage 3)

Plan 19 adds `llm.profiles` to `config/lucytop.yaml`. A profile names a role, a provider, a model, fallbacks, required capabilities, a timeout and byte caps. `role` and `needs` are fixed (in code's `DENIED` list); provider, model, fallbacks, timeout and caps are editable in F8 (AI Wiring: roles → profiles → provider and model) or as a personal setting. The shipped defaults keep Claude:

```yaml
llm:
  profiles:
    lazy_answer:   {role: stateless, provider: claude, model: null,  fallbacks: [], needs: [], timeout: 120, max_in_bytes: 589824,  max_out_bytes: 65536}
    lazy_classify: {role: stateless, provider: claude, model: haiku, fallbacks: [], needs: [], timeout: 20,  max_in_bytes: 262144,  max_out_bytes: 1024}
    log_summary:   {role: task,      provider: claude, model: null,  fallbacks: [], needs: [], timeout: 120, max_in_bytes: 65536,   max_out_bytes: 65536}
    optimize:      {role: task,      provider: claude, model: null,  fallbacks: [], needs: [], timeout: 180, max_in_bytes: 4194304, max_out_bytes: 262144}
```

Plan 20 makes `provider` and each fallback a registry `id` from `config/data/llm_providers.yaml` (`claude`, `codex`, `gemini`, `ollama`, `lmstudio`, `llamacpp`, `vllm`). `ollama` and the OpenAI-compatible servers (`lmstudio`, `llamacpp`, `vllm`) work now over HTTP (no credential is ever sent; a server that asks for one shows "needs auth — not supported"); `codex` and `gemini` stay "plugin not installed" until their plugins ship. Every shipped profile still uses `claude`.

**Metered rule:** each registry entry has a `billing` (`subscription`, `local`, `metered`, `unknown`). The gateway only makes it stricter: `ANTHROPIC_API_KEY` (claude) or `OPENAI_API_KEY` (OpenAI-compatible servers) in the environment, or a server off this machine, makes it `metered`, and `unknown` counts as metered. A fallback never moves to a metered provider from one that isn't unless that fallback says so: `fallbacks: [{provider: claude, model: haiku, allow_metered: true}]`; otherwise the call is refused with "fallback claude is metered; the profile must allow_metered".

Examples of what you can set (codex and gemini once their plugins are installed):

```yaml
# Codex answers Lazy, Claude as the fallback
lazy_answer:   {provider: codex, model: null, fallbacks: ["claude"]}
# Gemini summarises logs
log_summary:   {provider: gemini, model: gemini-2.5-flash, fallbacks: ["claude"]}
# A local model classifies lines: nothing leaves the machine
lazy_classify: {provider: ollama, model: "llama3.1", fallbacks: []}
# An OpenAI-compatible local server (LM Studio, llama.cpp, vLLM) for the optimizer
optimize:      {provider: lmstudio, model: "qwen2.5-coder", fallbacks: ["claude"]}
```

When a provider is missing or lacks a capability a profile needs, the gateway tries the fallbacks in order; with none left, Lazy and Logs show "unavailable — <reason>", as they do today without `claude`.

## Privacy

- **Local models keep the data on this machine** (Ollama, LM Studio, llama.cpp, vLLM on `127.0.0.1`).
- **Cloud providers** (Claude, Codex, Gemini): Lazy's and the log summary's requests are masked (LucyTop redacts secrets before sending) and the model never runs anything itself (Lazy's checks are an allowlist in code; commands run only when you press Enter). The Lucy Claude panes are Claude Code itself and are not masked by LucyTop.
- Credentials stay with each provider's own CLI or your environment; LucyTop never reads, stores or sends them, and the installer's detection sends none.
