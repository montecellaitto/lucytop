"""Shared best-effort secret masking (no heavy imports)."""
import re




# Best-effort redaction before text reaches logs, recent.json or Claude.
_VALUE=r"(\"[^\"\n]*\"|'[^'\n]*'|[^\s\"',;}]+)"
SECRET_RULES=(
    # Authorization headers: keep the scheme, hide the credential.
    (re.compile(r"(?i)(authorization[\"']?\s*[:=]\s*[\"']?(?>(?:(?:bearer|basic|digest|token)\s+)?))(?!\[redacted\])[^\s\"',;}]+"),r"\1[redacted]"),
    (re.compile(r"(?i)\b(bearer\s+)(?!\[redacted\])[\w.~+/=-]+"),r"\1[redacted]"),
    # NAME=value, NAME: value and JSON/YAML keys, including GITHUB_TOKEN, DB_PASSWORD, client_secret.
    (re.compile(r"(?i)(?<![\w.-])([\w.-]*(?:password|passwd|passphrase|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|credentials?)[\w.-]*"
                r"[\"']?\s*[:=]\s*)(?!\d+(?:[\s,;}\"']|$))"+_VALUE),
     lambda m: m.group(1)+(m.group(2)[0]+"[redacted]"+m.group(2)[0] if m.group(2)[0] in "\"'" else "[redacted]")),
    # Prose: "password hunter2", "password is hunter2"; "the token is X". A closing quote or brace is never taken (JSON).
    # A quoted value keeps its quotes (also JSON-escaped \"…\"); a bare one never takes a backslash, so \" survives.
    (re.compile(r"(?i)\b(password|passwd|passphrase)((?>(?:\s+(?:is|was|=|:))?)\s+)(?!\[redacted\])"
                r"(?:(\\?\"|')(?!\3)[^\s\"',;}\\](?:(?!\3)[^\"\\\n])*\3|(\\?\"|')?[^\s\"',;}\\]+)"),
     lambda m: m.group(1)+m.group(2)+(m.group(3)+"[redacted]"+m.group(3) if m.group(3) else (m.group(4) or "")+"[redacted]")),
    (re.compile(r"(?i)\b(secret|token|api[_ -]?key)(\s+(?:is|was)\s+)(?!\[redacted\])[^\s\"',;}\\]+"),r"\1\2[redacted]"),
    # Credentials embedded in URLs.
    (re.compile(r"(?i)((?<![a-z0-9+.-])[a-z][a-z0-9+.-]*://[^\s/:@]+:)[^\s/@]+@"),r"\1[redacted]@"),
    # Recognizable token shapes.
    (re.compile(r"\b(?:sk-|gh[pousr]_|github_pat_|xox[abprs]-)[\w-]{8,}"),"[redacted]"),
    (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),"[redacted]"),
    (re.compile(r"\beyJ[\w-]+\.[\w-]+\.[\w-]+"),"[redacted]"),
)


def clean(value):
    text="".join(ch if ch.isprintable() else " " for ch in str(value))
    for pattern,replacement in SECRET_RULES:
        text=pattern.sub(replacement,text)
    return text
