"""Section 9, Stacks (plan 42 T10; design 41): the voices' library in one place, for the owner to see and steer.

Rows, each bound by its key: the folder (Enter: its status), Recent changes (who, what, age; Enter on a change shows its
diff in the leaf), then one heading row per stack (kind) with its page rows (title, who changed it last, age, fixed,
a set, "on her own" for a voice's unasked change, local-only). / finds among pages and changes. Enter opens a page in
the leaf: its fixed text marked, and "Referenced by" and "In sets" computed now from the pages' own text (and the
mind's mentions for memories), never stored. e edits a page in $EDITOR in a new terminal window (lucytop.py --stacks
edit: the edit is written as the owner's when the editor exits, a hand edit on disk first kept as the owner's). L adds
the page to a set (typed name; a new set page when the name is new). r reverts a change (the librarian's newest:
stacktidy.revert, the cohere one-key revert; any other: the page's text before that change) and F archives a page
(a move, never a delete), each behind ⚠. Every write here is the owner's through the door `control` (`--stacks`:
`cli`), so stacks.write records its fixed text as the owner's (record_fixed). Every row is owner-only: a voice never
confirms a ⚠ here. All reads and writes run on the console's pool.

The owner's doors (shared with cli.py's --stacks): revert_change, archive_page, make_set, edit_page; each journals the
act (source control or user) and publishes its stack.* event, which the librarian re-indexes on."""
import datetime
import os
import re
import shlex
import subprocess
import time

import lucytop.core.config as lucy_config
import lucytop.core.keys as lucy_keys
import lucytop.core.text as lucy_layout
import lucytop.ui.control as control
import lucytop.ui.sources as sources
import lucytop.storage.message as lucy_message

FOLDER, CHANGES = "folder", "changes"
CHANGE, KIND, PAGE = "change:", "kind:", "page:"
DOORS = {"control": "control", "cli": "user"}   # owner door -> the journal source its acts go under
MANAGED = ("kind", "created", "updated", "autonomous")   # front matter stacks.write sets itself: an edit never passes them


def _st():
    import lucytop.knowledge.stacks as lucy_stacks
    return lucy_stacks


def _git():
    import lucytop.knowledge.stackgit as lucy_stackgit
    return lucy_stackgit


def _key(verb):
    return lucy_keys.key_for("control", verb) or "?"


def _when(stamp):
    """Seconds since the epoch of a front-matter at ("2026-12-14T10:00:00Z") or a git date (ISO), else None."""
    try:
        text = str(stamp).replace("Z", "+00:00")
        return datetime.datetime.fromisoformat(text).timestamp()
    except (TypeError, ValueError):
        return None


def _age(at, now):
    return "?" if at is None else control.age_text(now-at)


def _setting(key, default, top):
    try:
        return max(1, min(int(lucy_config.number(key, default)), top))
    except (TypeError, ValueError):
        return default


# ---- reading (on the pool) ---------------------------------------------------------------------------------------------
def _walk(top, depth):
    """.md pages under top: no symlink followed, no dot name, at most depth folders down."""
    queue = [(top, 0)]
    while queue:
        folder, level = queue.pop(0)
        try:
            with os.scandir(folder) as found:
                entries = sorted(found, key=lambda e: e.name)
        except OSError:
            continue
        for entry in entries:
            if entry.name.startswith(".") or entry.is_symlink():
                continue
            if entry.is_dir(follow_symlinks=False):
                if level+1 < depth:
                    queue.append((entry.path, level+1))
            elif entry.name.endswith(".md") and entry.is_file(follow_symlinks=False):
                yield entry.path


