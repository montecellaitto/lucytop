"""Section 7, Settings (design 28 §2.2): today's Settings list, the fallback for everything. = quick-edits one value and
u undoes the last change, both through lucy_settings; / finds; each row says what the setting is, its unit and range
(B29); Enter shows the setting (its whole value, a regex or JSON too) above its whole file and e edits a copy
the leaf pane saves through lucy_settings.set_file. Rows are setting keys (<file>:<dotted path>)."""
from string import Template

import lucytop.core.config as lucy_config
import lucytop.lucy.settings as lucy_settings
import lucytop.ui.control as control
import lucytop.ui.sources as sources


class Settings(sources.Base):
    name, index = "Settings", 7
    verbs = ('open', 'edit', 'set', 'find', 'undo', 'run')   # run (g): restart what reads a [restart] setting (B37)   # the verbs its rows act on: the console's footer hints (a click runs the key)

    def __init__(self):
        super().__init__()
        self.filter = ""

    def read(self):
        return lucy_settings.entries()

    def rows(self, data):
        return [] if data is None else [e["key"] for e in control.visible(data, self.filter)]

    def lines(self, data, w, sel):
        if data is None:
            return [("loading…", "dim")]
        keys = self.rows(data)
        at = keys.index(sel) if sel in keys else -1
        out = [(line, "select" if i == at else "norm") for i, line in enumerate(control.settings_lines(data, w, self.filter, at))]
        legend = str((lucy_config.get("ui.settings.words") or {}).get("legend") or "").format(key=control.run_key())
        from lucytop.core.text import flow
        head = [(line, "dim") for line in flow(legend, max(10, w-1), lead=" ")] if legend else []   # B44: what a row says
        return head+out+([(f"  / {self.filter}", "dim")] if self.filter else [])

    def entry(self, key):
        return next((e for e in self.data or () if e["key"] == key), None)

    def doc(self, key):
        """While a setting is selected the leaf follows config in motion (plane/views.py, live); Enter shows its file."""
        import lucytop.plane.views as lucy_views
        return lucy_views.doc("config")

    def initial(self, verb, key):
        if verb == "find":
            return self.filter
        e = self.entry(key)
        return control.show(e["effective"]) if verb == "set" and e and e["editable"] else None

    def step(self, verb, key, value=None):
        if verb == "find":
            self.filter = value or ""
            return sources.done(f"filter: {self.filter}" if self.filter else "filter cleared")
        if verb == "undo":
            return self.confirm("Undo the last settings change?", lambda: "Undone" if lucy_settings.undo() is not None else "Nothing to undo")
        e = self.entry(key)
        if e is None:
            return sources.done("no setting selected")
        if verb == "set":
            if not e["editable"]:
                return sources.done(control.lock_reason(e["key"]))
            if value is None:
                return sources.done("= types the new value")
            def saved():
                got = lucy_settings.set_value(e["key"], value)
                note = f"saved {e['path']} = {control.show(got['value'])}"
                return note+(f" · {control.run_key()} restarts {control.restart_target(e)} to apply it" if e.get("apply") == "restart" else "")
            return self.submit(saved)
        if verb == "run":   # g on a [restart] row: restart what reads it now, behind the ⚠ (beta B37)
            if e.get("apply") != "restart":
                return self.refuse(f"{e['path']} applies live: nothing to restart")
            target = control.restart_target(e)
            words = lucy_config.get("ui.restart")
            if target not in (words.get("panes") or {}):
                return self.refuse(Template(str(words["none"])).safe_substitute(target=target))
            return self.confirm(Template(str(words["question"])).safe_substitute(target=target, path=e["path"],
                                                                                   effect=words["effects"].get(target, "")),
                                control.restart_now, target)
        if verb == "open":
            name = e["file"]
            return self.show(key, lambda: control.setting_detail(e, lucy_settings.file_text(name)))
        if verb == "edit":
            return self.submit(lambda: sources.write_view(control.edit_copy_path("file", e["file"]), lucy_settings.file_text(e["file"])))
        return None

    def save(self, key, text):
        """The leaf pane saved the edited copy of the setting's file: lucy_settings.set_file, all or nothing."""
        e = self.entry(key)
        return self.submit(control.save_text, "file", e["file"], text) if e else sources.done("no setting selected")


SECTION = Settings()
