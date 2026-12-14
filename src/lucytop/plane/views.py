"""Live views for the leaf pane (plan 36 T8; design 28 §2.3): generated Markdown under <data folder>/views/, rewritten
when the state behind it changes, on bus events only (never on a timer, never a model call):
  console-config.md          config in motion: the newest settings, prompt, spec and draft changes
  console-plans/<name>.md    plan progress for each of Luke's plans: the checklist plus a Mermaid flowchart coloured by
                             step state (from plan.handoff / plan.result), and the handoffs held for Lucy (F12 pause)
  console-system.md          system diagrams: the task queue, bus publishers -> topics, the AI wiring (profile -> provider)
  console-mind.md            the state of mind: links to plan 29's views/mind.md and views/thoughts.md
Every name starts with console- so plan 29's own views in the same folder (mind.md, thoughts.md, written by the
librarian's mind loop) are linked, never written here (final review I-2). Each is written masked and owner-only
(ui.sources.write_view). Held handoffs are shown here, never delivered: Lucy's watcher (plane.handoff.watch) is their one delivery path.
subscribe() runs on a daemon thread of the console's process (start()); nothing here runs on a curses thread."""
import json
import threading
import time

import lucytop.core.config as lucy_config
import lucytop.plane.handoff as lucy_handoff
import lucytop.plane.store as lucy_store

TOPICS = {   # view -> the bus topics that rewrite it
    "plans": ("plan.handoff", "plan.result", "pause.on", "pause.off"),
    "config": ("settings.changed", "summary.spec", "draft.*"),
    "system": ("task.*", "llm.call", "pause.on", "pause.off", "chain.saved", "settings.changed"),
    "mind": ("mind.*", "thoughts.*", "episode.ended"),
}
COLOURS = {"waiting": "#555555", "handed": "#1565c0", "running": "#ef6c00", "done": "#2e7d32", "failed": "#c62828"}
RECENT = 20   # rows a view lists (changes, events)


def folder():
    return lucy_config.data_dir()/"views"


def _label(text):
    return " ".join(str(text).replace('"', "'").replace("`", "'").split())[:60]


def _write(name, text):
    import lucytop.ui.sources as sources
    if not name.startswith(PREFIX) or name in LINKED:
        raise ValueError(f"views writes only {PREFIX}* files, never {name}")
    path = folder()/name
    folder().mkdir(mode=0o700, parents=True, exist_ok=True)
    return sources.write_view(path, text)


def plan_text(name, db):
    """Plan progress: the checklist with each step's state, a Mermaid flowchart coloured by state, and held handoffs."""
    steps = lucy_handoff.steps(name, db)
    lines = [f"# Plan {name}", "", f"_live view, rewritten on plan.handoff / plan.result; {time.strftime('%H:%M:%S')}_", ""]
    lines += [f"- [{'x' if s['state'] == 'done' else ' '}] {s['step']}. {s['text']} — {s['state']}" for s in steps] or ["(no checklist steps)"]
    lines += ["", "```mermaid", "flowchart TD"]
    lines += [f'  s{s["step"]}["{s["step"]}. {_label(s["text"])}"]:::{s["state"]}' for s in steps]
    lines += [f"  s{a['step']} --> s{b['step']}" for a, b in zip(steps, steps[1:])]
    lines += [f"  classDef {state} fill:{colour},color:#fff" for state, colour in COLOURS.items()]
    lines += ["```"]
    held = [h for h in lucy_handoff.pending(db) if h["payload"].get("plan") == name]
    if held:
        import lucytop.plane.pause as lucy_pause
        paused = lucy_pause.blocks(db, "handoff")
        lines += ["", f"{len(held)} handoff(s) held for Lucy" + (" — paused (F12)" if paused else " — waiting until she is idle")]
        lines += [f"- #{h['id']} step {h['payload'].get('step') or '-'}: {h['payload'].get('what', '')}" for h in held]
    return "\n".join(lines)+"\n"


def _events(db, patterns, limit=RECENT):
    clauses = " OR ".join("topic GLOB ?" for _ in patterns)
    return db.execute(f"SELECT id, at, topic, source, payload FROM events WHERE {clauses} ORDER BY id DESC LIMIT ?",
                      (*patterns, limit)).fetchall()


def config_text(db):
    """Config in motion: the newest setting, prompt, spec and draft changes (as published, masked)."""
    lines = ["# Config in motion", "", "_live view, rewritten on settings.changed / summary.spec / draft.*_", ""]
    rows = _events(db, TOPICS["config"])
    for i, at, topic, source, payload in rows:
        try:
            got = json.loads(payload or "{}")
        except ValueError:
            got = {}
        what = got.get("key") or got.get("target") or got.get("name") or got.get("draft") or ""
        value = f" = {got['value']}" if "value" in got else ""
        lines.append(f"- {time.strftime('%m-%d %H:%M:%S', time.localtime(at))} {topic} {what}{value} ({source})")
    return "\n".join(lines if rows else lines+["No changes yet."])+"\n"