def pages_data(most=None):
    """{"root", "kinds": [(kind, [page])], "more"}: every page per stack (archive/ left out), at most stacks.control.pages,
    each {rel, title, id, by, at, fixed, members, refs, autonomous, local}. Never makes the folder."""
    st = _st()
    given = st._given()
    if not given.is_dir():
        return {"root": str(given), "kinds": [], "more": 0, "missing": True}
    root = st.folder()
    most = most or _setting("stacks.control.pages", 400, 20000)
    depth = max(1, int(lucy_config.number("stacks.index.max_depth", 8)))
    kinds, count, more = [], 0, 0
    for kind in st.kinds():
        pages = []
        for path in _walk(os.path.join(root, kind), depth):
            if count >= most:
                more += 1
                continue
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            try:
                page = st.read(rel)
            except (OSError, st.Refused):
                continue
            count += 1
            meta = page.meta
            stamp = meta.get("updated") if isinstance(meta.get("updated"), dict) else {}
            title = meta.get("title") if isinstance(meta.get("title"), str) and meta["title"].strip() else rel.rsplit("/", 1)[-1][:-3]
            members = [m for m in meta.get("members") or () if isinstance(m, str)] if isinstance(meta.get("members"), list) else []
            pages.append({"rel": rel, "title": " ".join(title.split()), "id": meta.get("id") if isinstance(meta.get("id"), str) else None,
                          "by": str(stamp.get("by") or "by hand"), "at": _when(stamp.get("at")),
                          "fixed": meta.get("fixed") is True or bool(st.fixed_spans(page.body)), "members": members,
                          "refs": [r for r in st.wikilinks(page.body) if r.startswith(("stack:", "set:", "memory:"))],
                          "autonomous": meta.get(st.AUTONOMOUS) is True, "local": not st.cloud_ok(rel, meta)})
        kinds.append((kind, pages))
    return {"root": str(root), "kinds": kinds, "more": more}


def _subject(entry):
    """A commit subject without its "<who>: " prefix."""
    return entry.subject.split(": ", 1)[1] if entry.subject.startswith(entry.author+": ") else entry.subject


def changes_data(n=None):
    """{"rows": [{sha, by, at, what, rel, paths, archived}], "why"}: the newest stacks.control.changes commits (why says
    when there are none to show: no folder, no git)."""
    st, git = _st(), _git()
    if not st._given().is_dir():
        return {"rows": [], "why": "no Stacks folder yet: the first page makes it"}
    why = git.status()
    if why:
        return {"rows": [], "why": why}
    rows = []
    for entry, paths in git.changes(n or _setting("stacks.control.changes", 20, git.LOG_CAP)):
        pages = [p for p in paths if p.endswith(".md")]
        if not pages:
            continue
        live = [p for p in pages if not p.startswith(st.ARCHIVE+"/")]
        rows.append({"sha": entry.sha, "by": entry.author, "at": _when(entry.at), "what": _subject(entry),
                     "rel": (live or pages)[0], "paths": pages, "archived": len(live) < len(pages)})
    return {"rows": rows, "why": ""}


def status_text():
    """--stacks status and the folder row's leaf: the folder, versioning, pages per stack and the newest change."""
    st, git = _st(), _git()
    given = st._given()
    lines = [f"Stacks folder {given}" + ("" if given.is_dir() else " (not made yet: the first page makes it)")]
    lines.append("versions: " + (git.status() or "git (every change is a commit; r reverts one)"))
    if given.is_dir():
        got = pages_data(20000)
        lines += [f"  {kind:<13} {len(pages)} page{'' if len(pages) == 1 else 's'}" for kind, pages in got["kinds"]]
        newest = changes_data(1)["rows"]
        if newest:
            c = newest[0]
            lines.append(f"newest change {c['sha'][:12]} by {c['by']} {_age(c['at'], time.time())} ago: {c['what']}")
    return "\n".join(lines)


def log_text(path=None, n=None):
    """--stacks log [PATH]: the newest changes, for one page when path is given."""
    st, git = _st(), _git()
    if not st._given().is_dir():
        return "no Stacks folder yet"
    why = git.status()
    if why:
        return why
    now = time.time()
    if path:
        entries = [(e, [st.ref(path)+".md"]) for e in git.log(st.ref(path)+".md", n or _setting("stacks.control.changes", 20, git.LOG_CAP))]
    else:
        entries = git.changes(n or _setting("stacks.control.changes", 20, git.LOG_CAP))
    out = [f"{e.sha[:12]}  {_age(_when(e.at), now):>4}  {e.author:<9} {_subject(e)}  [{', '.join(paths)}]" for e, paths in entries]
    return "\n".join(out) or "no changes yet"


# ---- the owner's doors (Control: "control"; the CLI: "cli") -------------------------------------------------------
def _door(door):
    import lucytop.knowledge.selfmod as lucy_selfmod
    if door not in ("control", "cli") or door not in lucy_selfmod.OWNER_DOORS:
        raise _st().Refused(f"only the owner's doors (control, cli) act here, not {door!r}")
    return door


