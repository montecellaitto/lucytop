"""Section 0, Decisions (design 28 §2.2): everything waiting on the owner (plan 20 actions, drafts, Lucy's y/n, native
tool calls), then the last closed ones. Rows are action ids. a/x go through actions.decide at the control door after a
⚠ confirmation repeating id, kind, title, risk and h: tag; A (always allow) is refused for the beta, since a task's
grant is locked in the schema; ? asks Lucy about the row."""
import time

import lucytop.lucy.drafts as lucy_drafts
import lucytop.plane.store as lucy_store
import lucytop.ui.control as control
import lucytop.ui.sources as sources


class Decisions(sources.Base):
    name, index = "Decisions", 0
    verbs = ('open', 'approve', 'reject', 'edit', 'ask')   # the verbs its rows act on: the console's footer hints (a click runs the key)

    def __init__(self):
        super().__init__()
        self.looked = set()   # action ids the cursor has rested on (no longer marked new)

    def read(self):
        return control.load_meta()

    def rows(self, data):
        return [a.id for _, a in control.meta_items(data)]

    def lines(self, data, w, sel):
        if data is None:
            return [("loading…", "dim")]
        ids = self.rows(data)
        at = ids.index(sel) if sel in ids else -1
        out = [(text, style) for text, style, _ in control.meta_lines(data, w, at, looked=self.looked-{sel})]
        if sel in ids:
            self.looked.add(sel)
        return out

    def find(self, key):
        return next((a for _, a in control.meta_items(self.data) if a.id == key), None)

    def step(self, verb, key, value=None):
        a = self.find(key)
        if a is None:
            return self.refuse("no decision selected") if verb in ("approve", "reject", "always_allow") else sources.done("no decision selected")
        if verb == "open":
            return self.show(key, lambda: control.decision_detail(a))
        if verb == "ask":
            return self.submit(sources.ask_lucy, f"about decision #{a.id}: ")
        if verb in ("approve", "reject"):
            return self.decide(a, verb)
        if verb == "always_allow":
            return self.always(a)
        if verb == "edit":
            if a.kind != "draft" or a.state != "proposed":
                return sources.done(f"e edits a draft that waits on you; #{a.id} is a {a.state} {a.kind}")
            return self.submit(lambda: sources.write_view(self.edit_path(key), lucy_drafts.load(a.payload.get("draft")).text))
        return None

    def decide(self, a, verb):
        """The checks the old Command & Decisions pane made (control.Control.decide), then the ⚠ confirmation."""
        stale = ((self.data or {}).get("stale") or {}).get(a.id)
        if a.state not in (("proposed",) if verb == "approve" else ("proposed", "approved")):
            return self.refuse(f"#{a.id} is {a.state}: nothing to {verb}")
        if verb == "approve" and stale:
            return self.refuse(f"stale: {stale}")
        if verb == "approve" and time.time() > a.expires:
            return self.refuse(f"#{a.id} expired: it can't be approved")
        return self.confirm(f"{verb.capitalize()} {self.describe(a)}?", control._decide, a.id, verb)

    def always(self, a):
        """A: always allow needs a grant draft on data/tasks.yaml:<task>.tools, which the schema keeps locked (a
        security boundary; owner ruling for the beta), so it is refused here with what to do instead."""
        if a.kind == "tool" and str(a.source).startswith("task:"):
            return self.refuse("always-allow for task tools isn't available; approve once instead (a)")
        return self.refuse(f"A always allows a task's tool request; #{a.id} is a {a.kind}")

    @staticmethod
    def describe(a):
        title = " ".join(str(a.title).split())
        title = title if len(title) <= 60 else title[:59]+"…"
        return f"#{a.id} {control.icon_set().get(a.kind, '?')} {a.kind}: {title} ({a.risk}, h:{a.args_hash[:8]})"

    def edit_path(self, key):
        return sources.view_path(self.name, f"{key}-edit")

    def save(self, key, text):
        """The leaf pane saved the edit copy of a draft: lucy_drafts.revise (validated, same base hash)."""
        a = self.find(key)
        if a is None or a.kind != "draft":
            return sources.done("no draft selected")
        return self.submit(lambda: (lucy_drafts.revise(a.payload.get("draft"), text), f"draft #{a.id} revised")[1])


SECTION = Decisions()
