"""Section 6, Knowledge (design 28 §2.2): plan 29's Librarian, indexer, Mind and Thoughts rows (control.knowledge_lines),
Memories (active and pinned counts; Enter lists them) with one row per open "remember this?" ask (its id, ask:…), then the Mind window
row (Track K), which is where the Mind window opens from (owner ruling: Knowledge only, no Home tile).
Stage 4b (plan 35): under Mind its ideas open, reflections and labels today against their caps, the anticipation hit
rate and the norms count; a Norms row (Enter lists them); a Signals row (plan 46 T4e: signals off target and the two
read-only measures, the voices' agreement rate and confidence calibration); the embedding spaces (fast always on; long off until an
approved `model` Decision turns it on, never toggled here) and one route row per kind (= sets knowledge.route.<kind>
through lucy_settings; the librarian then files the `model` Decision that re-embeds the kind).
Keys as plan 29's Control rows had them, in the R grammar: o turns the librarian on/off (⚠), ! (run) re-checks every indexer
(Librarian row) or one (an indexer row) behind ⚠, refused while the librarian is not running; x dismisses an ask (⚠).
Plan 35 T14: the Initialize row (the first baseline: done, the run in hand from the cursor, the MiniLM consent Decision)
and one row per initialization recipe (its state from the cursor); ! (run) runs init.all (Initialize) or the recipe behind ⚠,
refused while the librarian is not running; Enter shows the recipe.
Automatic memories (owner: "make small memories or highly unique memories automatic"): the New automatic memories row
(the last memory.auto.recent_hours, at most memory.auto.recent_rows) and one row per memory under it (auto:<id>), the
undo: F forgets it (⚠, erased everywhere), p pins it; Enter shows it.
Plan 35 T12: the Self-modification row (enabled or frozen, the trial in progress with its numbers, the last promotion,
discard or rollback), one row per self-modified name (its newest version) and per recent checkpoint. o freezes or
unfreezes, Enter shows the versions with their diffs in the leaf, r reverts the selected name's newest version, c
restores the selected checkpoint; each asks its ⚠ first (Control is an owner door, by "control"; a voice's
dashboard_confirm never answers a self-modification question)."""
import time

import lucytop.core.keys as lucy_keys
import lucytop.core.text as lucy_layout
import lucytop.ui.control as control
import lucytop.ui.sources as sources

MIND_WINDOW = "mind-window"
AUTO = "auto"   # the New automatic memories row; auto:<memory id> per memory under it
INIT = "init"   # the Initialize row; init:<recipe> per recipe (plan 35 T14)
SELFMOD, SM_NAME, SM_CP = "selfmod", "selfmod:", "selfmod-cp:"   # the Self-modification row, a name's row, a checkpoint's



def _key(verb):
    """The key Lucy Control binds to verb (the one key grammar), for the hints."""
    return lucy_keys.key_for("control", verb) or "?"

