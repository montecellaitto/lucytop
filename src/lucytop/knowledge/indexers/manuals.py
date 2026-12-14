"""The `manuals` indexer (design 26 §4.3): man pages, app Help Books, doc folders and Homebrew's installed packages,
all hard docs (true by source, versioned, never decayed), kind "manual".

- Man pages: the man roots come from what `man -w` prints (a search path, or page paths whose root is taken), MANPATH,
  and, as man itself does when MANPATH is unset, the man folders next to each PATH folder (<dir>/man, <dir>/../share/man,
  <dir>/../man); never a built-in list. Each man<section> folder's pages (name.section[.gz]) are found by a bounded walk,
  one per file (a page reached through two roots once). Rendered by `mandoc -T utf8` on the checked file (lucy_guard.run
  hands it over as /dev/fd/N), overstrike removed and masked (lucy_guard.clean), chunked by section: every chunk starts
  "name(section) SECTION", a long section is cut into about knowledge.chunk_tokens pieces. Version: mtime and size.
- Help Books: each app bundle's Contents/Resources/*.help, its English (en, English, Base) .lproj folder or else the
  first, HTML pages as text (html.parser, script and style dropped).
- Doc folders: knowledge.doc_dirs and the Homebrew prefix's share/doc (the prefix is where the brew found on PATH lives).
- Homebrew: `brew info --json=v2 --installed`, one doc per formula or cask (name, description, version, homepage)."""
import json
import os
import re
import shutil
from html.parser import HTMLParser
from pathlib import Path

import lucytop.core.config as lucy_config
import lucytop.knowledge.guard as lucy_guard
from lucytop.knowledge.indexers import apps as lucy_index_apps
from lucytop.knowledge.indexers.base import (chunk, chunk_markdown, folders, is_dir, pack, paragraphs, setting, stat,
                                             stopper, version, walk)

PAGE = re.compile(r"^(?P<name>.+)\.(?P<section>[0-9n][\w]*?)(?:\.gz)?$")   # ls.1, ssl.3ssl, Tcl.n, cp.1.gz
MAN_DIR = re.compile(r"^man[0-9n]\w*$")
SECTION = re.compile(r"^[A-Z][A-Z0-9 ,/&()'._-]*$")   # a man page heading: at column 0, upper case
DOC_SUFFIXES = ("", ".txt", ".md", ".markdown", ".rst", ".html", ".htm")
ENGLISH = ("en", "english", "base", "en_us", "en-us", "en_gb")
PACKAGE = re.compile(r"[\w.+@-]+")   # a Homebrew formula or cask name (python@3.12)


def _timeout():
    return float(setting("tool_timeout"))


def man_roots(report=None):
    """Man folders, in search order, from `man -w`, MANPATH and PATH (see the module doc); only existing folders, each
    real folder once."""
    found = []
    try:
        text = lucy_guard.run("man_w", timeout=_timeout())
    except (OSError, TimeoutError, lucy_guard.Refused):
        text = ""
        if report:
            report("man -w")
    for piece in re.split(r"[:\n]", text):
        piece = piece.strip()
        if not os.path.isabs(piece):
            continue
        parent = Path(piece).parent
        found.append(str(parent.parent) if MAN_DIR.match(parent.name) else piece)
    found += [p for p in os.environ.get("MANPATH", "").split(":") if os.path.isabs(p)]
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        if not os.path.isabs(folder):
            continue
        found += [os.path.join(folder, "man"), os.path.join(folder, "MAN")]
        if os.path.basename(folder.rstrip("/")) == "bin":
            up = os.path.dirname(folder.rstrip("/"))
            found += [os.path.join(up, "share", "man"), os.path.join(up, "man")]
    out, real = [], set()
    for root in found:
        if not is_dir(root):
            continue
        key = os.path.realpath(root)
        if key not in real:
            real.add(key)
            out.append(root)
    return out


def brew_prefix():
    """The Homebrew prefix: the folder above the bin holding the brew on PATH (never resolved), or None."""
    found = shutil.which("brew")
    return str(Path(found).parent.parent) if found else None


