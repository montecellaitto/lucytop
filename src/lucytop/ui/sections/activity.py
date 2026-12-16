"""Section 2, Activity (design 28 §2.2): the journal timeline (plan 19), one row per episode, newest first, its entries
under it (masked), after a Config in motion row (the live view plane/views.py keeps). Enter opens the episode in the
leaf pane; the whole timeline is control.journal_view."""
import time

import lucytop.core.text as lucy_layout
import lucytop.plane.journal as lucy_journal
import lucytop.plane.store as lucy_store
import lucytop.ui.control as control
import lucytop.ui.help as lucy_help
import lucytop.ui.plain as lucy_plain
import lucytop.ui.sources as sources


CONFIG = "config"   # the first row: config in motion (plane/views.py console-config.md), live in the leaf pane


def episodes(items):
    """[(episode key, [entries])], newest episode first, entries oldest first (as the timeline gives them)."""
    groups = {}
    for item in items:
        groups.setdefault(str(item["episode"] or "-"), []).append(item)
    return sorted(groups.items(), key=lambda kv: -max(e["at"] for e in kv[1]))


class Activity(sources.Base):
    name, index = "Activity", 2
    verbs = ('open',)   # the verbs its rows act on: the console's footer hints (a click runs the key)

    def read(self):
        return {"items": lucy_journal.timeline(0), "now": time.time()}

    def rows(self, data):
        return [] if data is None else [CONFIG]+[key for key, _ in episodes(data["items"])]

    def doc(self, key):
        if key == CONFIG:
            import lucytop.plane.views as lucy_views
            return lucy_views.doc("config")
        return super().doc(key)

    def lines(self, data, w, sel):
        if data is None:
            return [("loading…", "dim")]
        groups = episodes(data["items"])
        out = [sources.pick("Config in motion: the newest settings, prompt, spec and draft changes (live) · Enter opens",
                            sel == CONFIG, w)]
        if not groups:
            return out+[(lucy_help.empty("activity", "(no journal entries)"), "dim")]
        for key, items in groups:
            first = items[0]
            when = time.strftime("%H:%M:%S", time.localtime(first["at"]))
            # B65: no raw session ids or hashes here (Enter shows the session whole); insider words in plain words
            out.append(sources.pick(f"── {when}  {lucy_plain.words(lucy_journal.shown_source(first))} · {len(items)} entr{'y' if len(items) == 1 else 'ies'}",
                                    key == sel, w, "head"))
            import lucytop.knowledge.attention as lucy_attention   # B65: no raw memory id in a row (Enter: whole)
            labelled = [{**item, "source": lucy_plain.words(lucy_journal.shown_source(item)),   # labels only: what ran stays verbatim
                         "text": item["text"] if item["kind"] in ("action", "command", "output", "approval") else lucy_attention.without_ids(item["text"])}
                        for item in items]
            for line in lucy_journal.format_timeline(labelled, data["now"])[1:]:
                out.append((lucy_layout.fit("    "+lucy_store.mask_text(line)[0], w), "norm"))
        return out

    def step(self, verb, key, value=None):
        if verb != "open":
            return None
        if key == CONFIG:
            return sources.done(self.doc(key))
        def text():
            lines = lucy_journal.format_timeline(lucy_journal.timeline(0, episode=None if key == "-" else key), time.time())
            return f"# Episode {key} · view only\n\n"+control.fenced("", "\n".join(lines))
        return self.show(key, text)


SECTION = Activity()