class Knowledge(sources.Base):
    name, index = "Knowledge", 6
    verbs = ('open', 'toggle', 'run', 'set', 'pin', 'forget', 'reject', 'revert', 'restore')   # the verbs its rows act on: the console's footer hints (a click runs the key)

    def read(self):
        return {**sources.knowledge_data(), "memories": sources._alone(sources.memories_data), "window": sources.mind_window(),
                "extra": sources._alone(sources.mind_extra), "spaces": sources._alone(sources.spaces_data), "init": sources._alone(sources.init_data), "now": time.time(), "auto": sources._alone(auto_data),
                "selfmod": sources._alone(control.selfmod_data)}

    def blocks(self, data, w):
        out = list(sources.knowledge_lines(data, w-2, data.get("now")))   # one line per row; Stage 4b's line is Mind's Enter
        out += self.init_blocks(data.get("init"), w)
        extra = data.get("extra") or {}
        out.append(("norms", [lucy_layout.fit(f"Norms      {'?' if extra.get('norms') is None else extra['norms']} jobs with a norm", w-2)]))
        out.append(("signals", [lucy_layout.fit(sources.signals_line(extra), w-2)]))   # plan 46 T4e
        out.append(("smarter", [lucy_layout.fit(sources.smarter_line(extra), w-2)]))   # doc 51 mechanism 14
        out += self.space_blocks(data.get("spaces"), w)
        mem = data.get("memories") or {}
        if "error" in mem:
            out.append(("memories", [lucy_layout.fit(f"Memories   unavailable: {mem['error']}", w-2)]))
        else:
            asks = mem.get("asks") or []
            out.append(("memories", [lucy_layout.fit(f"Memories   {mem.get('active', 0)} active · {mem.get('pinned', 0)} pinned"
                                                     f" · {len(asks)} open ask{'' if len(asks) == 1 else 's'}", w-2)]))
            out += [(a["id"], [lucy_layout.fit(f"  ask      {a['text']}", w-2)]) for a in asks]
        out += self.auto_blocks(data.get("auto"), w)
        out += self.selfmod_blocks(data.get("selfmod"), w)
        window = data.get("window")
        state = "not built" if window is None else ("open" if window.get("open") else "closed")
        out.append((MIND_WINDOW, [lucy_layout.fit(f"Mind window  {state} (F10)", w-2)]))
        return out

    @staticmethod
    def auto_blocks(got, w):
        if got is None:
            return []
        if "error" in got:
            return [(AUTO, [lucy_layout.fit(f"New automatic memories unavailable: {got['error']}", w-2)])]
        rows = got.get("rows") or []
        state = "" if got.get("enabled") else " · gate off"
        out = [(AUTO, [lucy_layout.fit(f"New automatic memories  {len(rows)} in {got.get('hours', 24):g} h{state}", w-2)])]
        out += [(f"{AUTO}:{r['id']}", [lucy_layout.fit(f"  ✦ {r.get('why') or '?':<6} {r['text']}"+(" · pinned" if r.get("pinned") else ""), w-2)])
                for r in rows]
        return out

    def auto_row(self, key):
        return next((r for r in ((self.data or {}).get("auto") or {}).get("rows") or () if f"{AUTO}:{r['id']}" == key), None)

    @staticmethod
    def init_blocks(got, w):
        if got is None:
            return []
        if "error" in got:
            return [(INIT, [lucy_layout.fit(f"Initialize unavailable: {got['error']}", w-2)])]
        done, cur, consent = got.get("done"), got.get("cursor"), got.get("consent") or {}
        parts = ["first baseline "+(f"done {time.strftime('%m-%d %H:%M', time.localtime(done['at']))}"
                                    + (" (keyword-only)" if done.get("keyword_only") else "") if done else "not done")]
        if cur:
            parts.append(f"running {cur.get('recipe')} {len(cur.get('done') or ())}/{len(cur.get('steps') or ())}")
        if consent.get("action"):
            parts.append(f"MiniLM Decision #{consent['action']} {got.get('action') or consent.get('state')}")
        out = [(INIT, [lucy_layout.fit("Initialize "+" · ".join(parts), w-2)])]
        for r in got.get("recipes") or ():
            out.append((INIT+":"+r["name"], [lucy_layout.fit(f"  {r['name'].removeprefix('init.'):<10} {sources.init_status(r, got)}"
                                                          f" · {len(r['steps'])} steps", w-2)]))
        out += [(INIT+":refused:"+n, [lucy_layout.fit(f"  {n} (yours) refused: {'; '.join(why)}", w-2)])
                for n, why in (got.get("refused") or {}).items()]
        return out

    @staticmethod
    def selfmod_blocks(got, w):
        if got is None:
            return []
        if "error" in got:
            return [(SELFMOD, [lucy_layout.fit(f"Self-modification unavailable: {got['error']}", w-2)])]
        parts = ["enabled" if got.get("enabled") else "FROZEN"]
        t = got.get("trial")
        if t:
            what = f"{t['current']}→{t['candidate']}" if t["kind"] == "tunable" else t["candidate"]
            days = (time.time()-float(t["started"]))/86400
            parts.append(f"trial {t['name']} {what} · day {days:.1f} · {t['candidate_runs']}/{t['runs']} candidate runs"
                         f" · {t.get('pairs', 0)} held-out pairs")
        else:
            parts.append("no trial")
        wt = got.get("watch")
        if wt:
            parts.append(f"watching {wt['name']} v{wt['version']} ({len(wt.get('runs') or [])} runs)")
        last = got.get("last")
        if last:
            parts.append(f"last {last['op'].replace('_', ' ')} {last.get('name', '')}"
                         + (f" v{last['version']}" if last.get("version") else "")
                         + f" {time.strftime('%m-%d %H:%M', time.localtime(float(last.get('at') or 0)))}")
        out = [(SELFMOD, [lucy_layout.fit("Self-modification "+" · ".join(parts), w-2)])]
        for n in got.get("names") or ():
            out.append((SM_NAME+n["name"], [lucy_layout.fit(f"  {n['name']} v{n['version']} {n['op']} "
                                                            f"{time.strftime('%m-%d %H:%M', time.localtime(float(n['created'])))}", w-2)]))
        for c in got.get("checkpoints") or ():
            out.append((SM_CP+c["label"], [lucy_layout.fit(f"  checkpoint {c['label']} "
                                                          f"{time.strftime('%m-%d %H:%M', time.localtime(float(c['created'])))}"
                                                          f" · {_key('restore')} restores it", w-2)]))
        return out

    @staticmethod
    def owner_only(key):
        """The Self-modification rows are the owner's: a voice never presses o (freeze/unfreeze) on them (console
        marks @lucy_owner_only; MCP refuses keys.OWNER_ROW_REFUSED there)."""
        return isinstance(key, str) and (key == SELFMOD or key.startswith((SM_NAME, SM_CP)))

    def selfmod_step(self, verb, key):
        got = (self.data or {}).get("selfmod")
        if not got or "error" in got:
            return self.refuse("still loading…" if got is None else "self-modification state is unavailable")
        if verb == "toggle":
            if got.get("enabled"):
                return self.confirm("Self-modification: freeze it? Nothing is self-applied until you unfreeze it "
                                    "(revert and restore still work)", control.selfmod_freeze, True)
            return self.confirm("Self-modification: unfreeze it? Trials may promote changes again (within selfmod.SCOPE, "
                                "after passed trials)", control.selfmod_freeze, False)
        if verb == "revert":
            n = next((n for n in got.get("names") or () if SM_NAME+n["name"] == key), None)
            if n is None:
                return self.refuse("r reverts on a self-modified name's row (under Self-modification)")
            return self.confirm(f"Self-modification: revert {n['name']} v{n['version']} ({n['op']}) to the exact value "
                                "before it?", control.selfmod_revert, n["name"], n["version"])
        if verb == "restore":
            c = next((c for c in got.get("checkpoints") or () if SM_CP+c["label"] == key), None)
            if c is None:
                return self.refuse(f"{_key('restore')} restores on a checkpoint's row (under Self-modification)")
            return self.confirm(f"Self-modification: restore checkpoint {c['label']}? Every self-modifiable prompt and "
                                "tunable goes back to it, all or none", control.selfmod_restore, c["label"])
        if verb == "open":
            name = key[len(SM_NAME):] if key.startswith(SM_NAME) else None
            return self.show(key, lambda: control.selfmod_versions(name))
        return None

    @staticmethod
    def space_blocks(got, w):
        if got is None:
            return []
        if "error" in got:
            return [("space:fast", [lucy_layout.fit(f"Spaces     unavailable: {got['error']}", w-2)])]
        sw, out = got.get("switch") or {}, []
        for sp in got["spaces"]:
            if sp["name"] == "fast":
                state = "always on"
            elif sp["enabled"]:
                state = "enabled"
            else:
                state = "off"
            if sp["name"] in (sw.get("enable") or []) or sp["name"] in (sw.get("moves") or {}).values():
                state += f" · Decision #{sw.get('action')} {sw.get('state') or ''}".rstrip()
            out.append((f"space:{sp['name']}", [lucy_layout.fit(f"Space {sp['name']:<5} {sp['runtime']} · {state} · serves {sp['serves']} kinds", w-2)]))
        for r in got["routes"]:
            moving = "" if r["wish"] == r["serving"] else f" → {r['wish']} (waits on the model Decision)"
            note = " · fixed" if r["pinned"] else ""
            out.append((f"route:{r['kind']}", [lucy_layout.fit(f"  {r['kind']:<13} {r['serving']}{moving}{note}", w-2)]))
        return out

    def route(self, key):
        return next((r for r in ((self.data or {}).get("spaces") or {}).get("routes") or () if f"route:{r['kind']}" == key), None)

    def initial(self, verb, key):
        r = self.route(key) if verb == "set" else None
        return None if r is None or r["pinned"] else r["wish"]

    def doc(self, key):
        """The Mind row's leaf document is the live state-of-mind view (plane/views.py: plan 29's mind.md and
        thoughts.md, linked); Enter shows --mind show."""
        if key == "mind":
            import lucytop.plane.views as lucy_views
            return lucy_views.doc("mind")
        return super().doc(key)

    def rows(self, data):
        return [] if data is None else [key for key, _ in self.blocks(data, 80)]

    def lines(self, data, w, sel):
        if data is None:
            return [("loading…", "dim")]
        return [sources.pick(line, key == sel and i == 0, w) for key, group in self.blocks(data, w) for i, line in enumerate(group)]

    def step(self, verb, key, value=None):
        data = self.data or {}
        key = str(key)
        if key == SELFMOD or key.startswith((SM_NAME, SM_CP)):
            return self.selfmod_step(verb, key)
        if verb in ("forget", "pin"):
            r = self.auto_row(key)
            if r is None:
                return self.refuse("p and F act on a New automatic memories row (one memory)")
            if verb == "pin":
                return sources.done(f"{r['id']} is pinned already") if r.get("pinned") else sources.Run(lambda: pin_memory(r["id"]))
            return self.confirm(f"Forget automatic memory {r['id']} everywhere? It erases: "+"; ".join(r.get("erases") or [r["text"]])
                                , forget_memory, r["id"])
        if verb in ("revert", "restore"):
            return self.refuse(f"{_key('revert')+' reverts' if verb == 'revert' else _key('restore')+' restores'} on the Self-modification rows")
        if verb == "toggle" and key == "librarian":
            return self.confirm(sources.librarian_question(data), sources.set_librarian, sources.librarian_on(data))
        if verb == "run" and (key == "librarian" or key.startswith("index:")):
            got = data.get("knowledge")
            name = None if key == "librarian" else key[6:]
            if not got or "error" in got:
                return self.refuse("still loading…" if got is None else "the librarian state is unavailable")
            if not control.librarian_running(got):
                return self.refuse("the librarian is not running: nothing would re-check"+("" if got.get("enabled") else " · o turns it on"))
            return self.confirm(f"Ask the librarian to re-check {name or 'every indexer'} now? (it indexes at nice 10)",
                                control._reindex, name)
        if verb == "run" and (key == INIT or key.startswith(INIT+":init.")):
            got, name = data.get("knowledge"), "init.all" if key == INIT else key[len(INIT)+1:]
            if not got or "error" in got:
                return self.refuse("still loading…" if got is None else "the librarian state is unavailable")
            if not control.librarian_running(got):
                return self.refuse(f"the librarian is not running: {name} would not start"+("" if got.get("enabled") else " · o turns it on"))
            return self.confirm(f"Ask the librarian to run {name} now? (nice 10, F12 holds it, heavy steps wait for idle; "
                                "unchanged sources are skipped)", sources.run_init, name)
        if verb == "run":
            return self.refuse(f"{control.run_key()} re-checks on the Librarian (every indexer) or an indexer row")
        if verb == "toggle" and key.startswith("space:"):
            return self.refuse("a space is never toggled here: = long on a route row, then approve the model Decision"
                               " the librarian files (it re-embeds the kind and turns the space on)")
        if verb == "set" and key.startswith("route:"):
            r = self.route(key)
            if r is None or r["pinned"]:
                return sources.done("memories stay in the fast space for good" if r else "no such route")
            if value is None:
                return sources.done("= types fast or long")
            return self.submit(sources.set_route, r["kind"], value.strip())
        if verb == "reject" and key.startswith("ask:"):
            ask = next((a for a in (data.get("memories") or {}).get("asks") or () if a["id"] == key), None)
            if ask is None:
                return self.refuse("that ask is gone")
            return self.confirm(f"Dismiss ask {ask['id']} “{ask['text']}”? (nothing is remembered)", sources.dismiss_ask, ask["id"])
        if verb != "open":
            return None
        if key == MIND_WINDOW:
            return self.submit(sources.open_mind_window)
        if key.startswith("ask:"):
            ask = next((a for a in (data.get("memories") or {}).get("asks") or () if a["id"] == key), {})
            return self.show(key, lambda: f"# Ask {ask.get('id', key)} · {ask.get('voice') or 'any voice'}\n\n{ask.get('text', '')}\n\nx dismisses it.\n")
        if key == "norms":
            return self.show(key, sources.norms_view)
        if key == "smarter":
            return self.show(key, lambda: sources.smarter_view(data.get("extra")))
        if key == "mind":   # the Stage 4b line left the row (one line per row): it heads the Mind row's leaf
            return self.show(key, lambda: mind_doc(data.get("extra")))
        if key == AUTO or key.startswith(AUTO+":"):
            return self.show(key, lambda: auto_view(data.get("auto")))
        if key == INIT or key.startswith(INIT+":"):
            name = None if key == INIT or key.startswith(INIT+":refused:") else key[len(INIT)+1:]
            return self.show(key, lambda: sources.init_view(name, data.get("init")))
        if key.startswith(("space:", "route:")):
            return self.show(key, lambda: self.spaces_view(data.get("spaces")))
        return self.show(key, lambda: sources.knowledge_view(key))

    @staticmethod
    def spaces_view(got):
        if not got or "error" in got:
            return "# Embedding spaces\n\nunavailable.\n"
        lines = ["# Embedding spaces · view only", "", "Each kind lives in one space; recall fuses the spaces by rank.", ""]
        lines += [f"- {s['name']} ({s['runtime']}): {'on' if s['enabled'] else 'off'}, serves {s['serves']} kinds" for s in got["spaces"]]
        lines += ["", "| kind | serving | wished |", "|---|---|---|"]
        lines += [f"| {r['kind']} | {r['serving']} | {r['wish']} |" for r in got["routes"]]
        if got.get("switch"):
            lines += ["", f"Open switch: Decision #{got['switch'].get('action')} ({got['switch'].get('state')})"]
        return "\n".join(lines)+"\n"


