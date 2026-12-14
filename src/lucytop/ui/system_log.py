"""Live macOS unified log viewer."""
import codecs
from collections import deque
import curses
import os
import re
import subprocess
from pathlib import Path
import stat
import time
import textwrap
import lucytop.core.config as lucy_config
import lucytop.ui.scroll as lucy_scroll
from lucytop.core.config import load

LOGS = load("config/data/system_logs.yaml")
from lucytop.core.text import fit


def log_roots():
    return (Path("/var/log"), Path("/Library/Logs"), Path.home()/"Library/Logs")


def application_log(path):
    # Keep OS diagnostics and service logs visible alongside the /var/log sources.
    for root in (Path("/Library/Logs"), Path.home()/"Library/Logs"):
        if path.is_relative_to(root):
            parts = path.relative_to(root).parts
            return bool(parts) and parts[0] not in LOGS["excluded"] and not parts[0].startswith(tuple(LOGS["excluded_prefixes"]))
    return False


def inventory():
    paths = {}
    blocked = []
    def inaccessible(exc):
        if isinstance(exc, PermissionError):
            blocked.append(Path(exc.filename))
    for root in log_roots():
        for directory, dirs, names in os.walk(root, onerror=inaccessible):
            dirs[:] = [d for d in dirs if not d.endswith(".logarchive")]
            for name in names:
                path = Path(directory)/name
                if path.suffix.lower() not in LOGS["extensions"]:
                    continue
                try:
                    info = path.lstat()
                    if stat.S_ISREG(info.st_mode):
                        paths[path] = info.st_mtime_ns if os.access(path, os.R_OK) else None
                except PermissionError:
                    paths[path] = None
                except OSError:
                    continue
    return paths, sorted(blocked)


class FileStream:
    def __init__(self, auto=True):
        self.files = {}
        self.paths = {}
        self.blocked = []
        self.auto = auto
        self.choices = {}
        self.apps_enabled = False
        self.app_paths = set()
        self.rescan = 0
        self.poll_at = 0
        self.started = time.time()
        self.last_event = None

    def select_files(self):
        self.files = {p:self.files.get(p) for p,t in self.paths.items()
                      if t is not None and (self.apps_enabled if p in self.app_paths
                                            else self.choices.get(p, self.auto))}

    def toggle(self, path):
        if path == "apps":
            self.apps_enabled = not self.apps_enabled
            self.select_files()
        elif self.paths.get(path) is not None:
            self.choices[path] = path not in self.files
            self.select_files()

    def poll(self):
        now = time.monotonic()
        if now < self.poll_at:
            return []
        self.poll_at = now + .4
        if now >= self.rescan:
            self.paths, self.blocked = inventory()
            self.app_paths = {p for p in self.paths if application_log(p)}
            self.select_files()
            self.rescan = now + 15
        rows = []
        for path,state in self.files.items():
            try:
                with path.open("rb") as stream:
                    info = os.fstat(stream.fileno())
                    identity = (info.st_dev,info.st_ino)
                    if state is None:
                        offset = max(0,info.st_size-4096)
                        partial = b""
                    else:
                        previous,offset,partial = state
                        if previous != identity or info.st_size < offset:
                            offset,partial = 0,b""
                    stream.seek(offset)
                    data = stream.read(32768)
                    lines = (partial + data).split(b"\n")
                    partial = lines.pop()
                    self.files[path] = (identity,stream.tell(),partial[-16384:])
                    if state is None and info.st_mtime < self.started:
                        lines = lines[-2:]
                    for line in lines:
                        message = line[:16384].decode(errors="replace")
                        rows.append(f"[{path.parent.name}/{path.name}] " +
                                    "".join(c if c.isprintable() else " " for c in message))
            except OSError:
                continue
        if rows:
            self.last_event = time.strftime("%H:%M:%S")
        return rows


