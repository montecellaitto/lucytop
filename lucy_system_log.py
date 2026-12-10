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
from lucy_layout import fit


def log_roots():
    return (Path("/var/log"), Path("/Library/Logs"), Path.home()/"Library/Logs")


def application_log(path):
    # Keep OS diagnostics and service logs visible alongside the /var/log sources.
    for root in (Path("/Library/Logs"), Path.home()/"Library/Logs"):
        if path.is_relative_to(root):
            parts = path.relative_to(root).parts
            return bool(parts) and parts[0] not in {
                "DiagnosticReports", "CrashReporter", "WindowServer", "Xsan",
                "hidfw-crashlogs", "LKDC-setup.log", "MCXTools.log",
            } and not parts[0].startswith("compliance_benchmark_")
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
                if path.suffix.lower() not in (".log",".out",".err",".jsonl",".ndjson",".txt",".ips",".crash",".panic",".diag",".spin"):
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


ACTION_COLORS = {
    "START": curses.COLOR_GREEN, "RECOVER": curses.COLOR_GREEN,
    "STOP": curses.COLOR_MAGENTA, "CHANGE": curses.COLOR_CYAN,
    "RETRY": curses.COLOR_YELLOW, "FAIL": curses.COLOR_RED, "INFO": curses.COLOR_BLUE,
}
ACTION_LABEL = re.compile(r"^\d{2}:\d{2}:\d{2}  (?:ANOMALY )?(START|RECOVER|STOP|CHANGE|RETRY|FAIL|INFO)  ")


def log_palette():
    palette = {}
    if curses.has_colors():
        try:
            curses.use_default_colors()
            background = -1
        except curses.error:
            background = curses.COLOR_BLACK
        for color in set(ACTION_COLORS.values()):
            try:
                pair = color + 1
                curses.init_pair(pair, color, background)
                palette[color] = curses.color_pair(pair)
            except curses.error:
                pass
    return palette