def _owner_act(topic, door, ref, **record):
    """Journal the owner's act (source control or user) and publish its stack.* event (the librarian re-indexes)."""
    import lucytop.knowledge.grammar as lucy_grammar
    import lucytop.plane.journal as lucy_journal
    import lucytop.plane.store as lucy_store
    record = {"by": "You", "voice": "owner", "ref": ref, "kind": ref.split("/")[0], "own": "", **record}
    with lucy_store.connect() as db:
        with db:
            lucy_journal.record_now(db, DOORS[door], "action", lucy_grammar.say(topic, record),
                                    refs={"stack": ref, "act": topic, "by": "owner", "door": door})
            lucy_store.publish(db, topic, "owner", record, commit=False, src=lucy_message.door(door))


def revert_change(rel, sha, door):
    """Revert one change to page rel: the librarian's newest change goes back exactly to the page before it
    (stacktidy.revert, the cohere one-key revert); any other change puts back the page's text before it (later
    changes too), as a new owner commit. Returns what to say."""
    import lucytop.knowledge.stacktidy as lucy_stacktidy
    st, git = _st(), _git()
    _door(door)
    ref = st.ref(rel)
    rel = ref+".md"
    if ref.startswith(st.ARCHIVE+"/"):
        raise st.Refused("archived pages are read-only (archive is a move, never a write)")
    entries = git.log(rel, git.LOG_CAP)
    at = next((i for i, e in enumerate(entries) if e.sha.startswith(str(sha))), None)
    if at is None:
        raise st.Refused(f"{str(sha)[:12]} is not a change to {ref}")
    if at == 0 and entries[0].author == lucy_stacktidy.AUTHOR:
        made = lucy_stacktidy.revert(rel, by=door)
    elif at+1 >= len(entries):
        raise st.Refused(f"{ref} began with this change: {_key('forget')} archives the page instead")
    else:
        made = git.revert(rel, entries[at+1].sha, by=door)
    if made is None:
        return f"{ref} already has the text from before {str(sha)[:12]}"
    _owner_act("stack.revert", door, ref, commit=str(made)[:12], why=f"revert {str(sha)[:12]}")
    return f"reverted {ref}: {entries[at].author}'s change {str(sha)[:12]} undone (commit {str(made)[:12]})"


def archive_page(rel, door):
    """Put page rel away as the owner's: moved to archive/<kind>/ (never deleted). Returns what to say."""
    st = _st()
    _door(door)
    ref = st.ref(rel)
    dest = st.archive(ref+".md", author=st.OWNER, why=f"archive {ref} (the owner, {door})")
    to = st.ref(dest)
    _owner_act("stack.archive", door, ref, to=to)
    return f"archived {ref} (kept as {to})"


def _slug(name):
    slug = re.sub(r"[^a-z0-9]+", "-", str(name or "").lower()).strip("-")[:80]
    if not slug:
        raise _st().Refused("a set needs a name with a letter or a digit")
    return slug


def _give_id(rel, door):
    """Page rel's id, written once as the owner's when a hand-written page has none yet."""
    st = _st()
    page = st.read(rel)
    if not (isinstance(page.meta.get("id"), str) and st.MEMBER.fullmatch("stack:"+page.meta["id"])):
        st.write(rel, page.body, {}, author=st.OWNER, base=page.sha, why=f"give {st.ref(rel)} its id", door=door)
        page = st.read(rel)
    return page.meta["id"]