class _Text(HTMLParser):
    """Visible text of an HTML page: script, style and head-only parts dropped, block elements as paragraph breaks."""
    BLOCKS = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section", "article", "dt", "dd", "pre",
              "table", "ul", "ol", "blockquote"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.title, self._skip, self._in_title = [], "", 0, False

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "template"):
            self._skip += 1
        elif tag == "title":
            self._in_title = True
        elif tag in self.BLOCKS:
            self.parts.append("\n\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "template"):
            self._skip = max(0, self._skip-1)
        elif tag == "title":
            self._in_title = False
        elif tag in self.BLOCKS:
            self.parts.append("\n\n")

    def handle_data(self, data):
        if self._skip:
            return
        if self._in_title:
            self.title += data
        else:
            self.parts.append(data)


def html_text(text):
    """(title, text) of an HTML page."""
    parser = _Text()
    parser.feed(text)
    parser.close()
    body = "\n\n".join(" ".join(p.split()) for p in re.split(r"\n\s*\n", "".join(parser.parts)) if p.strip())
    return " ".join(parser.title.split()), body


def sections(text):
    """[(SECTION, text)] of a rendered man page; the header line (before the first heading) and a footer line (an
    unindented last line) are dropped. A page without headings is one section TEXT."""
    lines = text.rstrip("\n").split("\n")
    if lines and lines[-1].strip() and not lines[-1].startswith((" ", "\t")) and not SECTION.match(lines[-1].strip()):
        lines = lines[:-1]
    out, title, body = [], None, []
    for line in lines:
        if line and not line.startswith((" ", "\t")) and SECTION.match(line.rstrip()):
            if title is not None:
                out.append((title, "\n".join(body)))
            title, body = line.strip(), []
        elif title is not None:
            body.append(line)
    if title is not None:
        out.append((title, "\n".join(body)))
    if not out:
        out = [("TEXT", "\n".join(lines))]
    return [(t, "\n".join(l.strip() for l in b.split("\n")).strip()) for t, b in out]


class Manuals:
    name, kind, hard = "manuals", "manual", True

    def discover(self, stop=None, report=None):
        stopped = stopper(stop)
        yield from self._pages(stop, report)
        if not stopped():
            yield from self._help_books(stop)
        if not stopped():
            yield from self._doc_dirs(stop)
        if not stopped():
            yield from self._brew(report)

    def _pages(self, stop, report):
        inodes = set()
        for root in man_roots(report):
            for path in walk(root, stop, depth=2, descend=lambda p, level: level == 1 and bool(MAN_DIR.match(os.path.basename(p))),
                             files=lambda p: bool(PAGE.match(os.path.basename(p))) and MAN_DIR.match(os.path.basename(os.path.dirname(p)))):
                st = stat(path)
                if st is None or (st.st_dev, st.st_ino) in inodes or lucy_guard.path_text(path) is None:
                    continue
                inodes.add((st.st_dev, st.st_ino))
                m = PAGE.match(os.path.basename(path))
                yield {"id": f"man:{path}", "ref": path, "version": version(st), "path": path, "type": "man", "root": root,
                       "page": m["name"], "section": m["section"]}

    def _help_books(self, stop):
        for bundle in lucy_index_apps.bundles(stop):
            resources = os.path.join(bundle, "Contents", "Resources")
            for book in _subdirs(resources, ".help"):
                inner = os.path.join(book, "Contents", "Resources")
                langs = _subdirs(inner, ".lproj")
                chosen = [l for l in langs if Path(l).stem.lower() in tuple(lucy_config.get("knowledge.doc_languages", ENGLISH))] or langs[:1]
                for lang in chosen:
                    for path in walk(lang, stop, depth=lucy_config.number("knowledge.doc_depth", 4), files=lambda p: p.lower().endswith((".html", ".htm"))):
                        st = stat(path)
                        if st is None or lucy_guard.path_text(path) is None:
                            continue
                        yield {"id": f"help:{path}", "ref": path, "version": version(st), "path": path, "type": "help",
                               "app": Path(bundle).stem}

    def _doc_dirs(self, stop):
        roots = folders("doc_dirs")
        prefix = brew_prefix()
        if prefix:
            roots.append(os.path.join(prefix, "share", "doc"))
        for root in roots:
            if not is_dir(root):
                continue
            for path in walk(root, stop, depth=lucy_config.number("knowledge.doc_depth", 4), files=lambda p: Path(p).suffix.lower() in tuple(lucy_config.get("knowledge.doc_suffixes", DOC_SUFFIXES))):
                st = stat(path)
                if st is None or lucy_guard.path_text(path) is None:
                    continue
                yield {"id": f"doc:{path}", "ref": path, "version": version(st), "path": path, "type": "doc"}

    def _brew(self, report):
        if not brew_prefix():
            return
        try:
            text = lucy_guard.run("brew", timeout=_timeout())
        except (OSError, TimeoutError, lucy_guard.Refused):
            if report:
                report("brew")
            return
        if not text.strip():
            return
        try:
            info = json.loads(text)
        except ValueError:
            info = None
        if not isinstance(info, dict) or not all(isinstance(info.get(k) or [], list) for k in ("formulae", "casks")):
            if report:
                report("brew json")
            return
        for item in info.get("formulae") or []:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "")
            got = item.get("installed")
            installed = [i.get("version") for i in (got if isinstance(got, list) else []) if isinstance(i, dict)]
            versions = item.get("versions")
            stable = versions.get("stable") if isinstance(versions, dict) else None
            if PACKAGE.fullmatch(name) and not name.startswith("-"):
                yield {"id": f"brew:{name}", "ref": f"brew:{name}", "version": str(installed[-1] if installed else stable),
                       "type": "brew", "info": item}
        for item in info.get("casks") or []:
            if not isinstance(item, dict):
                continue
            token = str(item.get("token") or "")
            if PACKAGE.fullmatch(token) and not token.startswith("-"):
                yield {"id": f"cask:{token}", "ref": f"cask:{token}", "version": str(item.get("installed") or item.get("version")),
                       "type": "cask", "info": item}

    def read(self, src):
        return getattr(self, "_read_"+src["type"])(src)

    def _read_man(self, src):
        text = lucy_guard.clean(lucy_guard.run("mandoc", src["path"], timeout=_timeout(), root=src.get("root")))
        parts = [(t, b) for t, b in sections(text) if b]
        if not parts:
            return None
        label = f"{src['page']}({src['section']})"
        name = next((b for t, b in parts if t == "NAME"), "")
        title = f"{label} {' '.join(name.split())}".strip()[:200]
        chunks = [c for t, b in parts for c in pack(paragraphs(b), head=f"{label} {t}")]
        return {"kind": self.kind, "title": title, "meta": {"page": src["page"], "section": src["section"]}}, chunks

    def _read_help(self, src):
        title, text = html_text(lucy_guard.read(src["path"]).decode("utf-8", errors="replace"))
        title, text = lucy_guard.clean(title), lucy_guard.clean(text)   # masked after the entities are decoded
        if not text:
            return None
        return {"kind": self.kind, "title": f"{src['app']}: {title or Path(src['path']).stem}"[:200],
                "meta": {"app": src["app"]}}, chunk(text)

    def _read_doc(self, src):
        data = lucy_guard.read(src["path"])
        if b"\0" in data[:8192]:
            return None   # binary
        text = lucy_guard.clean(data)
        suffix = Path(src["path"]).suffix.lower()
        if suffix in (".html", ".htm"):
            title, text = html_text(data.decode("utf-8", errors="replace"))
            title, text = lucy_guard.clean(title), lucy_guard.clean(text)   # masked after the entities are decoded
            return {"kind": self.kind, "title": title or Path(src["path"]).name}, chunk(text)
        title = f"{Path(src['path']).parent.name}/{Path(src['path']).name}"
        return {"kind": self.kind, "title": title}, (chunk_markdown(text) if suffix in (".md", ".markdown") else chunk(text))

    def _read_brew(self, src):
        item = src["info"]
        lines = [f"{item.get('name')} (Homebrew formula)", f"Description: {item.get('desc') or ''}",
                 f"Installed version: {src['version']}", f"Homepage: {item.get('homepage') or ''}"]
        return {"kind": self.kind, "title": f"{item.get('name')} (brew)"}, chunk(lucy_guard.clean("\n".join(lines)))

    def _read_cask(self, src):
        item = src["info"]
        got = item.get("name")
        names = ", ".join(str(n) for n in (got if isinstance(got, list) else [got] if got else []))
        lines = [f"{item.get('token')} (Homebrew cask): {names}", f"Description: {item.get('desc') or ''}",
                 f"Installed version: {src['version']}", f"Homepage: {item.get('homepage') or ''}"]
        return {"kind": self.kind, "title": f"{names or item.get('token')} (brew cask)"}, chunk(lucy_guard.clean("\n".join(lines)))


def _subdirs(folder, suffix):
    """Folders directly in folder whose name ends with suffix (the guard's lexical check first), sorted."""
    if lucy_guard.never(folder):
        return []
    try:
        with os.scandir(folder) as found:
            names = sorted(e.name for e in found if e.name.lower().endswith(suffix))
    except OSError:
        return []
    out = []
    for name in names:
        path = os.path.join(folder, name)
        if not lucy_guard.never(path) and not os.path.islink(path) and is_dir(path):
            out.append(path)
    return out
