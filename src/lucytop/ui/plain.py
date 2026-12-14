"""Plain words for an error a view shows (owner beta B23): never a raw exception on screen. A known exception (by type
name anywhere in its class's MRO and a pattern on its message, ui.errors.known) maps to its sentence; anything else shows
ui.errors.generic and its details go to the log (<data folder>/ui.errors.log, masked, 0600, kept under log_kb)."""
import os
import re
import time
from string import Template

import lucytop.core.config as lucy_config


def _types(exc):
    return {c.__name__ for c in type(exc).__mro__}


def say(exc, where=""):
    """One plain line for exc (what happened and what to do); unknown ones are logged with where."""
    message = str(exc).strip().splitlines()[0] if str(exc).strip() else ""
    words = lucy_config.get("ui.errors")
    names = _types(exc)
    for rule in words.get("known") or []:
        if not names & set(str(rule.get("type", "")).split("|")):
            continue
        got = re.search(str(rule.get("match") or ""), message)
        if got:
            return _mask(Template(str(rule["say"])).safe_substitute(message=message, **got.groupdict()))
    log(exc, where)
    return Template(str(words["generic"])).safe_substitute(log=str(path()))


def path():
    return lucy_config.data_dir()/str(lucy_config.get("ui.errors.log"))


def _mask(text):
    try:
        import lucytop.plane.store as lucy_store
        return lucy_store.mask(text)
    except Exception:
        return text


def log(exc, where=""):
    """Append the masked details to the log (best effort, never raises); the old half goes when it passes log_kb."""
    try:
        file = path()
        lucy_config.private_folder(file.parent)
        cap = int(lucy_config.get("ui.errors.log_kb"))*1024
        if file.exists() and file.stat().st_size > cap:
            keep = file.read_bytes()[-cap//2:]
            file.write_bytes(keep)
        line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {where or '-'} {type(exc).__name__}: {_mask(str(exc))}\n"
        fd = os.open(file, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as out:
            out.write(line)
    except Exception:
        pass


_GLOSSARY = [None, []]   # (the ui.glossary value last compiled, [(pattern, plain)])


def template(text):
    """words() on a narrative template's own text only: every ${path} stays as written, so a value filled in later
    (a command, its args, a title) is shown exactly as it will run (fw3b review)."""
    import re
    return "".join(part if part.startswith("${") else words(part) for part in re.split(r"(\$\{[^}]*\})", str(text)))


def sentence(text):
    """words(), then the first letter up (a Why line after a swap starts in capitals)."""
    out = words(text)
    return out[:1].upper()+out[1:]


def words(text):
    """B45/B65: insider terms in plain words (ui.glossary: [regex, plain] pairs, first to last) for what a card or a
    list says to the owner; the raw details keep the original words. A bad pattern is skipped, never raised."""
    import re
    try:
        rules = lucy_config.get("ui.glossary") or []
    except Exception:
        return str(text)
    if _GLOSSARY[0] is not rules:
        compiled = []
        for rule in rules:
            try:
                compiled.append((re.compile(str(rule[0])), str(rule[1])))
            except (re.error, IndexError, TypeError):
                continue
        _GLOSSARY[:] = [rules, compiled]
    out = str(text)
    for pattern, plain in _GLOSSARY[1]:
        out = pattern.sub(plain, out)
    return re.sub(r"  +", " ", out) if out != text else out

