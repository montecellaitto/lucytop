"""Provider adapters for the LLM gateway. Each declares its capabilities and builds its own argv; the sandbox flags
are a security boundary and stay in code, never in config."""

# The capability vocabulary, defined once: profiles' needs and adapters' caps use only these words.
CAPS = frozenset({"sessions", "tools", "mcp", "json", "stream", "local", "notools", "catalog"})


class Adapter:
    """A provider: name, caps (a subset of CAPS), available() -> (ok, reason), and either argv(prompt, model) -> list
    (a CLI) or request(prompt, payload, model) -> (url, body, headers) and parse(body) -> text (HTTP)."""
    name = ""
    caps = frozenset()
    http = False

    def available(self):
        raise NotImplementedError

    def caps_for(self, model):
        """The capabilities with this model (an HTTP server may know more per model); never more than CAPS."""
        return self.caps

    def argv(self, prompt, model, *, cli=None):
        raise NotImplementedError


class NotInstalled(Adapter):
    """A registry entry whose adapter is a plugin that is not installed (plan 20 Task 4 replaces it when one is)."""

    def __init__(self, name):
        self.name = name

    def available(self):
        return False, "plugin not installed"
