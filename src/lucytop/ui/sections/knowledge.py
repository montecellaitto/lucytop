"""Section 6, Knowledge (design 28 §2.2): plan 29's Librarian, indexer, Mind and Thoughts rows (control.knowledge_lines),
Memories (active and pinned counts; Enter lists them) with one row per open "remember this?" ask (its id, ask:…), then the Mind window
row (Track K), which is where the Mind window opens from (owner ruling: Knowledge only, no Home tile).
Keys as plan 29's Control rows had them, in the R grammar: o turns the librarian on/off (⚠), g re-checks every indexer
(Librarian row) or one (an indexer row) behind ⚠, refused while the librarian is not running; x dismisses an ask (⚠)."""
import time

import lucytop.core.text as lucy_layout
import lucytop.ui.control as control
import lucytop.ui.sources as sources

MIND_WINDOW = "mind-window"


class Knowledge(sources.Base):
    name, index = "Knowledge", 6

    def read(self):
        return {**sources.knowledge_data(), "memories": sources._alone(sources.memories_data), "window": sources.mind_window(),
                "now": time.time()}

    def blocks(self, data, w):
        out = list(sources.knowledge_lines(data, w-2, data.get("now")))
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
        if verb == "run":
            return self.refuse("g re-checks on the Librarian (every indexer) or an indexer row")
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
        return self.show(key, lambda: sources.knowledge_view(key))


SECTION = Knowledge()
