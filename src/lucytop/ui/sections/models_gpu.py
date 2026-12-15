"""Section 4, Models·GPU (design 28 §2.2): Track M's model servers with their models (models/jobs.py state() from the
stored readings, never a probe), then the GPU and memory against the load threshold.
Keys as plan 34's Models·GPU view had them, in the R grammar (each behind ⚠): ! (run) loads and s unloads the selected model
(models/actions.py light, as the owner: a load that would leave too little memory becomes a Decision); o starts a
stopped server (a command for Lazy) or stops a running one (a Decision, or a command); nothing runs before you decide."""
import lucytop.core.text as lucy_layout
import lucytop.models.jobs as lucy_model_jobs
import lucytop.ui.control as control
import lucytop.ui.sources as sources


def item_key(kind, r):
    return f"server:{r.get('id')}" if kind == "server" else f"model:{r.get('server')}/{r.get('name')}"


class ModelsGPU(sources.Base):
    name, index = "Models·GPU", 4
    verbs = ('open', 'run', 'stop', 'toggle')   # the verbs its rows act on: the console's footer hints (a click runs the key)

    def read(self):
        return sources.models_gpu()

    @staticmethod
    def items(data):
        return {item_key(kind, r): (kind, r) for kind, r in control.models_items(data)}

    def rows(self, data):
        if data is None or "error" in data:
            return []
        return list(self.items(data))+["gpu"]

    def lines(self, data, w, sel):
        if data is None:
            return [("loading…", "dim")]
        if "error" in data:
            return [(lucy_layout.fit(f"unavailable: {data['error']}", w), "bad")]
        out = [("Servers and models", "head")]
        for key, (kind, r) in self.items(data).items():
            text = (f"{r['id']:<12} {lucy_model_jobs.server_value(r)}" if kind == "server"
                    else f"  {r.get('name')}  {lucy_model_jobs.model_value(r)}")
            down = kind == "server" and not r.get("up")   # B66: an optional server nobody started is dim, not an error
            out.append(sources.pick(text, key == sel, w, ("dim" if lucy_model_jobs.not_running(r.get("error")) else "bad") if down else "norm"))
        if not data["servers"]:
            out.append(("  no model servers yet (probed: config/data/llm_providers.yaml bases, models.extra_ports, listening processes)", "dim"))
        out.append(("GPU and memory", "head"))
        gpu = [f"{k:<22} {lucy_model_jobs.percent(v)}" for k, v in data["gpu"].items()] or ["GPU                    no reading yet"]
        out.append(sources.pick(gpu[0], sel == "gpu", w))
        out += [(lucy_layout.fit("  "+line, w), "norm") for line in gpu[1:]]
        mem = data["memory"]
        out.append((lucy_layout.fit(f"  free + inactive        {lucy_model_jobs.gb(mem['free'])} of {lucy_model_jobs.gb(mem['total'])}"
                                    f" · load threshold {lucy_model_jobs.gb(mem['threshold'])}", w), "norm"))
        return out

    def view(self, data, key):
        if key == "gpu":
            return "# GPU and memory · view only\n\n"+"\n".join(lucy_model_jobs.report(data, "status")[len(data["servers"]) or 1:])+"\n"
        kind, r = self.items(data).get(key, (None, {}))
        if kind == "server":
            models = [f"- {m.get('name')}  {lucy_model_jobs.model_value(m)}" for k, m in control.models_items(data) if k == "model" and m.get("server") == r.get("id")]
            return f"# Model server {r['id']} · view only\n\n{lucy_model_jobs.server_value(r)}\n\n"+("\n".join(models) or "No models listed.")+"\n"
        if kind == "model":
            return f"# {r.get('server')} · {r.get('name')} · view only\n\n{lucy_model_jobs.model_value(r)}\n"
        return f"# {key}\n\nNot listed any more.\n"

    def step(self, verb, key, value=None):
        data = self.data or {}
        kind, r = self.items(data).get(key, (None, None)) if data and "error" not in data else (None, None)
        if verb in ("run", "stop"):
            if kind != "model":
                return self.refuse(f"{control.run_key()} and s act on a model: select a model under its server")
            if verb == "run":
                return self.confirm(f"Load {r['name']} on {r['server']} now? (a load that would leave too little memory becomes a Decision)",
                                    control._model_light, "load", r["server"], r["name"])
            return self.confirm(f"Unload {r['name']} from {r['server']} now?", control._model_light, "unload", r["server"], r["name"])
        if verb == "toggle":
            if kind != "server":
                return self.refuse("o starts or stops a server: select a server")
            what = "stop" if r.get("up") else "start"
            return self.confirm(f"{what.capitalize()} model server {r['id']}? (files a decision or a command for Lazy; nothing runs yet)",
                                control._model_heavy, what, r["id"])
        if verb == "open" and (kind is not None or key == "gpu"):
            return self.show(key, lambda: self.view(data, key))
        return None


SECTION = ModelsGPU()
