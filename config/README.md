# LucyTop configuration

Edit these files to change how LucyTop behaves. Changes apply the next time a pane starts (restart LucyTop, or press the pane's restart).

| File | Controls |
|---|---|
| `lucytop.yaml` | Data folder and tmux socket, Claude search path and timeouts, Lucy Claude's name, banner, announcement and status line (`claude.lucy`), size limits, refresh intervals per job, dashboard panels and their order, layout shares, the Control window (`ui.control.prompts_share`: width share of Context & Prompts on F8; `ui.control.refresh_seconds`: how often Services & Tasks re-reads the store; `ui.control.service_seconds`: how often it asks launchctl/systemctl, besides `f` and on/off; `ui.control.lock_wait`: seconds a Control window (re)build waits for one already running), status bar, key bindings (`ui.commands`), pane persistence, the collector (`collector`: `background` login service on/off, login-service label, cadence, demand, staleness, `alive_age` heartbeat window, `start_grace`, `service_grace` (seconds readers wait on a login service that is loaded but not beating yet, before starting their own collector), `idle_ttls` (a non-service collector leaves after this many `demand_ttl` with no live viewer demand), `lock_retry` (seconds the waiting login service sleeps between lock tries), `call_timeout` (seconds LucyTop allows each launchctl/systemctl call when it ensures the collector), `interactive` (jobs that need Terminal's privacy permissions and so run in a hidden LucyTop window; empty on the machine checked), store limits), Lazy Terminal models, timeouts and context retention |
| `data/connections.yaml` | Connections view: group order, slow groups and refresh, what counts as working/idle/failing, telemetry hosts, processes and ports, screen-sharing ports, input device kinds |
| `data/lazy_route.yaml` | How Lazy tells a command from a question: filler words, question words, reply phrases, "how do I" phrases, destructive commands |
| `data/services.yaml`, `data/network.yaml`, `data/system_logs.yaml` | Service descriptions, network lookup tables, which system logs are read |
| `prompts/*.yaml` | Every prompt sent to Claude, including Lucy Claude's standing orders (`lucytop_claude.yaml`) |
| `lucy_runbook.md` | Lucy Claude's operating book: costs, keys and recipes. Loaded into its instructions at start; Lucy Claude adds recipes as it learns (`runbook_save`) |

## Personal overrides

Change a setting or prompt for yourself without editing these files: `<data folder>/settings.yaml` (keyed by file, e.g. `{"lucytop.yaml": {collector: {floor_seconds: 120}}}`) and `<data folder>/prompts/<name>.yaml` (same `$placeholders` as the repo prompt). Overrides are values only, are checked against `schema.yaml`, are versioned and can be undone, and never change the files here. Lucy Claude can change a setting with the `setting` tool, and you approve each change.

`schema.yaml` lists the editable keys with their type, range, description and whether the change applies live or on the next pane start: `collector.*` cadence and timing (`floor_seconds`, `demand_ttl`, `stale_factor`, `alive_age`, `start_grace`, `service_grace`, `idle_ttls`, `lock_retry`, `call_timeout`, `busy_timeout_ms`, `event_bytes`, `viewers`), `intervals.*`, `ui.layout.*`, `ui.control.prompts_share`, `ui.control.refresh_seconds`, `ui.control.service_seconds`, `ui.order`, `ui.rail`, `ui.center`, `lazy.timeouts.*`, `lazy.context.*`, `lazy.models.*` (model name only), `lazy.approve_delay` and `limits.*`. Never editable: `paths.*`, `claude.*`, `collector.label`, `collector.background`, `collector.metric`, `collector.interactive`, `ui.commands`, `ui.panels`, `ui.groups`, `panes.*` and the `data/` tables. A bad or unreadable `settings.yaml`, or a value of the wrong type, is ignored with a warning on stderr.

Environment variables override a few settings for one run: `LUCYTOP_SOCKET`, `LUCYTOP_COLLECTOR_LABEL` (test service label), `LAZY_MODEL`, `LAZY_CLASSIFY_MODEL`, `LAZY_CALL_TIMEOUT`, `LAZY_TIMEOUT`, `LUCY_PYTHON`.

Kept in code on purpose: Lazy's allowlist of read-only checks (`CHECKS` in `lazy_terminal.py`) and its secret-redaction rules. They are safety boundaries; a config edit should not be able to widen what Claude may run or what gets stored.
