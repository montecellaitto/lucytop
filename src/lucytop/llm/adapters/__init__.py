"""Provider adapters for the LLM gateway. Each declares its capabilities and builds its own argv; the sandbox flags
are a security boundary and stay in code, never in config."""

# The capability vocabulary, defined once: profiles' needs and adapters' caps use only these words.
CAPS = frozenset({"sessions", "tools", "mcp", "json", "stream", "local", "notools", "catalog"})


def tokens(tokens_in=None, tokens_out=None, cache_read=None):
    """A provider's reported token counts as {tokens_in, tokens_out, tokens_cache_read}: a count that is not a
    non-negative integer is None (NULL in llm_calls), and None when nothing was reported."""
    got = {k: v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None
           for k, v in (("tokens_in", tokens_in), ("tokens_out", tokens_out), ("tokens_cache_read", cache_read))}
    return got if any(v is not None for v in got.values()) else None


class Adapter:
    """A provider: name, caps (a subset of CAPS), available() -> (ok, reason), and either argv(prompt, model) -> list
    (a CLI) or request(prompt, payload, model) -> (url, body, headers) and parse(body) -> text (HTTP)."""
    name = ""
    caps = frozenset()
    http = False

    def available(self):
        raise NotImplementedError

    def usage(self, body):
        """The token counts an HTTP answer reports (see tokens()), or None."""
        return None

    def unwrap(self, raw):
        """(answer bytes, tokens or None): a CLI whose output wraps the answer in JSON unwraps it here."""
        return raw, None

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
