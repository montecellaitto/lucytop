"""Section 1, Running (design 28 §2.2): every background process LucyTop runs, under a header with LucyTop's own CPU,
memory and store size and the ⏸ PAUSED banner: collector, librarian, task runner and each task, event bus, journal,
model servers, then the Summary, Store, Claude Code access, Install and Pause rows, then the Services rows (B16: the
third-party launchd agents and daemons, found by their plists; O starts, X stops, E restarts the selected one, each behind
⚠ after a live re-check; a system daemon's sudo line goes to Lazy; the never-touch list is refused before the ⚠). The rows are today's Services &
Tasks rows (ui/control.py renderers); row keys follow the grammar: ! (run) runs (rebuild, prune, compact, upgrade, a task
now), o turns on/off, Enter opens a view (Event bus: the live bus feed in the leaf pane, / filters topics, Space
holds, Enter shows an event's JSON); each destructive one behind ⚠."""
import subprocess
import time

import lucytop.core.config as lucy_config
import lucytop.core.install as lucy_install
import lucytop.core.text as lucy_layout
import lucytop.plane.access as lucy_access
import lucytop.ui.control as control
import lucytop.ui.services as lucy_services
import lucytop.ui.sources as sources

def own_usage():
    """LucyTop's own processes (command line naming this checkout or lucytop): summed CPU %, resident bytes, count."""
    root = str(lucy_config.ROOT)
    try:
        out = subprocess.run(["ps", "-Ao", "pid=,pcpu=,rss=,command="], capture_output=True, text=True, timeout=float(lucy_config.get("collector.call_timeout")),
                             stdin=subprocess.DEVNULL).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        return {"error": str(exc) or type(exc).__name__}
    cpu = rss = procs = 0
    for line in out.splitlines():
        parts = line.split(None, 3)
        if len(parts) < 4:
            continue
        if root in parts[3] or "lucytop" in parts[3].lower():
            try:
                cpu, rss, procs = cpu+float(parts[1]), rss+int(parts[2])*1024, procs+1
            except ValueError:
                continue
    return {"cpu": cpu, "rss": rss, "procs": procs}