def make_set(rel, name, door):
    """Add page rel to the set named name (sets/<slug>): the set page is made when new, else rel joins its members. The
    owner's set (written by an owner door, so its members are recorded and count as facts). Returns what to say."""
    st = _st()
    _door(door)
    if "sets" not in st.kinds():
        raise st.Refused("sets is not one of stacks.kinds")
    ref = st.ref(rel)
    if ref.startswith(st.ARCHIVE+"/"):
        raise st.Refused("an archived page joins no set")
    title = " ".join(str(name).split())
    target = f"sets/{_slug(title)}.md"
    if target == ref+".md":
        raise st.Refused("a set never contains itself")
    member = ("set:" if ref.startswith("sets/") else "stack:")+_give_id(ref+".md", door)
    try:
        page = st.read(target)
    except FileNotFoundError:
        page = None
    if page is None:
        meta, body, base = {"title": title, "members": [member]}, f"# {title}\n", ""
    else:
        members = [m for m in page.meta.get("members") or () if isinstance(m, str)] if isinstance(page.meta.get("members"), list) else []
        if member in members:
            return f"{ref} is in {st.ref(target)} already"
        meta, body, base = {"members": members+[member]}, page.body, page.sha
    why = f"add {ref} to the set {st.ref(target)}"
    st.write(target, body, meta, author=st.OWNER, base=base, why=why, door=door)
    _owner_act("stack.write", door, st.ref(target), why=why)
    return f"{'made the set' if page is None else 'added to'} {st.ref(target)}: {ref}"


def edit_copy(rel):
    """The private working copy $EDITOR edits for page rel: <data folder>/stacks_edit/<kind>__<slug>.md."""
    return lucy_config.data_dir()/"stacks_edit"/(rel.replace("/", "__"))


def _edited_meta(old, new):
    """The front matter to pass stacks.write for an edit: what changed among the fields it keeps (removed ones None); a
    new or changed field Stacks does not keep is passed too, so the write refuses it with its own reason."""
    st = _st()
    out = {}
    for k, v in new.items():
        if k in MANAGED or (k not in st.FIELDS and old.get(k) == v) or (k == "id" and old.get("id") == v):
            continue
        if old.get(k) != v or k not in old:
            out[k] = v
    for k in old:
        if k in st.FIELDS and k not in MANAGED and k != "id" and k not in new:
            out[k] = None
    return out


def edit_page(rel, door, run=subprocess.run, env=None):
    """--stacks edit (Control's e opens it in a new terminal window): $EDITOR on a private copy of page rel; when the
    editor exits, the copy is written as the owner's (stacks.write with door: masked, checked, committed, its fixed text
    recorded) and stack.write published. An uncommitted hand edit on disk is first kept as the owner's commit. A refused
    write keeps the copy and names it. Returns what to say."""
    import lucytop.knowledge.stacktidy as lucy_stacktidy
    st = _st()
    _door(door)
    ref = st.ref(rel)
    rel = ref+".md"
    if ref.startswith(st.ARCHIVE+"/"):
        raise st.Refused("archived pages are read-only (archive is a move, never a write)")
    st.read(rel)   # FileNotFoundError: no such page
    kept = lucy_stacktidy.keep_hand_edit(rel)   # the owner's hand edit on disk, adopted before the editor opens
    page = st.read(rel)
    copy = edit_copy(rel)
    lucy_config.private_folder(copy.parent)
    lucy_config.write_private(copy, st.render(page.meta, page.body))
    env = os.environ if env is None else env
    editor = env.get("EDITOR") or str(lucy_config.get("ui.control.editor") or "nano")
    run([*shlex.split(editor), str(copy)])
    meta, body = st.parse(copy.read_text(encoding="utf-8"))
    changes = _edited_meta(page.meta, meta)
    if not changes and body.rstrip("\n") == page.body.rstrip("\n"):
        if kept:   # the hand edit is the owner's: its fixed text recorded through this door
            root, parts = st._confined(rel)
            st.record_fixed(rel, root.joinpath(*parts).read_bytes(), door)
            _owner_act("stack.write", door, ref, why="your hand edit, kept")
            return f"kept your hand edit to {ref}"
        return f"{ref} unchanged"
    try:
        st.write(rel, body, changes, author=st.OWNER, base=page.sha, why=f"edited {ref} by hand", door=door)
    except st.Refused as exc:
        raise st.Refused(f"{exc} (your copy is kept: {copy})") from None
    _owner_act("stack.write", door, ref, why="edited by hand")
    return f"saved {ref}"


# ---- the leaf documents ------------------------------------------------------------------------------------------------
def _titles(data):
    """{"stack:<id>" | "set:<id>": (ref, title)} of the pages read."""
    out = {}
    for kind, pages in (data or {}).get("kinds") or ():
        for p in pages:
            if p["id"]:
                out["stack:"+p["id"]] = out["set:"+p["id"]] = (p["rel"][:-3], p["title"])
    return out


