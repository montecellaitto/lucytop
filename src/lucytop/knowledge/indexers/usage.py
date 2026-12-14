"""The `usage` pass (design 26 §4.3, plan 29 Task 5, preflight F10/F14): scores the file map's rows (files.score), producing
no docs. A Pass in the registry, not an Indexer: run(db, stop) -> {seen, changed, removed, errors}.

score = w_spot · log1p(kMDItemUseCount) · aged(kMDItemLastUsedDate)       Spotlight: mdfind "used" per root, then mdls
                                                                          (those two attributes only, never text content)
      + w_journal · Σ aged(entry time)       journal entries (within usage.days) whose refs name the path, once per entry
      + w_shell · Σ aged(line time)          path tokens in ~/.zsh_history and $HISTFILE (never whole lines)
      + w_git · changes · aged(file mtime)   `git log --name-only --since` in repos the file map found
aged(t) halves every knowledge.usage.half_life_days. A weight of 0 skips its signal (no tool runs).

Only rows already in the file map are scored (so excluded and never-read paths never are), and every path a tool, the
journal or the history names is re-vetted by the guard's lexical check first. Tools run only through lucy_guard.run
(fixed argv, own process group, bounded time and output, an empty private cwd); mdls is asked for the use count and
last-used date only, and its output is parsed strictly (see spotlight_fields). The history is read through the guard (its last knowledge.max_file_kb when longer), masked
(lucy_guard.clean), and only then split into tokens; only path tokens are looked at and nothing of a line is stored.
A signal that fails (a missing tool, a store that cannot be read) is counted as an error and the others still count.
Scores are written in one short transaction at the end; a stopped pass writes nothing. The stop flag is checked
between signals and on every journal entry, history line, mdls call and git repo."""
import datetime
import math
import os
import re
import time
from collections import Counter, defaultdict

import lucytop.core.config as lucy_config
import lucytop.knowledge.guard as lucy_guard
import lucytop.knowledge.library as lucy_library
import lucytop.plane.journal as lucy_journal
from lucytop.knowledge.indexers.base import is_dir, setting, stopper

_ZSH = re.compile(r"^: (\d+):\d+;(.*)$")      # zsh extended history: ": <start>:<elapsed>;<command>"
_SPLIT = re.compile(r"[\s;|&<>()`'\"=]+")     # shell words, roughly: a path token never spans these
_FIELD = re.compile(r"(kMDItemUseCount|kMDItemLastUsedDate) += +(\S.*?)\s*")
_COUNT = re.compile(r"\d{1,9}")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} [+-]\d{4}")
HISTORY = "~/.zsh_history"


def _usage(key):
    return setting("usage."+key)


def aged(age, half_days):
    """1 for now (or the future), 0.5 one half-life ago, and so on."""
    return 0.5**(max(0.0, float(age))/(float(half_days)*86400))


def path_of(text, home=None):
    """An absolute, normalised path from a token or ref (~/ and file: forms too) that passes the guard's lexical
    check, else None."""
    text = str(text).strip().rstrip(",.:")
    if text.startswith("file://"):
        text = text[7:]
    elif text.startswith("file:"):
        text = text[5:]
    if text == "~" or text.startswith("~/"):
        text = (home or os.path.expanduser("~"))+text[1:]
    if not text.startswith("/") or "\0" in text:
        return None
    text = os.path.normpath(text)
    return None if lucy_guard.never(text) else text


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _strings(v)


def spotlight_fields(out):
    """(use count, last used time or None) from mdls output, strictly: only lines that are exactly
    `kMDItemUseCount = <digits>` or `kMDItemLastUsedDate = <date>` (or `(null)`) count; every other line is ignored, and
    a key seen twice voids the whole output (0, None). So no text, wherever it sits, can set a score."""
    seen = {}
    for line in out.split("\n"):
        found = _FIELD.fullmatch(line)
        if not found:
            continue
        key, value = found.groups()
        if key in seen:
            return 0, None
        seen[key] = value
    count, used = seen.get("kMDItemUseCount", ""), seen.get("kMDItemLastUsedDate", "")
    count = int(count) if _COUNT.fullmatch(count) else 0
    when = None
    if _DATE.fullmatch(used):
        try:
            when = datetime.datetime.strptime(used, "%Y-%m-%d %H:%M:%S %z").timestamp()
        except ValueError:
            when = None
    return count, when


