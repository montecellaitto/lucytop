"""Section 3, AI (design 28 §2.2): one row per role (lucy, luke, lazy, classify, summary, optimizer, librarian) with its
provider and model, fallbacks, available, paused or unavailable and why (B48); then the providers (availability, billing, 24 h usage) and the newest
calls (control.ai_data / ai_lines), and the model tiers (design 38 §4): each profile a task uses, its model and those
tasks (sources.model_tiers; = on its profile row sets the model), and the novelty gate's calls and skips today per gated task
(tasks.gate_counts), and self-modification's paired probe calls and tokens today against selfmod.probe_calls_per_day
(trial.probe_spend). Enter shows a role's prompt or a profile's context preview; = sets a profile's
model through lucy_settings."""
import lucytop.core.text as lucy_layout
import lucytop.lucy.panes as lucy_panes
import lucytop.lucy.settings as lucy_settings
import lucytop.ui.control as control
import lucytop.ui.sources as sources

ROLES = {"lazy_answer": "lazy", "lazy_classify": "classify", "log_summary": "summary", "optimize": "optimizer"}   # profile -> role word
VOICES = (("lucy", lucy_panes.LUCY, "Home, F4"), ("luke", lucy_panes.CONTROL, "Lucy Control, F9"))


class AI(sources.Base):
    name, index = "AI", 3
    verbs = ('open', 'set')   # the verbs its rows act on: the console's footer hints (a click runs the key)

    def read(self):
        return {"ai": control.ai_data(), "knowledge": sources.knowledge_data(), "tiers": sources._alone(sources.model_tiers)}

    @staticmethod
    def profiles(data):
        got = (data or {}).get("ai") or {}
        return [] if "error" in got else got.get("profiles") or []

    def rows(self, data):
        if data is None:
            return []
        return ["role:lucy", "role:luke"]+[f"profile:{p['name']}" for p in self.profiles(data)]+["role:librarian"]

    def lines(self, data, w, sel):
        if data is None:
            return [("loading…", "dim")]
        got = data.get("ai")
        out = [("Roles", "head")]
        off = got.get("offline") if isinstance(got, dict) and "error" not in got else None
        for word, key, where in VOICES:   # B48: their true state first (their provider answering unavailable)
            state = control.role_state([], dict(off, until=None)) if off else "available"   # a voice is never held
            text = f"{word:<10} {state} · Claude Code (interactive, not a gateway call) · {where} · prompt {lucy_panes.PROMPTS[key]}"
            out.append(sources.pick(text, sel == f"role:{word}", w, "bad" if off else "norm"))
        listed = control.ai_lines(got, max(1, w-11), -1)
        profiles = [line for line in listed if line[2] is not None]
        for p, (text, style, _) in zip(self.profiles(data), profiles):
            out.append(sources.pick(f"{ROLES.get(p['name'], p['name']):<10} {text.strip()}", sel == f"profile:{p['name']}", w,
                                    "bad" if style == "bad" else "norm"))
        if got is None or "error" in got:
            out += [(text, style) for text, style, _ in listed]
        librarian = sources.librarian_role(data.get("knowledge") or {}) or sources.NOT_AVAILABLE
        out.append(sources.pick(f"{'librarian':<10} {librarian}", sel == "role:librarian", w))
        tiers = data.get("tiers")
        if isinstance(tiers, list) and tiers:
            out.append(("Model tiers", "head"))
            for t in tiers:
                model = t["model"] or "default model (strongest)"
                out.append((lucy_layout.fit(f"  {t['profile']:<14} {t['provider']}/{model} · {', '.join(t['tasks'])}", w), "norm"))
        elif isinstance(tiers, dict) and "error" in tiers:
            out.append((lucy_layout.fit(f"Model tiers unavailable: {tiers['error']}", w), "bad"))
        gate = (got or {}).get("gate") if isinstance(got, dict) else None
        if gate:   # the novelty gate (plan 35 correction 10): background calls made and skipped as not novel, today
            out.append(("Novelty gate (today)", "head"))
            for task, n in sorted(gate.items()):
                out.append((lucy_layout.fit(f"  {task:<14} called {n['called']} · skipped {n['skipped']} (unchanged input)", w), "norm"))
        probes = (got or {}).get("probes") if isinstance(got, dict) else None
        if isinstance(probes, dict):   # self-modification's paired probes (knowledge/trial.py), their own line
            if "error" in probes:
                out.append((lucy_layout.fit(f"Self-modification probes unavailable: {probes['error']}", w), "bad"))
            else:
                over = probes["calls"] >= probes["budget"]
                out.append((lucy_layout.fit(f"Self-modification probes (today) {probes['calls']} calls · {probes['tokens']} "
                                            f"tokens · budget {probes['budget']} calls a day (selfmod.probe_calls_per_day)",
                                            w), "bad" if over and probes["budget"] else "norm"))
        start = next((i for i, line in enumerate(listed) if line[0] == "Providers"), len(listed))
        out += [(lucy_layout.fit(text, w), style) for text, style, _ in listed[start:]]
        return out

    def initial(self, verb, key):
        p = next((p for p in self.profiles(self.data) if f"profile:{p['name']}" == key), None)
        return None if verb != "set" or p is None else p["model"] or "null"

    def step(self, verb, key, value=None):
        word = key[5:] if str(key).startswith("role:") else None
        name = key[8:] if str(key).startswith("profile:") else None
        if verb == "open" and word in ("lucy", "luke"):
            prompt = lucy_panes.PROMPTS[dict((w, k) for w, k, _ in VOICES)[word]]
            return self.show(key, lambda: lucy_settings.doc_layers(prompt)["effective"])
        if verb == "open" and name:
            return self.show(key, lambda: control._preview(name))
        if verb == "set" and name:
            if value is None:
                return sources.done("= types the model name")
            path = f"llm.profiles.{name}.model"
            return self.submit(lambda: f"saved {path} = {control.show(lucy_settings.set_value(f'lucytop.yaml:{path}', value)['value'])}")
        if verb == "set":
            return sources.done("= sets a profile's model ("+", ".join(ROLES.get(p["name"], p["name"]) for p in self.profiles(self.data))+")")
        if verb == "open" and word == "librarian":
            return self.show(key, lambda: sources.knowledge_view("librarian"))
        return None


SECTION = AI()