def backlinks(rel, data):
    """("Referenced by", "In sets") of page rel, computed now: the pages whose text names it ([[stack:<id>]]) and the
    sets listing it, from what was read, plus memories that mention it (the mind's open mention edges)."""
    page = next((p for _, pages in (data or {}).get("kinds") or () for p in pages if p["rel"] == rel), None)
    ids = {"stack:"+page["id"], "set:"+page["id"]} if page and page["id"] else set()
    refs, sets = [], []
    for _, pages in (data or {}).get("kinds") or ():
        for p in pages:
            if p["rel"] != rel and ids & set(p["refs"]):
                refs.append(f"{p['rel'][:-3]} · {p['title']}")
            if p["rel"] != rel and ids & set(p["members"]):
                sets.append(f"{p['rel'][:-3]} · {p['title']}")
    try:
        import lucytop.knowledge.mind as lucy_mind
        if lucy_mind.path().exists():
            mind = lucy_mind.Mind(db=lucy_mind.connect())
            try:
                got = mind.backlinks("stack:"+rel)
                refs += [f"{n} · {mind.label(n)}" for n in got["referenced_by"] if str(n).startswith("memory:")]
            finally:
                mind.close()
    except Exception:
        pass
    return refs, sets


def page_view(rel, data):
    """Enter on a page: its title, path, who changed it, the fixed text marked, its members (a set), the body, then the
    computed "Referenced by" and "In sets". A local-only page carries the local-only mark (never sent to a cloud voice)."""
    st = _st()
    page = st.read(rel)
    meta, now = page.meta, time.time()
    stamp = lambda f: meta.get(f) if isinstance(meta.get(f), dict) else {}
    title = meta.get("title") if isinstance(meta.get("title"), str) else rel.rsplit("/", 1)[-1][:-3]
    local = not st.cloud_ok(rel, meta)
    out = ([f"> {st.LOCAL_MARK} kept local: this page never goes to a cloud model", ""] if local else [])
    out += [f"# {title}", "", f"`{rel[:-3]}` · made by {stamp('created').get('by') or 'hand'} · changed by "
            f"{stamp('updated').get('by') or 'hand'} {_age(_when(stamp('updated').get('at')), now)} ago"
            + (" · on her own" if meta.get(st.AUTONOMOUS) is True and stamp('updated').get('by') == "lucy" else
               " · on his own" if meta.get(st.AUTONOMOUS) is True and stamp('updated').get('by') == "luke" else ""), ""]
    spans, recorded = st.fixed_spans(page.body), st.fixed_recorded(rel)
    if meta.get("fixed") is True or spans:
        mine = bool(recorded & set(st.fixed_hashes(meta, page.body)))
        what = "The whole page is fixed" if meta.get("fixed") is True else f"{len(spans)} fixed block{'' if len(spans) == 1 else 's'}"
        out += [f"**{what}: the owner's hard truth** — " + ("recorded as yours" if mine else
                "not recorded yet: save it once through Control (e) or --stacks edit"), ""]
        out += [f"> fixed: {' '.join(s.split())[:200]}" for s in spans]+([""] if spans else [])
    titles = _titles(data)
    members = meta.get("members") if isinstance(meta.get("members"), list) else []
    if members:
        out += ["## Members", ""]+[f"- {m}" + (f" · {titles[m][1]}" if m in titles else "") for m in members]+[""]
    out += ["## Page", "", page.body.rstrip("\n"), ""]
    refs, sets = backlinks(rel, data)
    out += ["## Referenced by", ""]+([f"- {r}" for r in refs] or ["- nothing yet"])+[""]
    out += ["## In sets", ""]+([f"- {s}" for s in sets] or [f"- none yet · {_key('make_set')} adds it to one"])+[""]
    if local:
        out += [f"> {st.LOCAL_MARK}"]
    return "\n".join(out)+"\n"


