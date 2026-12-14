"""Section 6, Knowledge (design 28 §2.2): plan 29's Librarian, indexer, Mind and Thoughts rows (control.knowledge_lines),
Memories (active and pinned counts; Enter lists them) with one row per open "remember this?" ask (its id, ask:…), then the Mind window
row (Track K), which is where the Mind window opens from (owner ruling: Knowledge only, no Home tile).
Stage 4b (plan 35): under Mind its ideas open, reflections and labels today against their caps, the anticipation hit
rate and the norms count; a Norms row (Enter lists them); the embedding spaces (fast always on; long off until an
approved `model` Decision turns it on, never toggled here) and one route row per kind (= sets knowledge.route.<kind>
through lucy_settings; the librarian then files the `model` Decision that re-embeds the kind).
Keys as plan 29's Control rows had them, in the R grammar: o turns the librarian on/off (⚠), g re-checks every indexer
(Librarian row) or one (an indexer row) behind ⚠, refused while the librarian is not running; x dismisses an ask (⚠).
Plan 35 T14: the Initialize row (the first baseline: done, the run in hand from the cursor, the MiniLM consent Decision)
and one row per initialization recipe (its state from the cursor); g runs init.all (Initialize) or the recipe behind ⚠,
refused while the librarian is not running; Enter shows the recipe."""
import time

import lucytop.core.text as lucy_layout
import lucytop.ui.control as control
import lucytop.ui.sources as sources

MIND_WINDOW = "mind-window"
INIT = "init"   # the Initialize row; init:<recipe> per recipe (plan 35 T14)


class Knowledge(sources.Base):
    name, index = "Knowledge", 6

    def read(self):
        return {**sources.knowledge_data(), "memories": sources._alone(sources.memories_data), "window": sources.mind_window(),
                "extra": sources._alone(sources.mind_extra), "spaces": sources._alone(sources.spaces_data), "init": sources._alone(sources.init_data), "now": time.time()}

    def blocks(self, data, w):
        out = [(key, lines+[lucy_layout.fit(sources.mind_extra_line(data.get("extra")), w-2)] if key == "mind" else lines)
               for key, lines in sources.knowledge_lines(data, w-2, data.get("now"))]
        out += self.init_blocks(data.get("init"), w)
        extra = data.get("extra") or {}
        out.append(("norms", [lucy_layout.fit(f"Norms      {'?' if extra.get('norms') is None else extra['norms']} jobs with a norm"
                                              " (what is normal, learnt from history) · Enter lists them", w-2)]))
        out += self.space_blocks(data.get("spaces"), w)
        mem = data.get("memories") or {}
        if "error" in mem:
            out.append(("memories", [lucy_layout.fit(f"Memories   unavailable: {mem['error']}", w-2)]))
        else:
            asks = mem.get("asks") or []
            out.append(("memories", [lucy_layout.fit(f"Memories   {mem.get('active', 0)} active · {mem.get('pinned', 0)} pinned"
                                                     f" · {len(asks)} open ask{'' if len(asks) == 1 else 's'} · Enter lists them", w-2)]))
            out += [(a["id"], [lucy_layout.fit(f"  ask      {a['text']} · x dismisses", w-2)]) for a in asks]
        window = data.get("window")
        state = "not built" if window is None else ("open" if window.get("open") else "closed")+" · Enter opens it"
        out.append((MIND_WINDOW, [lucy_layout.fit(f"Mind window: {state}", w-2)]))
        return out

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
        out = [(INIT, [lucy_layout.fit("Initialize "+" · ".join(parts)+" · g runs init.all", w-2)])]
        for r in got.get("recipes") or ():
            out.append((INIT+":"+r["name"], [lucy_layout.fit(f"  {r['name'].removeprefix('init.'):<10} {sources.init_status(r, got)}"
                                                          f" · {len(r['steps'])} steps · g runs it", w-2)]))
        out += [(INIT+":refused:"+n, [lucy_layout.fit(f"  {n} (yours) refused: {'; '.join(why)}", w-2)])
                for n, why in (got.get("refused") or {}).items()]
        return out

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
                state = "off · = long on a route row; the librarian files a model Decision that turns it on"
            if sp["name"] in (sw.get("enable") or []) or sp["name"] in (sw.get("moves") or {}).values():
                state += f" · Decision #{sw.get('action')} {sw.get('state') or ''}".rstrip()
            out.append((f"space:{sp['name']}", [lucy_layout.fit(f"Space {sp['name']:<5} {sp['runtime']} · {state} · serves {sp['serves']} kinds", w-2)]))
        for r in got["routes"]:
            moving = "" if r["wish"] == r["serving"] else f" → {r['wish']} (waits on the model Decision)"
            note = " · memories stay in fast" if r["pinned"] else " · = sets"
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
            return self.refuse("g re-checks on the Librarian (every indexer) or an indexer row")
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


SECTION = Knowledge()