class Running(sources.Base):
    name, index = "Running", 1
    verbs = ('open', 'run', 'toggle')   # the verbs its rows act on: the console's footer hints (a click runs the key)

    def __init__(self):
        super().__init__()
        self.loaded, self.check_due, self.extra = None, 0.0, {}

    def read(self):
        now = time.monotonic()
        timed = now >= self.check_due   # launchctl, the store budget and ~/.claude.json on ui.control.service_seconds
        services = control.load_services(None if timed or self.loaded is None else self.loaded)
        self.loaded = services["status"].get("loaded")
        if timed:
            self.check_due = now+float(lucy_config.get("ui.control.service_seconds"))
        self.extra.update(control.load_rows(timed))
        if timed or "services" not in self.extra:   # launchctl list (bounded) with the other launchctl checks
            try:
                self.extra["services"] = lucy_services.control_entries()
            except Exception as exc:
                self.extra["services"] = {"error": lucy_layout.fit(f"{type(exc).__name__}: {exc}", 200)}
        return {"services": services, "extra": dict(self.extra), "knowledge": sources.knowledge_data(),
                "models": sources.models_gpu(), "own": own_usage()}

    # ---- rendering
    def blocks(self, data, w):
        """[(row key or None, [lines])] in display order; None blocks are not selectable."""
        s, extra = data["services"], data["extra"]
        svc = control.services_lines(s["status"], s["readings"], s["watched"], w-2, s["jobs"], s["metric"], s["floor"])
        m = control.manage_lines(extra, w-2)
        run = control.running_lines(extra, w-2)
        know = dict(sources.knowledge_lines(data.get("knowledge") or {}, w-2))
        model_line = control.models_line({"models": data.get("models")}, w-2)
        out = [("collector", svc[:2]), ("librarian", know.get("librarian") or [])]
        out += [(key, [line]) for key, line in run if key != "pause"]
        out += [("bus", [control.bus_line(extra, w-2)]),
                ("system", [lucy_layout.fit("System     diagrams: task queue, bus publishers → topics, AI wiring (live) · Enter opens", w-2)]),
                ("journal", [control.journal_line(extra, w-2)]),
                ("models", [lucy_layout.fit(model_line, w-2)]), ("summary", m[:1]), ("store", m[1:-1]),
                ("compact", [lucy_layout.fit("           compact the store file (VACUUM) · g", w-2)]),
                ("access", m[-1:]), ("install", [control.install_line(extra, w-2)])]
        out += [(key, [line]) for key, line in run if key == "pause"]
        out += self.service_blocks(extra.get("services"), w)
        out.append((None, svc[2:]))   # the collector's jobs: cadence, last collected
        return out

    @staticmethod
    def service_blocks(got, w):
        """B16: one row per third-party launchd agent or daemon (key svc|<domain>|<label>), under a heading."""
        hint = lucy_services.Panel.hint()
        if got is None:
            return [(None, [lucy_layout.fit("Services   reading launchctl…", w-2)])]
        if isinstance(got, dict):
            return [(None, [lucy_layout.fit(f"Services   unavailable: {got.get('error')}", w-2)])]
        out = [(None, [lucy_layout.fit(f"Services   third-party launchd agents and daemons · {hint}", w-2)])]
        for e in got:
            what = "daemon (sudo, in Lazy)" if e.domain == "system" else "agent"
            never = " · ⊘ never touched" if lucy_services.untouchable(e.label) else ""
            pid = f" pid {e.pid}" if e.pid else ""
            out.append((f"svc|{e.domain}|{e.label}", [lucy_layout.fit(f"  {e.label}  {e.state}{pid} · {what} · {e.domain}{never}", w-2)]))
        return out

    def service(self, key):
        """The Entry a svc|<domain>|<label> row key names, from what was last read (None: not a service row)."""
        got = ((self.data or {}).get("extra") or {}).get("services")
        if not isinstance(key, str) or not key.startswith("svc|") or not isinstance(got, list):
            return None
        _, domain, label = key.split("|", 2)
        return next((e for e in got if e.domain == domain and e.label == label), None)

    def refusal(self, verb, key):
        """Service control refused before its ⚠: not a service row, the never-touch list, a state it cannot act on."""
        if verb not in lucy_services.SERVICE_VERBS:
            return None
        e = self.service(key)
        if e is None:
            return "O, X and K act on a Services row (third-party launchd agents and daemons, below)"
        return lucy_services.refusal(e.label, e.domain, lucy_services.SERVICE_VERBS[verb], e.state)

    def _service_job(self, e, action):
        """After the ⚠ y: ui/services.py act() (live re-check, then the launchctl line or the sudo line to Lazy)."""
        got = lucy_services.act(e.label, e.domain, action, e.state, "control")
        return got.text

    def doc(self, key):
        if key == "system":   # the live system diagrams (plane/views.py)
            import lucytop.plane.views as lucy_views
            return lucy_views.doc("system")
        return super().doc(key)

    def rows(self, data):
        return [] if data is None else [key for key, _ in self.blocks(data, 80) if key is not None]

    def header(self, data, w):
        own, size = data.get("own") or {}, data["extra"].get("size")
        store = control.size_text(size) if isinstance(size, (int, float)) else "not created yet" if size is None else "checking…"
        if "error" in own:
            usage = f"unavailable: {own['error']}"
        else:
            usage = f"CPU {own.get('cpu', 0):.1f}% · mem {control.mb_text(own.get('rss', 0))} · {own.get('procs', 0)} processes"
        return lucy_layout.fit(f"LucyTop    {usage} · store {store}", w)

    def lines(self, data, w, sel):
        if data is None:
            return [("loading…", "dim")]
        out = [(self.header(data, w), "head")]
        paused = (data["extra"].get("running") or {}).get("paused")
        if paused:
            since = time.strftime("%H:%M:%S", time.localtime(paused["at"])) if paused.get("at") else "?"
            out.append((lucy_layout.fit(f"⏸ PAUSED since {since} by {paused.get('by')}: tasks, handoffs and approved actions wait · F12 resumes", w), "bad"))
        for key, group in self.blocks(data, w):
            for i, line in enumerate(group):
                out.append(sources.pick(line, key == sel and key is not None and i == 0, w) if key is not None else (line, "dim"))
        return out

    # ---- acts
    def work(self, fn, *args):
        """An act's job: after it the next load re-checks launchctl and the store budget."""
        def job():
            self.check_due = 0.0
            return fn(*args)
        return job

    def ask(self, text, fn, *args):
        return self.confirm(text, self.work(fn, *args))

    def step(self, verb, key, value=None):
        extra = (self.data or {}).get("extra") or {}
        running = extra.get("running") or {}
        task = next((t for t in running.get("tasks") or () if f"task:{t['name']}" == key), None)
        if verb in lucy_services.SERVICE_VERBS:
            why = self.refusal(verb, key)
            if why:
                return self.refuse(why.removeprefix("⊘ "))
            e, action = self.service(key), lucy_services.SERVICE_VERBS[verb]
            return self.confirm(lucy_services.question(e, action), self.work(self._service_job, e, action))
        if verb == "run":
            if key == "summary":
                return self.ask("Rebuild the state summary now?", control._rebuild)
            if key == "store":
                return self.ask("Run the retention pass now? (thin old history, fold metrics, evict over the size budget)", control._prune)
            if key == "compact":
                return self.ask("Compact the store now? (VACUUM, may take a while)", control._compact)
            if key == "install":
                got = extra.get("install")
                if not got or "error" in got or not got.get("installed"):
                    return self.refuse("still loading…" if got is None else "LucyTop is not installed from this checkout: run ./install.sh")
                return self.ask("Upgrade LucyTop now? (refresh the environment, rebuild changed Swift helpers, restart the collector)",
                                lucy_install.quiet_upgrade)
            if task is not None:
                return self.ask(f"Run task {task['name']} now? (within its daily budget)", control._run_task, task["name"])
            return self.refuse(f"{control.run_key()} runs on Summary (rebuild), Store (prune), compact, Install (upgrade) and a task (run now)")
        if verb == "toggle":
            return self.toggle(key, extra, running, task)
        if verb == "open":
            if key == "bus":   # the live bus feed (the Mind window's Bus pane) in the leaf pane, not a snapshot
                import lucytop.ui.leafpane as lucy_leafpane
                import lucytop.ui.mindwindow as lucy_mindwindow
                return sources.done(lucy_leafpane.Live(lucy_mindwindow.command("bus"), "the event bus feed"))
            if key == "journal":
                return self.show(key, control.journal_view)
            if key == "librarian":
                return self.show(key, lambda: sources.knowledge_view(key))
            if key == "models":
                return sources.done("4 opens Models·GPU")
            if key == "system":
                return sources.done(self.doc(key))
            return sources.done("Enter opens Journal, Event bus and Librarian")
        return None

    def toggle(self, key, extra, running, task):
        if key == "collector":
            status = ((self.data or {}).get("services") or {}).get("status")
            if status is None:
                return sources.done("still loading…")
            if status.get("installed") and not status.get("disabled"):
                return self.ask("Turn the collector off?", control._turn_off)
            return self.ask("Turn the collector on? (install its login service)", control._turn_on)
        if key == "access":
            status = extra.get("access")
            if status is None or "error" in status:
                return sources.done("still loading…" if status is None else "the Claude Code access state is unavailable")
            on = bool(status.get("server") and status.get("hook"))
            return self.ask(f"Turn {'off' if on else 'on'} read-only LucyTop access for Claude Code?", lucy_access.off if on else lucy_access.on)
        if key == "journal":
            got = extra.get("journal")
            if got is None or "error" in got:
                return sources.done("still loading…" if got is None else "the journal state is unavailable")
            on = bool(got["enabled"])
            return self.ask(f"{'Stop' if on else 'Start'} recording the journal?", control._set_journal, not on)
        if key == "runner":
            if not running or "error" in running:
                return sources.done("still loading…" if not running else "the task runner state is unavailable")
            on = bool(running["enabled"])
            return self.ask(f"Turn the task runner {'off' if on else 'on'}?", control._set_runner, not on)
        if task is not None:
            return self.ask(f"Turn {'off' if task['enabled'] else 'on'} task {task['name']}?", control._set_task, task["name"], not task["enabled"])
        if key == "pause":
            paused = running.get("paused") if running and "error" not in running else None
            what = "Resume background work?" if paused else "Pause background work? (tasks, handoffs and approved actions wait)"
            return self.ask(what, control._toggle_pause)
        if key == "librarian":
            return self.ask(sources.librarian_question((self.data or {}).get("knowledge") or {}), sources.set_librarian,
                            sources.librarian_on((self.data or {}).get("knowledge") or {}))
        return sources.done("o acts on Collector, Librarian, Claude Code access, Journal, Task runner, a task and Pause")


SECTION = Running()