def change_view(row):
    """Enter on a change: who, when, what, and its diff (git show of the page it touched)."""
    git = _git()
    path = next((p for p in row["paths"] if p != row["rel"]), row["rel"]) if row["archived"] else row["rel"]
    head = (f"# Change {row['sha'][:12]} · {row['rel'][:-3]}\n\n{row['by']} · {_age(row['at'], time.time())} ago · "
            f"{row['what']}\n\n")
    try:
        diff = git.show(row["sha"], path)
    except Exception as exc:
        diff = f"(the diff could not be read: {exc})"
    if not any(_change_local(p) for p in row["paths"] or [row["rel"]]):
        return head+control.fenced("diff", diff)
    st = _st()
    return (f"> {st.LOCAL_MARK} kept local: this change touches a page that never goes to a cloud model\n\n"+head
            +control.fenced("diff", diff)+f"\n> {st.LOCAL_MARK}\n")


def _change_local(path):
    """True when a changed path is kept local: not cloud_ok, or its meta can't be read (archived, gone): fail closed."""
    st = _st()
    try:
        return not st.cloud_ok(path, st.read(path).meta)
    except Exception:
        return True


def kind_view(kind, pages):
    lines = [f"# {kind} · {len(pages)} page{'' if len(pages) == 1 else 's'}", ""]
    lines += [f"- {p['rel'][:-3]} · {p['title']} · {p['by']}" for p in pages] or ["Nothing here yet."]
    return "\n".join(lines)+"\n"


