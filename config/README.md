# LucyTop configuration

Edit these files to change how LucyTop behaves. Changes apply the next time a pane starts (restart LucyTop, or press the pane's restart).

| File | Controls |
|---|---|
| `lucytop.yaml` | Data folder and tmux socket, Claude search path and timeouts, Lucy Claude's name, banner, announcement and status line (`claude.lucy`), size limits, refresh intervals per job, dashboard panels and their order, layout shares, status bar, key bindings (`ui.commands`), pane persistence, the collector (`collector`: `background` login service on/off, login-service label, cadence, demand, staleness, `alive_age` heartbeat window, `start_grace`, `lock_retry` (seconds the waiting login service sleeps between lock tries), `call_timeout` (seconds LucyTop allows each launchctl/systemctl call when it ensures the collector), `interactive` (jobs that need Terminal's privacy permissions and so run in a hidden LucyTop window; empty on the machine checked), store limits), Lazy Terminal models, timeouts and context retention |
| `data/connections.yaml` | Connections view: group order, slow groups and refresh, what counts as working/idle/failing, telemetry hosts, processes and ports, screen-sharing ports, input device kinds |
| `data/lazy_route.yaml` | How Lazy tells a command from a question: filler words, question words, reply phrases, "how do I" phrases, destructive commands |
| `data/services.yaml`, `data/network.yaml`, `data/system_logs.yaml` | Service descriptions, network lookup tables, which system logs are read |
| `prompts/*.yaml` | Every prompt sent to Claude, including Lucy Claude's standing orders (`lucytop_claude.yaml`) |
| `lucy_runbook.md` | Lucy Claude's operating book: costs, keys and recipes. Loaded into its instructions at start; Lucy Claude adds recipes as it learns (`runbook_save`) |

Environment variables override a few settings for one run: `LUCYTOP_SOCKET`, `LUCYTOP_COLLECTOR_LABEL` (test service label), `LAZY_MODEL`, `LAZY_CLASSIFY_MODEL`, `LAZY_CALL_TIMEOUT`, `LAZY_TIMEOUT`, `LUCY_PYTHON`.

Kept in code on purpose: Lazy's allowlist of read-only checks (`CHECKS` in `lazy_terminal.py`) and its secret-redaction rules. They are safety boundaries; a config edit should not be able to widen what Claude may run or what gets stored.