def mind_doc(extra):
    """Enter on the Mind row: Stage 4b's numbers (ideas, reflections, labels, anticipation, norms), then --mind show."""
    return "# Mind · Stage 4b\n\n"+sources.mind_extra_line(extra).strip()+"\n\n"+control.mind_view()


def auto_data():
    """The New automatic memories row: {enabled, hours, rows: active automatic memories of the last
    memory.auto.recent_hours, newest first, at most memory.auto.recent_rows}; empty before the store exists."""
    import lucytop.core.config as lucy_config
    import lucytop.knowledge.memory as lucy_memory
    import lucytop.plane.store as lucy_store
    hours, most = float(lucy_config.get("memory.auto.recent_hours")), int(lucy_config.get("memory.auto.recent_rows"))
    got = {"enabled": bool(lucy_config.get("memory.auto.enabled")), "hours": hours, "rows": []}
    if not lucy_store.path().exists():   # never create the store just to show it
        return got
    import lucytop.knowledge.erase as lucy_erase
    with lucy_store.connect() as db:
        rows = lucy_memory.auto_recent(db, time.time()-hours*3600, most)
        lists = {r["id"]: lucy_erase.card_for([r["id"]], db) for r in rows}   # F's ⚠ lists what it erases (read here, on the pool)
    got["rows"] = [{**r, "text": lucy_store.mask_text(r["text"] or "")[0], "erases": lists[r["id"]]} for r in rows]
    return got