def view(screen, read_key, return_focus=None, summarize=False):
    def launch(level):
        return subprocess.Popen(["/usr/bin/log","stream","--style","compact","--level",level],
                                stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    def stop(proc):
        if proc:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            proc.stdout.close()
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
        from lucy_log_summary import Summaries
        summaries = Summaries()
    palette = log_palette() if summaries else {}
    yellow = palette.get(curses.COLOR_YELLOW, 0)
    summary_horizontal = 0
    summary_offset = 0
    focus = "Summary"
    overview_offset = 0
    previous_overview = None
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
            top = 0
            if summaries and height >= 8:
                overview_lines = [line for paragraph in summaries.overview.splitlines()
                                  for line in (textwrap.wrap(paragraph, max(1,width-1)) or [""])]
                top = min(height-5, height//2)
                if previous_overview != summaries.overview:
                    overview_offset = 0
                    previous_overview = summaries.overview
                overview_max = max(0,len(overview_lines)-top+2)
                overview_offset = min(overview_offset,overview_max)
            split = top + (height-top)//2 if summaries and height>=5 else height-1
            count = max(1, split - top - 1)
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
            if top:
                put(1, "Current state" + (" · Claude off" if not summaries.enabled else ""), yellow | curses.A_BOLD)
                for i,line in enumerate(overview_lines[overview_offset:overview_offset+top-2]):
                    put(i+2,line,yellow)
            put(top, f"Log feed   {state}"+(f"   →+{horizontal}" if horizontal else ""), curses.A_REVERSE)
            for i, line in enumerate(list(rows)[start-oldest:start-oldest+count]):
                put(top+i+1, line[horizontal:])
            if not rows:
                put(top+1, "No events received." if ended else "Waiting for system events…")
            summary_max = 0
            if summaries and split < height-1:
                put(split,f"Claude summaries   {summaries.status}   {summaries.pending} pending"+(f"   →+{summary_horizontal}" if summary_horizontal else ""),curses.A_REVERSE)
                records = list(summaries.history)
                capacity = max(0,height-split-2)
                summary_max = max(0,len(records)-capacity)
                summary_offset = min(summary_offset,summary_max)
                begin = summary_max-summary_offset
                for i,(kind,line) in enumerate(records[begin:begin+capacity]):
                    put(split+1+i,line[summary_horizontal:],curses.A_BOLD if kind in ("anomaly","warning") else 0)
                    match = ACTION_LABEL.match(line)
                    if match:
                        left, right = match.span(1)
                        start_col = max(0,left-summary_horizontal)
                        end_col = min(width-1,right-summary_horizontal)
                        if end_col > start_col:
                            style = palette.get(ACTION_COLORS[match[1]],0) | curses.A_BOLD
                            try:
                                screen.chgat(split+1+i,start_col,end_col-start_col,style)
                            except curses.error:
                                pass
            if summaries:
                button = "[Turn Claude off]" if summaries.enabled else "[Turn Claude on]"
                put(height-1,button+"  C toggle  "+focus+"  ←→ pan  Tab switch  ↑↓ scroll",curses.A_REVERSE)
            else:
                put(height-1,"↑↓ scroll  ←→ pan  Space pause/live  G live  Esc back", curses.A_REVERSE)
            if summaries:
                sources_label = f"[S Sources]  {len(files.files)} files on"
                put(0,sources_label,curses.A_REVERSE)
            if choosing:
                screen.erase()
                put(0,"[S Close]  Log sources",curses.A_REVERSE)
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
                    put(i+1,label[pan:],curses.A_REVERSE if begin+i==cursor else 0)
                put(height-1,"Space toggle  ↑↓ select  ←→ pan",curses.A_REVERSE)
            screen.refresh()
            try:
                key = read_key(screen)
            except curses.error:
                continue
            click = isinstance(key,tuple) and key[:2]==("mouse",0)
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
            # Esc, q and Backspace go back; L closes the log view it opened.
            if key in ("q","Q","\x1b",curses.KEY_BACKSPACE,"\x7f","\b") or (key=="L" and not return_focus):
                if return_focus:
                    return_focus()
                    continue
                return ""
            clicked_toggle = (summaries and isinstance(key,tuple) and key[:2]==("mouse",0)
                              and key[3]==height-1 and 0<=key[2]<min(len(button),width-1))
            if summaries and (clicked_toggle or key in ("c","C")):
                summaries.toggle()
                continue
            if summaries and isinstance(key,tuple) and key[0]=="mouse":
                focus = "State" if key[3]<top else "Summary" if key[3]>=split else "Raw"
                key = {64:curses.KEY_UP,65:curses.KEY_DOWN}.get(key[1])
            if summaries and key=="\t":
                sections = ("Summary","Raw","State") if top else ("Summary","Raw")
                focus = sections[(sections.index(focus)+1)%len(sections)] if focus in sections else "Summary"
                continue
            if summaries and focus=="State" and top:
                delta = {curses.KEY_UP:-1,curses.KEY_DOWN:1,curses.KEY_PPAGE:1-top,curses.KEY_NPAGE:top-1}.get(key,0)
                overview_offset = min(overview_max,max(0,overview_offset+delta))
                continue
            if summaries and focus=="Summary":
                if key in (curses.KEY_LEFT,curses.KEY_RIGHT):
                    limit = max(0,max((len(line) for _,line in summaries.history),default=0)-width+1)
                    summary_horizontal = min(limit,max(0, summary_horizontal + (16 if key==curses.KEY_RIGHT else -16)))
                elif key in ("g","G"):
                    summary_offset = 0
                else:
                    step = max(1,height-split-2)
                    delta = {curses.KEY_UP:1,curses.KEY_DOWN:-1,curses.KEY_PPAGE:step,curses.KEY_NPAGE:-step}.get(key,0)
                    summary_offset = min(summary_max,max(0,summary_offset+delta))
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
                move = {curses.KEY_UP:-1,curses.KEY_DOWN:1,curses.KEY_PPAGE:-count,curses.KEY_NPAGE:count}.get(key,0)
                if isinstance(key,tuple) and key[1] in (64,65):
                    move = -3 if key[1]==64 else 3
                if move:
                    first = min(latest,max(oldest,start+move))
    finally:
        if summaries:
            os.write(1,b"\x1b[?1006l\x1b[?1000l")
            summaries.close()
        stop(child)
        screen.timeout(200)
