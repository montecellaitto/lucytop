"""Section 4, Models·GPU (design 28 §2.2): model servers, models, GPU and memory. Until Track M (model servers) merges,
sources.models_gpu() gives the GPU and memory readings the collector already stores and "no model servers yet"."""
import lucytop.core.text as lucy_layout
import lucytop.ui.control as control
import lucytop.ui.sources as sources

TITLES = {"gpu": "GPU", "memory": "Memory", "servers": "Model servers"}


def value(v):
    return f"{v:.0f}%" if isinstance(v, float) else str(v)


class ModelsGPU(sources.Base):
    name, index = "Models·GPU", 4

    def read(self):
        return sources.models_gpu()

    def rows(self, data):
        return [] if data is None else ["gpu", "memory", "servers"]

    def body(self, data, key):
        if key == "servers":
            servers = data.get("servers") or []
            return [str(s.get("name", s)) if isinstance(s, dict) else str(s) for s in servers] or [data.get("note") or "no model servers yet"]
        return [f"{k}: {value(v)}" for k, v in data.get(key) or ()] or ["no reading yet"]

    def lines(self, data, w, sel):
        if data is None:
            return [("loading…", "dim")]
        out = []
        for key in self.rows(data):
            body = self.body(data, key)
            out.append(sources.pick(f"{TITLES[key]:<14} {body[0]}", key == sel, w))
            out += [(lucy_layout.fit(" "*17+line, w), "norm") for line in body[1:]]
        if data.get("age") is not None:
            out.append((lucy_layout.fit(f"  read {control.age_text(data['age'])} ago", w), "dim"))
        return out

    def step(self, verb, key, value=None):
        if verb != "open" or key not in TITLES:
            return None
        data = self.data or {}
        return self.show(key, lambda: f"# {TITLES[key]} · view only\n\n"+"\n".join(f"- {line}" for line in self.body(data, key))+"\n")


SECTION = ModelsGPU()