def system_text(db):
    """System diagrams: the task queue, bus publishers -> topics, and the AI wiring (profile -> provider/model)."""
    lines = ["# System", "", "## Task queue", ""]
    tasks = db.execute("SELECT id, name, state, created FROM tasks WHERE state IN ('queued','running','waiting') "
                       "ORDER BY created LIMIT ?", (RECENT,)).fetchall()
    lines += [f"- {state}: {name} ({i})" for i, name, state, _ in tasks] or ["Nothing queued or running."]
    lines += ["", "## Bus: publishers → topics (newest events)", "", "```mermaid", "flowchart LR"]
    pairs = db.execute("SELECT DISTINCT source, topic FROM (SELECT source, topic FROM events ORDER BY id DESC LIMIT 500)").fetchall()
    for source, topic in pairs:
        lines.append(f'  p_{_node(source)}["{_label(source)}"] --> t_{_node(topic)}["{_label(topic)}"]')
    lines += ["```", "", "## AI wiring", "", "```mermaid", "flowchart LR"]
    for name, profile in (lucy_config.get("llm.profiles") or {}).items():
        profile = profile if isinstance(profile, dict) else {}
        target = f"{profile.get('provider', '?')}/{profile.get('model') or 'default'}"
        lines.append(f'  r_{_node(name)}["{_label(name)}"] --> m_{_node(target)}["{_label(target)}"]')
    lines += ["```"]
    return "\n".join(lines)+"\n"


def _node(text):
    return "".join(ch if ch.isalnum() else "_" for ch in str(text))[:40] or "_"


PREFIX = "console-"            # every file this module writes; plan 29 owns the rest of views/
LINKED = ("mind.md", "thoughts.md")   # plan 29's views (knowledge/mind.py write_view): linked, never written here


def doc(view, plan=None):
    """The file a view is written to (no I/O): what a section's row gives the leaf pane (seam 5 I-3). Readers: Settings
    rows and Activity's Config row (config), Running's System row (system), Knowledge's Mind row (mind), Plans' rows
    for Luke's plans (plans)."""
    if view == "plans":
        return folder()/f"{PREFIX}plans"/f"{plan}.md"
    if view not in TOPICS:
        raise ValueError(f"unknown view {view!r}")
    return folder()/f"{PREFIX}{view}.md"


def mind_text():
    """The state of mind: plan 29's views/mind.md (the graph) and views/thoughts.md (the stream), linked."""
    lines = ["# State of mind", "", "_linked, not copied: the librarian's mind loop writes these (plan 29)_", ""]
    for name in LINKED:
        path = folder()/name
        lines.append(f"- [{name}]({path.as_uri()})" + ("" if path.is_file() else " — not written yet (the librarian writes it)"))
    return "\n".join(lines)+"\n"


def write_plans(db, only=None):
    out = []
    for name in lucy_handoff.plans():
        if only is not None and name != only:
            continue
        try:
            out.append(_write(f"{PREFIX}plans/{name}.md", plan_text(name, db)))
        except (ValueError, OSError):
            continue
    return out


def write(view, db, event=None):
    """Rewrite one view (for plans: the event's plan, or every plan on a pause change). Returns the paths written."""
    if view == "plans":
        payload = (event or {}).get("payload") if isinstance((event or {}).get("payload"), dict) else {}
        only = payload.get("plan") if (event or {}).get("topic") in ("plan.handoff", "plan.result") else None
        return write_plans(db, only)
    if view == "config":
        return [_write(f"{PREFIX}config.md", config_text(db))]
    if view == "system":
        return [_write(f"{PREFIX}system.md", system_text(db))]
    if view == "mind":
        return [_write(f"{PREFIX}mind.md", mind_text())]
    raise ValueError(f"unknown view {view!r}")


def _matches(topic, patterns):
    import fnmatch
    return any(fnmatch.fnmatchcase(str(topic), p) for p in patterns)


def rewrite(event):
    """Rewrite the views an event touches. Returns the paths written."""
    out = []
    with lucy_store.connect() as db:
        for view, patterns in TOPICS.items():
            if _matches(event.get("topic"), patterns):
                try:
                    out += write(view, db, event)
                except Exception:
                    continue
    return out


def write_all():
    out = []
    with lucy_store.connect() as db:
        for view in TOPICS:
            try:
                out += write(view, db)
            except Exception:
                continue
    return out


def subscribe(stop, subscribe=None, initial=True):
    """Write every view once, then rewrite on each matching bus event until stop is set (the bus's own polling
    fallback when no server answers; never a timer here)."""
    import lucytop.plane.bus as lucy_bus
    subscribe = subscribe or lucy_bus.subscribe
    if initial:
        try:
            write_all()
        except Exception:
            pass
    patterns = sorted({p for topics in TOPICS.values() for p in topics})
    for event in subscribe(patterns, stop=stop):
        if stop.is_set():
            break
        try:
            rewrite(event)
        except Exception:
            continue


def start(stop):
    """subscribe() on a daemon thread; returns the thread."""
    thread = threading.Thread(target=subscribe, args=(stop,), name="lucytop-views", daemon=True)
    thread.start()
    return thread
