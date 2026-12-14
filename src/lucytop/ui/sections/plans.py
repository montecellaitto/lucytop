"""Section 8, Plans (design 28 §2.2): Luke's plans (<data folder>/plans/) with their step state, then the project's
design docs and plans (docs/design/*Plan*). A Luke plan's document is its live progress view (plane/views.py), a
design doc's is the file itself. B67: the design docs are the developers', folded under one row (Enter shows or hides
them; nothing is removed)."""
from pathlib import Path

import lucytop.ui.help as lucy_help
import lucytop.ui.sources as sources


def steps_text(steps):
    if steps is None:
        return "step state: "+sources.NOT_AVAILABLE
    if not steps:
        return "no steps"
    finished = sum(1 for s in steps if s.get("state") == "done")
    return f"{finished}/{len(steps)} steps done"+"".join(f" · {s['step']} {s['state']}" for s in steps if s.get("state") not in ("done", "todo"))


DESIGN = "design"   # B67: the row that shows or hides the developers' design docs


class Plans(sources.Base):
    name, index = "Plans", 8
    verbs = ('open',)   # the verbs its rows act on: the console's footer hints (a click runs the key)

    def __init__(self):
        super().__init__()
        self.design = False   # the design docs shown (Enter on the design row); in memory, per console

    def read(self):
        return sources.plans()

    def rows(self, data):
        if data is None:
            return []
        luke = [str(p["path"]) for p in data if p["kind"] == "luke"]
        design = [str(p["path"]) for p in data if p["kind"] == "design"]
        return luke+([DESIGN] if design else [])+(design if self.design else [])

    def lines(self, data, w, sel):
        if data is None:
            return [("loading…", "dim")]
        out = [("Luke's plans", "head")]
        found = [p for p in data if p["kind"] == "luke"]
        for p in found:
            out.append(sources.pick(f"{p['name']}  {steps_text(p['steps'])}", str(p["path"]) == sel, w))
        if not found:
            out.append((lucy_help.empty("plans_luke", "(none yet)"), "dim"))
        design = [p for p in data if p["kind"] == "design"]
        if design:
            word = "▾" if self.design else "▸"
            out.append(sources.pick(f"{word} For developers: LucyTop's own design docs and plans ({len(design)}) · Enter "
                                    + ("hides them" if self.design else "shows them"), sel == DESIGN, w, "dim"))
            for p in design if self.design else ():
                out.append(sources.pick("  "+p["name"], str(p["path"]) == sel, w))
        return out

    def doc(self, key):
        """A Luke plan's live progress view (plane/views.py: checklist and Mermaid states, held handoffs); a design doc
        is its file."""
        import lucytop.core.config as lucy_config
        import lucytop.plane.views as lucy_views
        if key == DESIGN:
            return None
        path = Path(key)
        return lucy_views.doc("plans", path.stem) if path.parent == lucy_config.data_dir()/"plans" else path

    def step(self, verb, key, value=None):
        if verb == "open" and key == DESIGN:
            self.design = not self.design
            return sources.done("design docs shown" if self.design else "design docs hidden")
        if verb == "open" and key in self.rows(self.data):
            return sources.done(self.doc(key))
        return None


SECTION = Plans()