class Usage:
    name = "usage"

    def run(self, db, stop, now=None):
        now = time.time() if now is None else float(now)
        stopped = stopper(stop)
        counts, scores = {"seen": 0, "changed": 0, "removed": 0, "errors": 0}, defaultdict(float)
        half = float(_usage("half_life_days"))
        for signal, weight in ((self.spotlight, "w_spot"), (self.journal, "w_journal"), (self.shell, "w_shell"),
                               (self.git, "w_git")):
            w = float(_usage(weight))
            if stopped():
                return counts
            if w <= 0:
                continue
            try:
                signal(db, now, w, half, scores, stopped, counts)
            except lucy_guard.Refused:
                pass
            except Exception:   # a missing tool, an unreadable store: this signal is lost for this pass, the rest count
                counts["errors"] += 1
        if stopped():
            return counts
        with lucy_library.write(db):
            db.execute("UPDATE files SET score=0 WHERE score IS NULL OR score<>0")
            for path, score in scores.items():
                db.execute("UPDATE files SET score=? WHERE path=?", (score, path))
            lucy_library.set_meta(db, "usage.done", now)
        counts["seen"] = counts["changed"] = len(scores)
        return counts

    @staticmethod
    def _row(db, path):
        return db.execute("SELECT kind, mtime FROM files WHERE path=?", (path,)).fetchone()

    def spotlight(self, db, now, w, half, scores, stopped, counts):
        timeout, found = float(setting("tool_timeout")), []
        for root in dict.fromkeys(os.path.normpath(os.path.expanduser(str(r))) for r in (setting("roots") or [])):
            if stopped():
                return
            if lucy_guard.never(root) or not is_dir(root):
                continue
            try:
                out = lucy_guard.run("mdfind", root, "used", timeout=timeout)
            except lucy_guard.Refused:
                continue
            except TimeoutError:
                counts["errors"] += 1
                continue
            for line in out.splitlines():
                path = path_of(line) if line.startswith("/") else None   # re-vetted: Spotlight's word is not the guard's
                if path and path not in found:
                    row = self._row(db, path)
                    if row and row[0] == "file":
                        found.append(path)
        for path in found[:max(0, int(_usage("spot_files")))]:
            if stopped():
                return
            try:
                out = lucy_guard.run("mdls", path, timeout=timeout)
            except lucy_guard.Refused:
                continue
            except TimeoutError:
                counts["errors"] += 1
                continue
            count, used = spotlight_fields(out)
            if count:
                scores[path] += w*math.log1p(count)*(aged(now-used, half) if used else 1.0)

    def journal(self, db, now, w, half, scores, stopped, counts):
        since = now-float(_usage("days"))*86400
        for item in lucy_journal.timeline(since, until=now, limit=max(0, int(_usage("journal_rows")))):
            if stopped():
                return
            paths = {p for p in map(path_of, _strings(item.get("refs"))) if p}
            for path in paths:
                if self._row(db, path):
                    scores[path] += w*aged(now-float(item["at"]), half)

    def shell(self, db, now, w, half, scores, stopped, counts):
        home, cap = os.path.expanduser("~"), int(setting("max_file_kb"))*1024
        files = [os.path.expanduser(str(lucy_config.get("knowledge.usage.history", HISTORY)))]+([os.path.expanduser(os.environ["HISTFILE"])] if os.environ.get("HISTFILE") else [])
        for file in dict.fromkeys(os.path.normpath(f) for f in files if os.path.isabs(f)):
            if stopped():
                return
            try:
                data = lucy_guard.read(file, tail=True)
            except lucy_guard.Refused:
                continue   # missing, or never-read
            if len(data) >= cap:   # the tail of a longer file: its first line is cut
                data = data.split(b"\n", 1)[1] if b"\n" in data else b""
            for line in lucy_guard.clean(data).split("\n"):   # masked first, then tokenised
                if stopped():
                    return
                found = _ZSH.match(line)
                age = now-int(found.group(1)) if found else 0.0
                words = _SPLIT.split(found.group(2) if found else line)
                for path in {p for p in (path_of(t, home) for t in words if t[:1] in ("/", "~")) if p}:
                    if self._row(db, path):
                        scores[path] += w*aged(age, half)

    def git(self, db, now, w, half, scores, stopped, counts):
        timeout = float(setting("tool_timeout"))
        since = datetime.datetime.fromtimestamp(now-float(_usage("days"))*86400, datetime.timezone.utc).strftime("%Y-%m-%d")
        repos = [os.path.dirname(p) for (p,) in db.execute(
            "SELECT path FROM files WHERE kind='dir' AND path LIKE '%/.git' ORDER BY COALESCE(mtime, 0) DESC LIMIT ?",
            (max(0, int(_usage("max_repos"))),))]
        for repo in repos:
            if stopped():
                return
            if lucy_guard.never(repo):
                continue
            try:
                out = lucy_guard.run("git", repo, since, timeout=timeout)
            except lucy_guard.Refused:
                continue
            except TimeoutError:
                counts["errors"] += 1
                continue
            changes = Counter(name.strip() for name in out.splitlines() if name.strip())
            for name, n in changes.items():
                if name.startswith("/"):
                    continue
                path = path_of(os.path.join(repo, name))
                if not path or not path.startswith(repo.rstrip(os.sep)+os.sep):
                    continue
                row = self._row(db, path)
                if row and row[0] == "file":
                    scores[path] += w*n*(aged(now-row[1], half) if row[1] is not None else 1.0)