TAG_WIDTH = lucy_config.get("ui.logs.source_width")
UNIFIED = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d+\s+\w+\s+([^\[\s]+)\[\d+")


def source_tag(message):
    """(short source, message without the source prefix) for a live-feed line.
    "[com.apple.xpc.launchd/launchd.log] x" → ("launchd", "x"); unified log lines
    are tagged with their process, e.g. ("mDNSResp…", line)."""
    if message.startswith("["):
        source, sep, rest = message[1:].partition("] ")
        if sep:
            name = source.rsplit("/", 1)[-1]
            name = re.sub(r"(\.\d+)?(\.log|\.txt|\.out|\.err)?(\.\d+)?$", "", name) or name
            name = re.sub(r"^(com|org|io)\.[\w-]+\.", "", name)
            rest = re.sub(r"^\d{4}-\d\d-\d\d[ T](\d\d:\d\d:\d\d)[.,\d]*(?:[+-]\d{2}:?\d{2}|Z)?\s*", r"\1  ", rest)
            return fit(name, TAG_WIDTH), rest
    match = UNIFIED.match(message)
    if match:
        # Keep the time of day; the date and process are already shown.
        return fit(match[1].rsplit("/", 1)[-1], TAG_WIDTH), message[11:19]+"  "+message[match.end():].split("]",1)[-1].lstrip()
    return "", message


def tag_colour(tag):
    """Stable colour per source so the same log always reads the same."""
    hues = (curses.COLOR_CYAN, curses.COLOR_GREEN, curses.COLOR_MAGENTA, curses.COLOR_YELLOW, curses.COLOR_BLUE)
    return hues[sum(map(ord, tag)) % len(hues)]


ACTION_COLORS = {action:getattr(curses,"COLOR_"+color) for action,color in lucy_config.get("ui.action_colors").items()}
ACTION_LABEL = re.compile(r"^\d{2}:\d{2}:\d{2}  (?:ANOMALY )?(START|RECOVER|STOP|CHANGE|RETRY|FAIL|INFO)  ")
DIM_STATES = {"STOP","INFO"}
COMPONENT_WIDTH = lucy_config.get("ui.logs.component_width")
BADGE_WIDTH = lucy_config.get("ui.logs.state_width")


def badge(entry):
    """(label, colour, dim) for an entry's state column. Anomalies always read red."""
    if entry.kind=="anomaly":
        return entry.state, curses.COLOR_RED, False
    return entry.state, ACTION_COLORS.get(entry.state, curses.COLOR_CYAN), entry.state in DIM_STATES


def summary_row(item, width):
    """One aligned line for a folded summary: time · state · component · text · ×N.
    Returns (text, (x, n) of the state badge)."""
    entry = item.last
    if entry.kind=="warning":
        return fit(f"{entry.time}  {'WARN':<{BADGE_WIDTH}}  {entry.text}", width), (10, 4)
    count = f"  ×{item.times}" if item.times>1 else ""
    flag = "! " if entry.kind=="anomaly" else ""
    head = f"{entry.time}  {entry.state:<{BADGE_WIDTH}}  {fit(entry.component,COMPONENT_WIDTH):<{COMPONENT_WIDTH}}  "
    room = max(1, width-len(head)-len(count))
    return head + fit(flag+entry.text, room).ljust(room if count else 0) + count, (10, len(entry.state))


def detail_lines(item, raw, width):
    """[(kind, text)] for the details panel. kind: title, label, text, raw, note."""
    entry = item.last
    width = max(20, width)
    out = [("title", f"{entry.state}  {entry.component}" + ("   ANOMALY" if entry.kind=="anomaly" else ""))]
    def block(label, value):
        if value:
            out.append(("label", label))
            out.extend(("text", "  "+line) for line in textwrap.wrap(value, width-2) or [""])
    block("What happened", entry.text)
    block("Impact", entry.description)
    block("Details", entry.details)
    seen = f"{item.times} times, first {item.first_time}, last {entry.time}" if item.times>1 else f"at {entry.time}"
    block("Seen", f"{seen} · {item.records} log record{'s' if item.records!=1 else ''}")
    if item.refs:
        from lucytop.lucy.log_summary import evidence_label
        block("Evidence", evidence_label(item.refs))
        out.append(("label", "Log lines"))
        refs = sorted(item.refs)
        missing = 0
        for ref in refs[-200:]:
            line = raw.get(ref)
            if line is None:
                missing += 1
                continue
            clean = "".join(ch if ch.isprintable() else " " for ch in line)
            for n, part in enumerate(textwrap.wrap(f"#{ref}  {clean}", width-2) or [f"#{ref}"]):
                out.append(("raw", ("  " if n==0 else "      ")+part))
        if missing or len(refs)>200:
            out.append(("note", f"  {missing + max(0,len(refs)-200)} older line(s) no longer kept"))
    return out


from collections import namedtuple
# The Logs pane (F7) panels, by focus name: owner names (docs/design/12_Nomenclature.md).
PANEL_TITLES = {"State": "Summary state", "Summary": "Live summary", "Raw": "Live stream"}

Boxes = namedtuple("Boxes","state_top list_top summary_end raw_top raw_end")


def quiet(summaries, items):
    """B59: the live summary is off or failing and has nothing to show yet: its two boxes collapse to one status line."""
    status = str(getattr(summaries, "status", "") or "")
    return not items and getattr(summaries, "result_at", None) is None and (
        not getattr(summaries, "enabled", True) or failing(status))


def failing(status):
    return any(w in str(status) for w in ("unavailable", "off", "paused"))


def boxes(height, quiet=False):
    """Rows for the three boxed sections between the sources bar (row 0) and the
    button bar (last row): Summary state ~20%, Live summary ~30%, Live stream ~40%.
    Each box has a top and bottom border. Content rows are:
      state    state_top+1 .. list_top-2
      summary  list_top+1  .. summary_end
      feed     raw_top+1   .. raw_end-1
    Returns None when the pane is too short for three boxes. quiet (B59): the state box has one row, no summary box
    (summary_end = list_top-2) and the feed gets the rest."""
    content = height-2-6
    if content < 7:
        return None
    if quiet:
        return Boxes(1, 4, 2, 4, height-2)
    state = max(1, round(content*2/9))
    summary = max(3, round(content*3/9))
    feed = content-state-summary
    if feed < 3:
        summary = max(3, summary-(3-feed))
        feed = content-state-summary
    state_top = 1
    list_top = state_top+state+2
    summary_end = list_top+summary
    raw_top = summary_end+2
    return Boxes(state_top, list_top, summary_end, raw_top, raw_top+feed+1)


def log_palette():
    palette = {}
    if curses.has_colors():
        try:
            curses.use_default_colors()
            background = -1
        except curses.error:
            background = curses.COLOR_BLACK
        for color in set(ACTION_COLORS.values())|{curses.COLOR_GREEN,curses.COLOR_CYAN,curses.COLOR_YELLOW,curses.COLOR_MAGENTA}:
            try:
                pair = color + 1
                curses.init_pair(pair, color, background)
                palette[color] = curses.color_pair(pair)
            except curses.error:
                pass
        # The gray used for box lines across LucyTop.
        gray = 240 if curses.COLORS >= 256 else 8 if curses.COLORS >= 16 else None
        if gray is not None:
            try:
                curses.init_pair(60, gray, background)
                palette["gray"] = curses.color_pair(60)
            except curses.error:
                pass
    palette.setdefault("gray", curses.A_DIM)
    # Selected row: light text on a dark slate bar, not A_REVERSE (a white bar on dark terminals).
    palette["select"] = curses.A_BOLD | curses.A_UNDERLINE
    if curses.has_colors():
        try:
            if curses.COLORS >= 256:
                curses.init_pair(61, 255, 24)
            else:
                curses.init_pair(61, curses.COLOR_WHITE, curses.COLOR_BLUE)
            palette["select"] = curses.color_pair(61) | curses.A_BOLD
        except curses.error:
            pass
    return palette


def launch_stream(level, nice=0):
    """The macOS unified log stream (`log stream --style compact`) at level; nice > 0 runs it under /usr/bin/nice."""
    argv = ["/usr/bin/log","stream","--style","compact","--level",level]
    if nice and os.path.exists("/usr/bin/nice"):
        argv = ["/usr/bin/nice","-n",str(int(nice))]+argv
    return subprocess.Popen(argv, stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)


def stop_stream(proc):
    if proc:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        proc.stdout.close()


class LogStream:
    """The Logs view's reader without a screen: the unified log stream (non-blocking reads) plus the log files
    (FileStream), as the view reads them. read() returns the new lines and never waits; close() stops the child.
    Used by the collector's logs.batch publisher (lucy/log_summary.py Publisher)."""

    def __init__(self, level="default", nice=0, launch=launch_stream, files=None):
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self.partial = ""
        try:
            self.child = launch(level, nice)
            os.set_blocking(self.child.stdout.fileno(), False)
        except OSError:
            self.child = None
        self.files = files if files is not None else FileStream()

    def read(self, most=65536):
        lines = []
        if self.child is not None:
            try:
                chunk = os.read(self.child.stdout.fileno(), most)
            except BlockingIOError:
                chunk = None
            except OSError:
                chunk = b""
            if chunk is not None:
                ended = not chunk
                got = (self.partial+self.decoder.decode(chunk, final=ended)).split("\n")
                self.partial = got.pop()[:16384]
                if ended:
                    if self.partial:
                        got.append(self.partial)
                    self.partial = ""
                    stop_stream(self.child)
                    self.child = None
                lines += got
        lines += self.files.poll()
        return [line for line in lines if line.strip()]

    def close(self):
        stop_stream(self.child)
        self.child = None


def view(screen, read_key, return_focus=None, summarize=False, publish=True):
    """The Logs view. summarize: show the Live summary; publish=False only follows the collector's batches (the Home
    zoom), never publishing logs.batch itself (lucy/log_summary.py Summaries)."""
    launch, stop = launch_stream, stop_stream
    level = "default"
    try:
        child = launch(level)
    except OSError:
        child = None
    unified_status = "live" if child else "unavailable"
    choosing = False
    cursor = pan = 0
    rows = deque(maxlen=1200)
    decoder = codecs.getincrementaldecoder("utf-8")("replace")
    partial = ""
    first = None
    total = 0
    ended = child is None
    horizontal = 0
    source = "macOS unified log"
    files = FileStream()
    summaries = None
    if summarize:
        from lucytop.lucy.log_summary import Summaries
        summaries = Summaries(publish=publish)
    palette = log_palette() if summaries else {}
    yellow = palette.get(curses.COLOR_YELLOW, 0)
    summary_horizontal = 0
    summary_offset = 0
    focus = "Summary"
    overview_offset = overview_max = 0
    previous_overview = None
    selected = details = None   # fold key of the chosen summary; the Folded item shown in full
    detail_offset = 0
    reveal = False
    active = []
    def receive(lines):
        nonlocal total
        if summaries:
            lines = [line for line in lines if line.strip()]
            summaries.add(lines)
        for line in lines:
            total += 1
            clean = "".join(ch if ch.isprintable() else " " for ch in line[:16384])
            rows.append(f"#{total}  {clean}" if summaries else clean)
    try:
        if summaries:
            os.write(1,b"\x1b[?1000h\x1b[?1006h")
        if child:
            fd = child.stdout.fileno()
            os.set_blocking(fd, False)
        screen.timeout(100)
        while True:
            if not ended:
                try:
                    chunk = os.read(fd, 65536)
                except BlockingIOError:
                    chunk = None
                if chunk is not None:
                    ended = not chunk
                    lines = (partial + decoder.decode(chunk, final=ended)).split("\n")
                    partial = lines.pop()
                    if ended and partial:
                        lines.append(partial)
                        partial = ""
                    partial = partial[:16384]
                    receive(lines)
            if ended and child and child.poll() is not None:
                unified_status = "unavailable" if child.returncode else "ended"
                stop(child)
                child = None
                files.auto = True
                files.select_files()
            receive(files.poll())
            height, width = screen.getmaxyx()
            if summaries:
                summaries.tick()
            # Summary layout, top to bottom: sources bar, needs-attention strip, current
            # state, summary header and list (or the details panel), raw header, raw log.
            raw_top = 0
            summary_end = 0
            att_rows = ov_rows = 0
            list_top = 0
            raw_end = height-1
            items = []
            layout = boxes(height) if summaries else None
            hush = False
            if layout:
                from lucytop.lucy.log_summary import attention, fold
                hush = quiet(summaries, fold(summaries.history))
                layout = boxes(height, hush)
                state_top, list_top, summary_end, raw_top, raw_end = layout
                state_rows = list_top-state_top-2
                active = attention(summaries.history)
                att_rows = min(3, len(active), max(0, state_rows-1))
                overview_lines = [line for paragraph in summaries.overview.splitlines()
                                  for line in (textwrap.wrap(paragraph, max(1,width-7)) or [""])]
                if previous_overview != summaries.overview:
                    overview_offset = 0
                    previous_overview = summaries.overview
                ov_rows = max(1, state_rows-att_rows)
                overview_max = max(0, len(overview_lines)-ov_rows)
                overview_offset = min(overview_offset, overview_max)
                items = fold(summaries.history)
            count = max(1, raw_end-raw_top-1) if layout else max(1, height-2-raw_top)
            oldest = total - len(rows)
            latest = max(oldest, total - count)
            start = latest if first is None else min(latest, max(oldest, first))
            if first is not None:
                first = start
            state = "Stream ended" if ended and files is None else "Live" if first is None else "Paused"
            if files is not None:
                state += f"   {len(files.files)} files   Last entry {files.last_event or 'pending'}"
            screen.erase()
            def put(y, text, style=0):
                if 0 <= y < height and width > 1:
                    try:
                        screen.addnstr(y, 0, fit(text, width - 1), width - 1, style)
                    except curses.error:
                        pass
            def paint(y, x, n, style):
                if 0 <= y < height and 0 <= x < width-1 and n > 0:
                    try:
                        screen.chgat(y, x, min(n, width-1-x), style)
                    except curses.error:
                        pass
            def colour(entry):
                _, hue, dim = badge(entry)
                return palette.get(hue, 0) | (curses.A_DIM if dim else curses.A_BOLD)
            gray = palette.get("gray", curses.A_DIM)
            hues = {"State": palette.get(curses.COLOR_YELLOW, 0), "Summary": palette.get(curses.COLOR_CYAN, 0),
                    "Raw": palette.get(curses.COLOR_GREEN, 0), "Details": palette.get(curses.COLOR_MAGENTA, 0)}
            def putx(y, x, text, style=0, limit=None):
                room = (width-1-x) if limit is None else min(limit, width-1-x)
                if 0 <= y < height and room > 0:
                    try:
                        screen.addnstr(y, x, fit(text, room), room, style)
                    except curses.error:
                        pass
            def box(top, bottom, name, title, chips=(), footer=""):
                """Dashboard-style frame: gray lines, heavy coloured lines when focused,
                a coloured title chip on the left and status chips on the right."""
                focused = focus==name or name=="Details"
                hue = hues[name]
                edge = (hue | curses.A_BOLD) if focused else gray
                tl,tr,bl,br,side,bar = "┏┓┗┛┃━" if focused else "┌┐└┘│─"
                putx(top, 0, tl+bar*(width-3)+tr, edge)
                putx(bottom, 0, bl+bar*(width-3)+br, edge)
                for y in range(top+1, bottom):
                    putx(y, 0, side, edge, 1)
                    putx(y, width-2, side, edge, 1)
                label = f" {'▾' if focused else '▸'} {title} "
                putx(top, 2, label, hue | curses.A_BOLD)
                # Chips are listed most important first; keep those that fit, in order.
                room = width-4-(2+len(label)+1)
                shown = []
                for text, style in [c for c in chips if c[0]]:
                    if len(text)+3 <= room:
                        shown.append((f" {text} ", style))
                        room -= len(text)+3
                x = width-3-sum(len(t)+1 for t, _ in shown)
                for text, style in shown:
                    putx(top, x, text, style | curses.A_BOLD)
                    x += len(text)+1
                if footer and len(footer)+2 < width-6:
                    putx(bottom, width-4-len(footer), f" {footer} ", edge)
            def chip_for(hue_name):
                return palette.get(hue_name, 0) | curses.A_BOLD
            mark = lambda selected: "▶" if selected else " "
            summary_max = capacity = 0
            begin = 0
            if layout and details is not None:
                lines = detail_lines(details, summaries.raw, width-5)
                room = max(1, summary_end-state_top-1)
                detail_max = max(0, len(lines)-room)
                detail_offset = min(detail_offset, detail_max)
                box(state_top, summary_end+1, "Details", "DETAILS",
                    [(details.last.state, colour(details.last)), (fit(details.last.component, 24), gray), ("Esc close", gray)],
                    f"{detail_offset+1}–{min(len(lines),detail_offset+room)}/{len(lines)}" if len(lines)>room else "")
                styles = {"title": colour(details.last), "label": curses.A_BOLD|yellow, "note": curses.A_DIM, "raw": curses.A_DIM}
                for n, (kind, text) in enumerate(lines[detail_offset:detail_offset+room]):
                    putx(state_top+1+n, 2, text, styles.get(kind, 0), width-5)
            elif layout and hush:   # B59: one line, the failure once; the feed gets the room
                box(state_top, list_top-1, "State", PANEL_TITLES["State"].upper())
                putx(state_top+1, 2, "» "+(summaries.status if summaries.enabled else "Live summary is off. C turns it on."),
                     palette.get(curses.COLOR_RED, 0) | curses.A_BOLD, width-5)
            elif layout:
                busy = summaries.status.startswith(("Summarizing", "Queued"))
                box(state_top, list_top-1, "State", PANEL_TITLES["State"].upper(),
                    [(f"⚠ {len(active)} need attention", chip_for(curses.COLOR_RED)) if active else
                     ("", 0) if failing(summaries.status) else ("✓ nominal", chip_for(curses.COLOR_GREEN)),
                     ("Summary off", chip_for(curses.COLOR_RED)) if not summaries.enabled else (summaries.age(), gray)],
                    f"{overview_offset+1}–{min(len(overview_lines),overview_offset+ov_rows)}/{len(overview_lines)}" if overview_max else "")
                for n, entry in enumerate(active[-att_rows:] if att_rows else []):
                    extra = f"  +{len(active)-att_rows} more" if n==0 and len(active)>att_rows else ""
                    y = state_top+1+n
                    putx(y, 2, f" {entry.state:<{BADGE_WIDTH}}", palette.get(curses.COLOR_RED, 0) | curses.A_BOLD, BADGE_WIDTH+1)
                    putx(y, 3+BADGE_WIDTH, f" {fit(entry.component,COMPONENT_WIDTH):<{COMPONENT_WIDTH}}  {entry.text}"+extra,
                         palette.get(curses.COLOR_RED, 0) | curses.A_BOLD, width-6-BADGE_WIDTH)
                for n, line in enumerate(overview_lines[overview_offset:overview_offset+ov_rows]):
                    y = state_top+1+att_rows+n
                    putx(y, 2, ("» " if n==0 and overview_offset==0 else "  ")+line,
                         yellow | (curses.A_BOLD if focus=="State" else 0), width-5)
                capacity = max(0, summary_end-list_top)
                summary_max = max(0, len(items)-capacity)
                keys = [item.key for item in items]
                if selected not in keys:
                    selected = None
                if selected is not None and reveal:
                    index = keys.index(selected)
                    begin = summary_max-summary_offset
                    if index < begin:
                        summary_offset = summary_max-index
                    elif index >= begin+capacity:
                        summary_offset = summary_max-(index-capacity+1)
                reveal = False
                summary_offset = min(summary_max, max(0, summary_offset))
                begin = summary_max-summary_offset
                box(list_top, summary_end+1, "Summary", PANEL_TITLES["Summary"].upper(),
                    [(summaries.status, chip_for(curses.COLOR_YELLOW) if busy else
                      chip_for(curses.COLOR_RED) if any(w in summaries.status for w in ("unavailable", "off", "paused")) else gray),
                     (f"{summaries.pending} pending" if summaries.pending else "", gray),
                     (f"{len(items)} entries", chip_for(curses.COLOR_CYAN))],
                    (f"{begin+1}–{min(len(items),begin+capacity)}/{len(items)}" if len(items)>capacity else "")
                    + (f"  →+{summary_horizontal}" if summary_horizontal else ""))
                for n, item in enumerate(items[begin:begin+capacity]):
                    text, (x, length) = summary_row(item, width-5+summary_horizontal)
                    chosen = item.key==selected
                    y = list_top+1+n
                    putx(y, 1, mark(chosen), hues["Summary"] | curses.A_BOLD, 1)
                    putx(y, 2, text[summary_horizontal:], palette.get("select", curses.A_BOLD | curses.A_UNDERLINE) if chosen else (curses.A_BOLD if item.last.kind!="event" else 0), width-5)
                    if x-summary_horizontal >= 0:
                        # State as a coloured box.
                        paint(y, x+2-summary_horizontal, BADGE_WIDTH, colour(item.last) | curses.A_BOLD)
                    if not chosen:
                        paint(y, 2, 8, gray)
                if not items:
                    putx(list_top+1, 3, ("No summaries yet." if summaries.status in ("Collecting",) or busy else summaries.status) if summaries.enabled else "Live summary is off. C turns it on.", curses.A_DIM, width-6)
            if layout:
                live = "PAUSED" if first is not None else "STREAM ENDED" if ended and files is None else "LIVE"
                box(raw_top, raw_end, "Raw", PANEL_TITLES["Raw"].upper(),
                    [(live, chip_for(curses.COLOR_YELLOW if live=="PAUSED" else curses.COLOR_GREEN)),
                     (f"{len(files.files)} files" if files is not None else "", gray),
                     (f"last {files.last_event}" if files is not None and files.last_event else "", gray)],
                    f"#{total}" + (f"  →+{horizontal}" if horizontal else ""))
                for i, line in enumerate(list(rows)[start-oldest:start-oldest+count]):
                    ref, _, message = line.partition("  ")
                    tag, message = source_tag(message)
                    y = raw_top+i+1
                    putx(y, 2, ref, gray, 7)
                    x = 3+min(7, len(ref))
                    if tag:
                        putx(y, x, f"{tag:<{TAG_WIDTH}}", palette.get(tag_colour(tag), 0) | curses.A_BOLD, TAG_WIDTH)
                    x += TAG_WIDTH+1
                    putx(y, x, message[horizontal:], curses.A_DIM if focus!="Raw" else 0, width-3-x)
                if not rows:
                    putx(raw_top+1, 3, "No events received." if ended else "Waiting for system events…", curses.A_DIM, width-6)
            else:
                put(raw_top, f"{PANEL_TITLES['Raw']}   {state}"+(f"   →+{horizontal}" if horizontal else ""),
                    curses.A_BOLD | (curses.A_BOLD if summaries and focus=="Raw" else 0))
                for i, line in enumerate(list(rows)[start-oldest:start-oldest+count]):
                    put(raw_top+i+1, line[horizontal:], curses.A_DIM if summaries and focus!="Raw" else 0)
                if not rows:
                    put(raw_top+1, "No events received." if ended else "Waiting for system events…")
            from lucytop.core.text import draw_chips
            gray_ = palette.get("gray", curses.A_DIM)
            def at(y, x, text, style):
                if 0 <= y < height and 0 <= x < width-1:
                    try:
                        screen.addnstr(y, x, text, width-1-x, style)
                    except curses.error:
                        pass
            keys_style = lambda action: (palette.get(curses.COLOR_RED if action=="c" and summaries and summaries.enabled else curses.COLOR_GREEN if action=="c" else curses.COLOR_CYAN, 0)
                                         | curses.A_BOLD)
            if summaries:
                bar_spans = draw_chips(at, height-1, [
                    ("C", "Summary off" if summaries.enabled else "Summary on", "c"),
                    ("Tab", "focus "+PANEL_TITLES.get(focus, focus).lower(), "\t"), ("Enter", "details", "\r"),
                    ("↑↓", "move", None), ("←→", "pan", None), ("Space", "pause", " "), ("Esc", "back", "\x1b")],
                    width-1, keys_style, gray_, 0)
            else:
                bar_spans = draw_chips(at, height-1, [("↑↓", "scroll", None), ("←→", "pan", None),
                    ("Space", "pause/live", " "), ("G", "live", "G"), ("Esc", "back", "\x1b")], width-1, keys_style, gray_, 0)
            if summaries:
                title = " ◆ LOGS "
                at(0, 0, title, palette.get(curses.COLOR_GREEN, 0) | curses.A_BOLD)
                draw_chips(at, 0, [("S", f"sources · {len(files.files)} files", "s")],
                           width-1, keys_style, gray_, len(title)+1)
            if choosing:
                screen.erase()
                put(0,"[S Close]  Log sources",curses.A_BOLD)
                items = [(lev,f"[{'x' if child and lev==level else ' '}] Unified {lev}" +
                          (f" ({unified_status})" if lev==level else "")) for lev in ("default","info","debug")]
                app_count = sum(files.paths[p] is not None for p in files.app_paths)
                items.append(("apps",f"[{'x' if files.apps_enabled else ' '}] Application logs ({app_count} readable)"))
                items.extend((p,("[locked]" if files.paths[p] is None else "[x]" if p in files.files else "[ ]")
                              +" "+str(p)) for p in sorted(files.paths.keys()-files.app_paths))
                items.extend((None,"[locked directory] "+str(p)) for p in files.blocked if not application_log(p))
                cursor = min(cursor,len(items)-1)
                visible = max(1,height-2)
                begin = min(max(0,cursor-visible//2),max(0,len(items)-visible))
                for i,(_,label) in enumerate(items[begin:begin+visible]):
                    put(i+1,label[pan:],palette.get("select", curses.A_BOLD | curses.A_UNDERLINE) if begin+i==cursor else 0)
                put(height-1,"Space toggle  ↑↓ select  ←→ pan",curses.A_BOLD)
            screen.refresh()
            try:
                key = read_key(screen)
            except curses.error:
                continue
            click = isinstance(key,tuple) and key[:2]==("mouse",0)
            if click and key[3]==height-1 and not choosing:
                key = next((a for x0,x1,a in bar_spans if x0<=key[2]<x1 and a), None)
                if key is None:
                    continue
                click = False
            if summaries and (key in ("s","S") or (click and key[3]==0)):
                choosing = not choosing
                continue
            if choosing:
                if key in ("q","Q","\x1b"):
                    choosing = False
                    continue
                if click and 1<=key[3]<height-1 and begin+key[3]-1<len(items):
                    cursor = begin+key[3]-1
                    key = " "
                if isinstance(key,tuple):
                    key = {64:curses.KEY_UP,65:curses.KEY_DOWN}.get(key[1])
                if key in (" ","\r","\n",curses.KEY_ENTER):
                    target = items[cursor][0]
                    if target=="apps" or isinstance(target,Path):
                        files.toggle(target)
                    elif target:
                        turn_off = child is not None and target==level
                        stop(child)
                        child = None
                        level = target
                        unified_status = "off"
                        if not turn_off:
                            try:
                                child = launch(level)
                                fd = child.stdout.fileno()
                                os.set_blocking(fd,False)
                                unified_status = "live"
                            except OSError:
                                unified_status = "unavailable"
                        ended = child is None
                        decoder.reset()
                        partial = ""
                elif key in (curses.KEY_LEFT,curses.KEY_RIGHT):
                    pan = max(0,min(max(len(label) for _,label in items)-1,pan+(12 if key==curses.KEY_RIGHT else -12)))
                else:
                    cursor = min(len(items)-1,max(0,cursor+{curses.KEY_UP:-1,curses.KEY_DOWN:1,
                                 curses.KEY_PPAGE:-visible,curses.KEY_NPAGE:visible}.get(key,0)))
                continue
            mouse = isinstance(key,tuple) and key[0]=="mouse"
            if summaries and mouse and layout:
                y = key[3]
                if 1 <= y <= summary_end+1:
                    if details is None and y < list_top:
                        focus = "State"
                        if click and state_top < y <= state_top+att_rows:
                            entry = active[-att_rows:][y-state_top-1]
                            match = next((item for item in reversed(items) if item.last is entry), None)
                            if match:
                                selected, details, detail_offset = match.key, match, 0
                            continue
                    else:
                        focus = "Summary"
                    if click and details is not None:
                        if y == state_top:
                            details = None
                        continue
                    if click and list_top < y <= summary_end:
                        index = begin+y-list_top-1
                        if index < len(items):
                            if items[index].key == selected:
                                details, detail_offset = items[index], 0
                            selected = items[index].key
                        continue
                elif raw_top <= y < height-1:
                    focus = "Raw"
            if details is not None and key in ("q","Q","\x1b",curses.KEY_BACKSPACE,"\x7f","\b","\r","\n",curses.KEY_ENTER):
                details = None
                continue
            # Esc, q and Backspace go back; L closes the log view it opened.
            if key in ("q","Q","\x1b",curses.KEY_BACKSPACE,"\x7f","\b") or (key=="L" and not return_focus):
                if return_focus:
                    return_focus()
                    continue
                return ""
            if summaries and key in ("c","C"):
                summaries.toggle()
                continue
            if mouse:
                if key[1] not in (64,65):
                    continue
                wheel = lucy_scroll.rows(key,3)
                key = curses.KEY_UP if wheel < 0 else curses.KEY_DOWN
            else:
                wheel = 0
            if summaries and key==" " and details is None:
                first = start if first is None else None   # pause or resume the live feed
                continue
            if summaries and key=="\t":
                sections = ("State","Summary","Raw") if layout else ("Raw",)
                focus = sections[(sections.index(focus)+1)%len(sections)] if focus in sections else "Summary"
                continue
            step = {curses.KEY_UP:-1,curses.KEY_DOWN:1,curses.KEY_PPAGE:-max(1,capacity),curses.KEY_NPAGE:max(1,capacity)}.get(key,0)
            if wheel:
                step = wheel
            if summaries and layout and focus=="Summary" and details is not None:
                if key in (curses.KEY_UP,curses.KEY_DOWN,curses.KEY_PPAGE,curses.KEY_NPAGE):
                    detail_offset = max(0, detail_offset+step)
                elif key in ("g","G"):
                    detail_offset = 0
                continue
            if summaries and layout and focus=="State":
                overview_offset = min(overview_max,max(0,overview_offset+(1 if step>0 else -1 if step<0 else 0)))
                continue
            if summaries and layout and focus=="Summary":
                if key in (curses.KEY_LEFT,curses.KEY_RIGHT):
                    limit = max(0,max((len(summary_row(item,10**4)[0].rstrip()) for item in items),default=0)-width+2)
                    summary_horizontal = min(limit,max(0, summary_horizontal + (16 if key==curses.KEY_RIGHT else -16)))
                elif key in ("g","G"):
                    selected, summary_offset = None, 0
                elif key in ("\r","\n",curses.KEY_ENTER):
                    match = next((item for item in items if item.key==selected), None)
                    if match:
                        details, detail_offset = match, 0
                elif wheel:
                    summary_offset = min(summary_max,max(0,summary_offset-wheel))
                elif step and items:
                    keys = [item.key for item in items]
                    index = keys.index(selected) if selected in keys else len(keys)
                    selected = keys[min(len(keys)-1,max(0,index+step))]
                    reveal = True
                continue
            if key in ("g","G"):
                first = None
            elif key == " ":
                first = start if first is None else None
            elif key in (curses.KEY_LEFT,curses.KEY_RIGHT):
                shown = list(rows)[start-oldest:start-oldest+count]
                widest = max((len(line) for line in shown),default=0)
                horizontal = min(max(0,widest-width+2), max(0, horizontal + (16 if key==curses.KEY_RIGHT else -16)))
            else:
                move = wheel or {curses.KEY_UP:-1,curses.KEY_DOWN:1,curses.KEY_PPAGE:-count,curses.KEY_NPAGE:count}.get(key,0)
                if move:
                    first = min(latest,max(oldest,start+move))
    finally:
        if summaries:
            os.write(1,b"\x1b[?1006l\x1b[?1000l")
            summaries.close()
        stop(child)
        screen.timeout(200)
