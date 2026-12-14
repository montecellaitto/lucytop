"""Section 0, Decisions (design 28 §2.2): everything waiting on the owner (plan 20 actions, drafts, Lucy's y/n, native
tool calls), then the last closed ones. Rows are action ids. a/x/A go through actions.decide at the control door after a
⚠ confirmation repeating id, kind, title, risk and h: tag; ? asks Lucy about the row."""
import json
import time

import lucytop.core.config as lucy_config
import lucytop.lucy.drafts as lucy_drafts
import lucytop.plane.store as lucy_store
import lucytop.ui.control as control
import lucytop.ui.sources as sources


def _always(a, task, tool):
    """A: approve this one call, then draft the grant change (data/tasks.yaml:<task>.tools + tool) for the owner to
    approve in Decisions (design 23: "always allow" is a draft that changes the task's grant)."""
    import lucytop.plane.tasks as lucy_tasks
    said = control._decide(a.id, "approve")
    grant = list(((lucy_config.load(lucy_tasks.FILE) or {}).get(task) or {}).get("tools") or [])
    if tool in grant:
        return f"{said} · {tool} is already in {task}'s grant"
    try:
        lucy_drafts.create("setting", f"data/tasks.yaml:{task}.tools", json.dumps(grant+[tool]),
                           f"always allow {tool} for task {task} (decision #{a.id})", source="control")
    except (OSError, ValueError) as exc:
        return f"{said} · the grant draft was refused: {exc}"
    return f"{said} · grant draft filed: approve it in Decisions to always allow {tool} for {task}"


class Decisions(sources.Base):
    name, index = "Decisions", 0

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
        """The checks Command & Decisions makes (control.Control.decide), then the ⚠ confirmation."""
        stale = ((self.data or {}).get("stale") or {}).get(a.id)
        if a.state not in (("proposed",) if verb == "approve" else ("proposed", "approved")):
            return self.refuse(f"#{a.id} is {a.state}: nothing to {verb}")
        if verb == "approve" and stale:
            return self.refuse(f"stale: {stale}")
        if verb == "approve" and time.time() > a.expires:
            return self.refuse(f"#{a.id} expired: it can't be approved")
        return self.confirm(f"{verb.capitalize()} {self.describe(a)}?", control._decide, a.id, verb)

    def always(self, a):
        task = a.source[5:] if str(a.source).startswith("task:") else ""
        tool = (a.payload or {}).get("tool")
        if a.kind != "tool" or not task or not tool:
            return self.refuse(f"A always allows a task's tool request; #{a.id} is a {a.kind}")
        if a.state != "proposed" or time.time() > a.expires or ((self.data or {}).get("stale") or {}).get(a.id):
            return self.refuse(f"#{a.id} is {a.state}: nothing to allow")
        return self.confirm(f"Always allow {tool} for task {task}? Approves {self.describe(a)} now and drafts the grant "
                            f"change (data/tasks.yaml:{task}.tools) for you to approve", _always, a, task, tool)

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