# ---- the section ----------------------------------------------------------------------------------------------------
class Stacks(sources.Base):
    name, index = "Stacks", 9
    verbs = ('open', 'edit', 'find', 'make_set', 'revert', 'forget')   # the footer's chips (a click presses the key)
    labels = {"forget": "archive"}   # the chips' words here: F puts a page away (archive, never a delete)

    def __init__(self):
        super().__init__()
        self.filter = ""

    def read(self):
        return {"pages": sources._alone(pages_data), "changes": sources._alone(changes_data), "now": time.time()}

    # rows
    def _hit(self, *texts):
        needle = self.filter.strip().lower()
        return not needle or any(needle in str(t or "").lower() for t in texts)

    def blocks(self, data, w):
        now, out = data.get("now") or time.time(), []
        pages, changes = data.get("pages") or {}, data.get("changes") or {}
        if "error" in pages:
            head = f"Stacks     unavailable: {pages['error']}"
        else:
            count = sum(len(p) for _, p in pages.get("kinds") or ())
            head = (f"Stacks     {count} page{'' if count == 1 else 's'}" + (f" (+{pages['more']} more)" if pages.get("more") else "")
                    + (" · not made yet" if pages.get("missing") else "") + f" · {pages.get('root', '?')}")
        out.append((FOLDER, [lucy_layout.fit(head, w-2)]))
        rows = [] if "error" in changes else [c for c in changes.get("rows") or () if self._hit(c["by"], c["what"], c["rel"])]
        why = changes.get("error") or changes.get("why")
        out.append((CHANGES, [lucy_layout.fit("Recent changes" + (f"  {why}" if why else f"  {len(rows)} · Enter shows one's diff"), w-2)]))
        for c in rows:
            what = f"archived {c['rel'][:-3]}" if c["archived"] else c["what"]
            out.append((f"{CHANGE}{c['sha'][:12]}:{c['rel']}",
                        [lucy_layout.fit(f"  {_age(c['at'], now):>4}  {c['by']:<9} {what} · {c['rel'][:-3]}", w-2)]))
        for kind, group in pages.get("kinds") or ():
            shown = [p for p in group if self._hit(p["title"], p["rel"], p["by"])]
            if not shown:   # an empty stack (or none matching /) takes no line; the folder row counts every page
                continue
            out.append((KIND+kind, [lucy_layout.fit(f"{kind} ({len(group)})", w-2)]))
            for p in shown:
                marks = [m for m, on in (("fixed", p["fixed"]), ("set", bool(p["members"])), ("local only", p["local"]),
                                         ({"lucy": "on her own", "luke": "on his own"}.get(p["by"], ""), p["autonomous"])) if on and m]
                out.append((PAGE+p["rel"], [lucy_layout.fit(f"  {p['title']} · {p['by']} {_age(p['at'], now)}"
                                                            + "".join(f" · {m}" for m in marks), w-2)]))
        return out

    def rows(self, data):
        return [] if data is None else [key for key, _ in self.blocks(data, 80)]

    def lines(self, data, w, sel):
        if data is None:
            return [("loading…", "dim")]
        out = [sources.pick(line, key == sel and i == 0, w) for key, group in self.blocks(data, w) for i, line in enumerate(group)]
        return out+([(f"  / {self.filter}", "dim")] if self.filter else [])

    @staticmethod
    def owner_only(key):
        """Every row: what acts here is the owner's door (control); a voice never confirms a ⚠ here."""
        return key is not None

    # lookups on what was last read
    def change(self, key):
        rows = (((self.data or {}).get("changes") or {}).get("rows")) or ()
        return next((c for c in rows if isinstance(key, str) and key == f"{CHANGE}{c['sha'][:12]}:{c['rel']}"), None)

    def page(self, key):
        if not isinstance(key, str) or not key.startswith(PAGE):
            return None
        return next((p for _, pages in ((self.data or {}).get("pages") or {}).get("kinds") or () for p in pages
                     if PAGE+p["rel"] == key), None)

    def initial(self, verb, key):
        if verb == "find":
            return self.filter
        if verb == "make_set" and self.page(key) is not None:
            return ""
        return None

    # verbs
    def step(self, verb, key, value=None):
        key = "" if key is None else str(key)
        if verb == "find":
            self.filter = value or ""
            return sources.done(f"filter: {self.filter}" if self.filter else "filter cleared")
        page, change = self.page(key), self.change(key)
        if verb == "revert":
            if change is None and page is not None:   # a page row: its newest change
                change = next((c for c in (((self.data or {}).get("changes") or {}).get("rows") or ())
                               if c["rel"] == page["rel"] and not c["archived"]), None)
                if change is None:
                    return self.refuse(f"no recent change to {page['rel'][:-3]} listed: Enter a change row to revert it")
            if change is None:
                return self.refuse(f"{_key('revert')} reverts on a change row (Recent changes) or a page row")
            if change["archived"]:
                return self.refuse(f"this change put {change['rel'][:-3]} away; it is kept under archive/")
            how = ("the page goes back exactly to before the librarian's change" if change["by"] == "librarian" else
                   "the page goes back to its text before this change (later changes too)")
            return self.confirm(f"Revert {change['rel'][:-3]}: {change['by']}'s change {change['sha'][:12]} “{change['what']}”? "
                                f"{how}, as a new commit; nothing is lost", revert_change, change["rel"], change["sha"], "control")
        if verb == "forget":
            if page is None:
                return self.refuse(f"{_key('forget')} archives on a page row")
            return self.confirm(f"Archive {page['rel'][:-3]} “{page['title']}”? It moves to archive/{page['rel'][:-3]}: "
                                "never deleted, still found (ranked lower)", archive_page, page["rel"], "control")
        if verb == "make_set":
            if page is None:
                return self.refuse(f"{_key('make_set')} adds a page to a set: select a page row")
            if value is None:
                return sources.done(f"{_key('make_set')} types the set's name")
            return self.submit(make_set, page["rel"], value.strip(), "control")
        if verb == "edit":
            if page is None:
                return self.refuse(f"{_key('edit')} edits a page row")
            return self.submit(self.edit_window, page["rel"])
        if verb == "open":
            data = self.data or {}
            if key == FOLDER:
                return self.show(key, lambda: "# Stacks\n\n"+control.fenced("", status_text()))
            if key == CHANGES:
                return self.show(key, lambda: "# Recent Stacks changes\n\n"+control.fenced("", log_text()))
            if change is not None:
                return self.show(key, lambda: change_view(change))
            if key.startswith(KIND):
                kind = key[len(KIND):]
                group = next((p for k, p in (data.get("pages") or {}).get("kinds") or () if k == kind), [])
                return self.show(key, lambda: kind_view(kind, group))
            if page is not None:
                return self.show(key, lambda: page_view(page["rel"], data.get("pages")))
            return sources.done("Enter opens a page, a change's diff or a stack")
        return None

    @staticmethod
    def edit_window(rel):
        """e: $EDITOR on the page in a new terminal window (lucytop.py --stacks edit REL --door control)."""
        import lucytop.ui.popout as lucy_popout
        argv = lucy_popout.launcher()+["--stacks", "edit", rel[:-3], "--door", "control"]
        return lucy_popout.open_argv(argv, f"edit {rel[:-3]}")+" · saved as yours when the editor closes"


SECTION = Stacks()