def auto_view(got):
    if not got or "error" in got:
        return "# New automatic memories\n\nunavailable.\n"
    lines = [f"# New automatic memories · the last {got.get('hours', 24):g} h", "",
             "Kept with no Decision because they were small or highly unique (owner ruling). Soft, never pinned, they"
             " decay and are archived like any other memory; their statements are only hypotheses. p pins one, F forgets it"
             " (⚠, erased everywhere).", ""]
    lines += [f"- {r['id']} · {r.get('why')} · {time.strftime('%m-%d %H:%M', time.localtime(r['created']))}"
              + (" · pinned" if r.get("pinned") else "")+f"\n  {r['text']}" for r in got.get("rows") or ()]
    return "\n".join(lines if got.get("rows") else lines+["None in this window."])+"\n"


def forget_memory(id):
    """F on an automatic memory's row, after its ⚠: the owner's forget, which erases (doc 51 ruling (a),
    knowledge/erase.py, door control)."""
    import lucytop.knowledge.erase as lucy_erase
    got = lucy_erase.erase([id], by="control")
    return f"forgot {id}: {lucy_erase.describe(got).replace('will erase', 'erased')}"


def pin_memory(id):
    """p on an automatic memory's row: the owner's pin (it never decays after)."""
    import lucytop.knowledge.memory as lucy_memory
    import lucytop.plane.store as lucy_store
    with lucy_store.connect() as db:
        return f"pinned {id}" if lucy_memory.pin(id, db=db, source="owner", door="control") else f"{id} was pinned already"


SECTION = Knowledge()
