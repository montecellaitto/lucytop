"""Provider adapters for the LLM gateway. Each declares its capabilities and builds its own argv; the sandbox flags
are a security boundary and stay in code, never in config."""

# The capability vocabulary, defined once: profiles' needs and adapters' caps use only these words.
CAPS = frozenset({"sessions", "tools", "mcp", "json", "stream", "local", "notools", "catalog"})


class Adapter:
    """A provider: name, caps (a subset of CAPS), available() -> (ok, reason), argv(prompt, model) -> list."""
    name = ""
    caps = frozenset()

    def available(self):
        raise NotImplementedError

    def argv(self, prompt, model, *, cli=None):
        raise NotImplementedError
