"""Section 8, Plans (design 28 §2.2): Luke's plans (<data folder>/plans/) with their step state, then the project's
design docs and plans (docs/design/*Plan*). A Luke plan's document is its live progress view (plane/views.py), a
design doc's is the file itself."""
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


class Plans(sources.Base):
    name, index = "Plans", 8
    verbs = ('open',)   # the verbs its rows act on: the console's footer hints (a click runs the key)

    def read(self):
        return sources.plans()

    def rows(self, data):
        return [] if data is None else [str(p["path"]) for p in data]

    def lines(self, data, w, sel):
        if data is None:
            return [("loading…", "dim")]
        out = []
        for kind, head in (("luke", "Luke's plans"), ("design", "Design docs and plans")):
            out.append((head, "head"))
            found = [p for p in data if p["kind"] == kind]
            for p in found:
                tail = f"  {steps_text(p['steps'])}" if kind == "luke" else ""
                out.append(sources.pick(f"{p['name']}{tail}", str(p["path"]) == sel, w))
            if not found:
                out.append((lucy_help.empty("plans_"+kind, "(none yet)"), "dim"))
        return out

    def doc(self, key):
        """A Luke plan's live progress view (plane/views.py: checklist and Mermaid states, held handoffs); a design doc
        is its file."""
        import lucytop.core.config as lucy_config
        import lucytop.plane.views as lucy_views
        path = Path(key)
        return lucy_views.doc("plans", path.stem) if path.parent == lucy_config.data_dir()/"plans" else path

    def step(self, verb, key, value=None):
        if verb == "open" and key in self.rows(self.data):
            return sources.done(self.doc(key))
        return None


SECTION = Plans()
