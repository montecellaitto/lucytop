"""Section 0, Decisions (design 28 §2.2): everything waiting on the owner (plan 20 actions, drafts, Lucy's y/n, native
tool calls), then the last closed ones. Rows are action ids. a/x go through actions.decide at the control door after a
⚠ confirmation repeating id, kind, title, risk and h: tag; A (always allow) is refused for the beta, since a task's
grant is locked in the schema; ? asks Lucy about the row. Enter shows a readable summary (what, why, risk, what
approving does: narrated from the kind and payload by config/data/narratives.yaml `decision.<kind>`, words from
ui.decisions); Enter again on the same row the raw details (payload JSON, a draft's diff). After a/x the outcome is said
in words (B27)."""
import time

import lucytop.core.config as lucy_config
import lucytop.ui.plain as lucy_plain

import lucytop.lucy.drafts as lucy_drafts
import lucytop.plane.store as lucy_store
import lucytop.ui.control as control
import lucytop.ui.sources as sources


class Decisions(sources.Base):
    name, index = "Decisions", 0
    verbs = ('approve', 'reject', 'open', 'edit', 'ask')   # a and x first: a narrow footer drops the others before them; the verbs its rows act on: the console's footer hints (a click runs the key)

    def __init__(self):
        super().__init__()
        self.looked = set()   # action ids the cursor has rested on (no longer marked new)
        self.summarized = None   # the action id whose summary Enter showed last: Enter again shows its raw details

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

    def owner_only(self, key):
        """A row only the owner approves (plan 42 T5): an action kind in actions.LUCY_REFUSED (command, memory, model,
        service) or a draft of a kind in actions.LUCY_REFUSED_DRAFTS (a stack draft is written as the owner). The console
        marks @lucy_owner_only while it is selected, so MCP refuses a voice's a/A/x and dashboard_confirm there (the hotfix:
        the Control door let a voice decide what its approve tool may not). Unknown rows are not owner-only."""
        import lucytop.plane.actions as lucy_actions
        a = self.find(key) if self.data is not None else None
        return a is not None and (a.kind in lucy_actions.LUCY_REFUSED or
                                  (a.kind == "draft" and a.payload.get("kind") in lucy_actions.LUCY_REFUSED_DRAFTS))

    def find(self, key):
        return next((a for _, a in control.meta_items(self.data) if a.id == key), None)

    def step(self, verb, key, value=None):
        a = self.find(key)
        if a is None:
            return self.refuse("no decision selected") if verb in ("approve", "reject", "always_allow") else sources.done("no decision selected")
        if verb == "open":
            raw, self.summarized = self.summarized == a.id, None if self.summarized == a.id else a.id
            return self.show(key, (lambda: control.decision_detail(a)) if raw else (lambda: summary(a)))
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
        facts = ((self.data or {}).get("facts") or {}).get(a.id) if verb == "approve" else None
        said = (f" {facts[0]} fixed block{'' if facts[0] == 1 else 's'} / {facts[1]} member{'' if facts[1] == 1 else 's'}"
                " become your facts." if facts else "")
        return self.confirm(f"{verb.capitalize()} {self.describe(a)}?{said}", outcome, a, verb)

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


def _words(name):
    return lucy_config.get("ui.decisions."+name)


def _done_words(a, which="approve_does", plain=False):
    """What approving a does (approve_does) or did (done), in words by kind (ui.decisions; {draft}: a draft's kind);
    plain: the wording in plain words before {draft} is filled (B45)."""
    does = _words(which)
    text = str(does.get(f"{a.kind}:{(a.payload or {}).get('kind')}") or does.get(a.kind) or does.get("other") or "")
    return (lucy_plain.words(text) if plain else text).format(draft=(a.payload or {}).get("kind") or "change")


def summary(a, now=None):
    """The readable summary Enter shows first: what (narrated), why, risk, what approving and rejecting do."""
    import lucytop.knowledge.grammar as lucy_grammar
    now = time.time() if now is None else now
    payload = a.payload or {}
    args = payload.get("args")
    record = {"id": a.id, "kind": a.kind, "title": " ".join(str(a.title).split()), "risk": a.risk, "source": a.source,
              "payload": payload,   # args as "name value" words (no JSON braces); a draft's new text when it is short
              "args": "; ".join(f"{k} {v}" for k, v in args.items()) if isinstance(args, dict) else args}
    if a.kind == "draft":
        try:
            new = lucy_drafts.load(payload.get("draft")).text.strip()
            record["new"] = new if len(new) <= int(_words("new_max")) and "\n" not in new else None
        except (OSError, ValueError, TypeError):
            pass
    try:
        mapping = lucy_grammar.narratives(f"decision.{a.kind}") or lucy_grammar.narratives("decision")
        if mapping:   # B45: plain words in the template only, before ${…} is filled: payload values stay verbatim
            said = [lucy_plain.template(t) for t in lucy_grammar.templates(mapping)]
            mapping = {**mapping, "say": said} if isinstance(mapping, dict) else said
        what = [st.text for st in lucy_grammar.narrate_records([record], mapping)] if mapping else []
    except Exception:
        what = []
    why = (a.payload or {}).get("why") or a.note
    if a.kind == "draft":
        try:
            why = why or lucy_drafts.load(a.payload.get("draft")).why
        except (OSError, ValueError, TypeError):
            pass
    label = _words("labels")
    risk = _words("risk").get(a.risk, a.risk)
    left = a.expires-now
    # B45: plain words in the narrative template and Why only; what will run (title, command, args) stays verbatim
    out = [f"# {label['title'].format(id=a.id, kind=a.kind, state=a.state)}", "",
           f"{label['what']} "+(" ".join(what) or record["title"]), "",
           f"{label['why']} "+(lucy_plain.sentence(" ".join(str(why).split())) if why else label["no_why"]), "",
           f"{label['risk']} {risk}", "",
           f"{label['approve']} {_done_words(a, plain=True)}", "",
           f"{label['reject']} {_words('reject_does')}", "",
           label["from"].format(source=lucy_plain.words(a.source), left=control.age_text(left) if left > 0 else label["expired"]), "",
           label["keys"]]
    return "\n".join(out)


def outcome(a, verb):
    """a / x after the ⚠: actions.decide at the control door, its outcome said in words (ui.decisions.outcome)."""
    import lucytop.plane.actions as lucy_actions
    said = _words("outcome")
    try:
        got = str(control._decide(a.id, verb))
    except Exception as exc:
        reason = lucy_plain.say(exc, "decisions")   # ValueError keeps its own words (ui.errors)
        return sources.Failed(said["failed"].format(verb=verb, why=reason or said["unknown"]))
    if verb == "reject":
        return said["rejected"]
    text = said["approved"].format(done=_done_words(a, "done"))
    return text+(" "+said["waiting"] if lucy_actions.WAITING in got else "")
