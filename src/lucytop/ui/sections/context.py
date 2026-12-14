"""Section 5, Context (design 28 §2.2): today's Context & Prompts: the shared prompts, the summary spec and the runbook,
with their layers and versions. Enter shows the effective text, d the diff base → yours, v lists versions under the row,
u on a version restores it (on a prompt with an override: back to base), e edits a copy the leaf pane saves through
lucy_settings. Rows are prompt names and <name>@v<version>."""
from datetime import datetime
from pathlib import Path

import lucytop.core.config as lucy_config
import lucytop.lucy.settings as lucy_settings
import lucytop.ui.control as control
import lucytop.ui.sources as sources

RUNBOOK = "runbook"


class Context(sources.Base):
    name, index = "Context", 5
    verbs = ('open', 'edit', 'diff', 'versions', 'undo')   # the verbs its rows act on: the console's footer hints (a click runs the key)

    def __init__(self):
        super().__init__()
        self.versions = {}   # name -> versions newest first, while listed (v)

    def read(self):
        names = control.doc_names()
        layers = {}
        for n in names:
            try:
                layers[n] = lucy_settings.doc_layers(n)
            except (OSError, ValueError) as exc:
                layers[n] = {"error": str(exc)}
        return {"names": names, "layers": layers, "versions": dict(self.versions)}

    @staticmethod
    def vkey(name, v):
        return f"{name}@v{v['version']}"

    def rows(self, data):
        if data is None:
            return []
        out = []
        for n in data["names"]:
            out.append(n)
            out += [self.vkey(n, v) for v in data["versions"].get(n) or ()]
        return out+[RUNBOOK]

    def lines(self, data, w, sel):
        if data is None:
            return [("loading…", "dim")]
        out = []
        for n in data["names"]:
            layer = data["layers"].get(n) or {}
            note = f"  unavailable: {layer['error']}" if "error" in layer else "  ✎ yours" if layer.get("yours") is not None else ""
            out.append(sources.pick(n+note, sel == n, w))
            listed = data["versions"].get(n)
            if listed is not None:
                at = next((i for i, v in enumerate(listed) if self.vkey(n, v) == sel), -1)
                for i, line in enumerate(control.version_lines(listed, w-4, at)):
                    out.append(("    "+line, "select" if i == at else "norm"))
        out.append(sources.pick("runbook  the operating book (config/lucy_runbook.md) · view only", sel == RUNBOOK, w))
        return out

    def find(self, key):
        """(name, version or None) for a row key, or (None, None)."""
        data = self.data or {"names": [], "versions": {}}
        if key in data["names"]:
            return key, None
        name, _, _ = str(key).rpartition("@v")
        version = next((v for v in data["versions"].get(name) or () if self.vkey(name, v) == key), None)
        return (name, version) if version is not None else (None, None)

    def doc(self, key):
        if key == RUNBOOK:
            return lucy_config.ROOT/lucy_config.get("claude.lucy.runbook")
        return super().doc(key)

    def step(self, verb, key, value=None):
        if key == RUNBOOK:
            return sources.done(self.doc(key)) if verb == "open" else self.refuse("the runbook is view only") if verb == "undo" else None
        name, version = self.find(key)
        if name is None:
            return self.refuse("no prompt selected") if verb == "undo" else sources.done("no prompt selected")
        layers = ((self.data or {}).get("layers") or {}).get(name) or {}
        spec = lucy_settings.doc_kind(name) == "spec"
        if verb == "open" and version is not None:
            when = datetime.fromtimestamp(version["created"]).strftime("%m-%d %H:%M:%S")
            body = version["text"] and (control.fenced("yaml", version["text"]) if spec else version["text"])
            return self.show(key, lambda: f"# {name} · version {version['version']} · {when}\n\n"+(body or "*reset to base*\n"))
        if verb == "open":
            def effective():
                text = lucy_settings.doc_layers(name)["effective"]
                return f"# {name} · effective\n\n"+(control.fenced("yaml", text) if spec else text)
            return self.show(key, effective)
        if verb == "diff":
            if layers.get("yours") is None:
                return sources.done(f"{name} has no personal override; e writes one")
            def diff():
                lines = control.prompt_lines(name, lucy_settings.doc_layers(name), "diff", 10000)[1:]
                return f"# {name} · base → yours\n\n"+control.fenced("diff", "\n".join(lines))
            return self.show(name, diff)
        if verb == "versions":
            if name in self.versions:
                del self.versions[name]
                return sources.done(f"{name}: versions closed")
            def listed():
                self.versions[name] = list(reversed(lucy_settings.doc_versions(name)))
                return f"{name}: {len(self.versions[name])} versions · u restores one"
            return self.submit(listed)
        if verb == "undo" and version is not None:
            if version.get("redacted"):
                return self.refuse("this version had secrets redacted when it was saved; it can't be restored")
            return self.confirm(f"Restore {name} to version {version['version']}?", self.restored, name, version)
        if verb == "undo":
            if layers.get("yours") is None:
                return self.refuse(f"{name} has no personal override: v lists versions, u restores one")
            return self.confirm(f"Reset your {name} {'to the repo default' if spec else 'prompt'} to base?", self.restored, name, None)
        if verb == "edit":
            return self.submit(lambda: sources.write_view(control.edit_copy_path("prompt", name), lucy_settings.doc_layers(name)["effective"]))
        return None

    def restored(self, name, version):
        said = control._restore(name, version) if version is not None else control._reset_prompt(name)
        self.versions.pop(name, None)
        return said

    def save(self, key, text):
        """The leaf pane saved the edit copy: through lucy_settings (validated, versioned)."""
        name, _ = self.find(key)
        return self.submit(control.save_text, "prompt", name, text) if name else sources.done("no prompt selected")


SECTION = Context()
