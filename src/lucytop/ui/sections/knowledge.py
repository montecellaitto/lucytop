"""Section 6, Knowledge (design 28 §2.2): plan 29's Librarian, indexer, Mind and Thoughts rows (sources.knowledge_lines
until plan 29 merges), then the Mind window row (Track K), which is where the Mind window opens from (owner ruling:
Knowledge only, no Home tile)."""
import time

import lucytop.core.text as lucy_layout
import lucytop.ui.sources as sources

MIND_WINDOW = "mind-window"


class Knowledge(sources.Base):
    name, index = "Knowledge", 6

    def read(self):
        return {**sources.knowledge_data(), "window": sources.mind_window(), "now": time.time()}

    def blocks(self, data, w):
        out = list(sources.knowledge_lines(data, w-2, data.get("now")))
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
        if verb == "toggle" and key == "librarian":
            data = self.data or {}
            return self.confirm(sources.librarian_question(data), sources.set_librarian, sources.librarian_on(data))
        if verb != "open":
            return None
        if key == MIND_WINDOW:
            return self.submit(sources.open_mind_window)
        return self.show(key, lambda: sources.knowledge_view(key))


SECTION = Knowledge()
