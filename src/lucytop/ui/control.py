"""Lucy Control window panes (F8): Settings, Services & Tasks (with the Running rows and the AI view), Context & Prompts,
Command & Decisions (the interim Decisions list: every action waiting on the owner).
Render functions are pure (lines in, lines out). Every store, service, launchctl and settings call runs on a small
pool, one pending job per kind, and its result is swapped in by tick() on the next loop: the curses thread never waits.
Edits write only through lucy_settings (personal overrides in the data folder), never to the repo's config/."""
import curses
import difflib
import fnmatch
import json
import locale
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import lucytop.plane.access as lucy_access
import lucytop.plane.bus as lucy_bus
import lucytop.plane.journal as lucy_journal
import lucytop.core.config as lucy_config
import lucytop.ui.plain as lucy_plain
import lucytop.core.install as lucy_install
import lucytop.lucy.drafts as lucy_drafts
import lucytop.core.text as lucy_layout
import lucytop.ui.help as lucy_help
import lucytop.lucy.panes as lucy_panes
import lucytop.models.jobs as lucy_model_jobs
import lucytop.plane.actions as lucy_actions
import lucytop.plane.pause as lucy_pause
import lucytop.core.keys as lucy_keys
import lucytop.core.secrets as lucy_secrets
import lucytop.plane.service as lucy_service
import lucytop.lucy.settings as lucy_settings
import lucytop.plane.store as lucy_store
import lucytop.plane.summary as lucy_summary

TITLES={"settings":"Settings     F8","services":"Services & Tasks","prompts":"Context & Prompts","meta":"Command & Decisions"}
HINTS={"settings":"↑↓ move · Enter view file · e edit file · = quick edit · r reset · u undo · / filter · Esc clear · F files · q back",
       "files":"↑↓ file · Enter view · e edit the whole file · F keys · q back",
       "services":"↑↓ row · o on/off (Collector, Claude Code access, Journal, Task runner, a task, Pause, Librarian) · g run task now / re-index · Enter view Journal / Event bus / AI / Models·GPU / Librarian / Mind / Thoughts · b rebuild summary · p prune store · v compact store · u upgrade · f refresh now · q back",
       "ai":"↑↓ profile · Enter context preview · = model · q back",
       "models":"↑↓ server or model · ! load · s unload · o start/stop server (a Decision or a command for Lazy) · q back",
       "prompts":"↑↓ prompt or spec · Enter/1 effective 2 base 3 yours 4 diff · e edit · r reset · v versions · q back",
       "versions":"↑↓ version · Enter view · r restore · q back",
       "meta":"↑↓ item · Enter detail in leaf · a approve · x reject · e edit draft · ? ask Lucy · q back"}
NO_LEAF={"settings":"↑↓ move · Enter/= quick edit · e edit file ($EDITOR) · r reset · u undo · / filter · Esc clear · F files · q back",
         "files":"↑↓ file · e edit the whole file ($EDITOR) · F keys · q back",
         "prompts":"↑↓ prompt or spec · 1 effective 2 base 3 yours 4 diff · e edit ($EDITOR) · r reset · v versions · q back",
         "versions":"↑↓ version · Enter/r restore · q back",
         "ai":"↑↓ profile · Enter context preview ($EDITOR) · = model · q back",
         "meta":"↑↓ item · Enter detail ($EDITOR) · a approve · x reject · e edit draft ($EDITOR) · ? ask Lucy · q back"}
NOT_OPEN=f"{lucy_panes.CONTROL_NAME} is not open — reopening; press ? again"
NO_CLAUDE=f"Claude Code is not running in {lucy_panes.CONTROL_NAME}"
MAYBE_TYPED=f"may have been typed into {lucy_panes.CONTROL_NAME} — check there before pressing ? again"
WAITING=f"{lucy_panes.CONTROL_NAME} is waiting for an answer — answer it there first"
TYPED=f"typed into {lucy_panes.CONTROL_NAME} (no Enter): finish the question there"
# `?` asks Lucy (plan 36 T10; ui/column.ask_lucy): she comes into Lucy Control's AI column; the CC pane is Luke.
ASK={"typed":"typed into Lucy (no Enter): finish the question there","open":"Lucy is not open — reattach LucyTop to reopen her",
     "notclaude":"Claude Code is not running in Lucy's pane","waiting":"Lucy is waiting for an answer — answer it there first",
     "maybe":"may have been typed into Lucy — check there before pressing ? again"}
# Claude Code showing a question or permission dialog: typed text and Enter could answer it.
QUESTION=re.compile(r"Do you want to|❯\s*\d+\.")
QUESTION_LINES=15   # last non-blank lines of the Lucy Claude · Control pane checked for one
RECENT=10   # closed decisions listed under Recent
CLOSED=tuple(s for s in lucy_actions.STATES if s not in lucy_actions.OPEN)
STATE_MARK={"approved":("✓","green"),"running":("▸","green"),"done":("✓","green"),"rejected":("✗","red"),"failed":("✗","red"),
            "expired":("⊘","grey"),"stale":("⊘","grey"),"unknown":("?","grey")}
RISK_STYLE={"safe":"green","spends":"yellow","deletes":"red"}
AI_CALLS=12   # recent llm_calls rows the AI view lists
TAIL=11       # the width a decision row keeps for its age, ◷ time left or "<state> <age>"
UNSEEN=object()   # no event id read yet
VIEWS={"journal":("journal_view","reading the journal…"),"bus":("bus_view","reading the events…"),
       "librarian":("knowledge_view","reading the librarian's status…"),"mind":("mind_view","reading the state of mind…"),
       "thoughts":("thoughts_view","reading the thoughts…")}   # Services & Tasks rows whose Enter opens a text view in leaf: (function, label)
MANAGED=("collector","summary","store","access","journal","bus","install")   # the Services & Tasks rows ↑↓ selects (o acts on collector, access and journal, u on install, Enter views journal and bus); Control.managed() adds the Running rows (runner, one per task, pause) and AI
BUS_VIEW=200   # events the Event bus row's Enter shows in leaf
EDITORS=("nano","vim","code","subl","emacs")   # what leaf --editor accepts
KEPT="unsaved copy kept in"                   # in run_leaf's message whenever the working copy must stay
ACCESS_PATH="System Settings › Privacy & Security › Files and Folders"   # where the owner lets the librarian read a refused folder
THOUGHTS_SINCE="24h"   # the stream of consciousness the Thoughts row's Enter shows (lucytop.py --thoughts --since)
THOUGHTS_WAIT=10.0     # seconds that --thoughts run may take before it is stopped


def run_key():
    """The key the grammar binds to run (B8 moved it to ! so g/G mean top/bottom everywhere), for the words a row says."""
    import lucytop.core.keys as lucy_keys
    return lucy_keys.key_for("control","run") or "!"


def leaf_hint(editor):
    return f"leaf: Ctrl-E edits in {editor} · q returns"
PROMPT_MODES={"1":"effective","2":"base","3":"yours","4":"diff"}
ENTER=("\n","\r",curses.KEY_ENTER)
BACKSPACE=("\x7f","\b",curses.KEY_BACKSPACE)
UP=("k",curses.KEY_UP)
DOWN=("j",curses.KEY_DOWN)


def lock_reason(key):
    """Why a setting is not editable: the code-level deny list, or simply absent from config/schema.yaml."""
    if any(fnmatch.fnmatchcase(key,pattern) for pattern in lucy_config.DENIED):
        return "locked: security boundary, never editable"
    return "not in the settings schema; edit config/ by hand"


def show(value):
    if isinstance(value,bool):
        return "true" if value else "false"
    if isinstance(value,(list,dict)):
        return json.dumps(value)
    return "-" if value is None else str(value)


def age_text(seconds):
    if seconds is None:
        return "never"
    seconds=max(0,int(seconds))
    return f"{seconds}s" if seconds<60 else f"{seconds//60}m" if seconds<3600 else f"{seconds//3600}h"


def visible(entries,filter=""):
    needle=filter.strip().lower()
    found=[e for e in entries if not needle or needle in e["key"].lower() or needle in (e.get("desc") or "").lower()]
    return sorted(found,key=lambda e:not e["editable"])   # editable first, file order kept


RESTART_TARGETS=[("lucytop.yaml","collector.","the collector"),("lucytop.yaml","intervals.jobs.","the collector"),
                 ("lucytop.yaml","lazy.","Lazy Terminal"),("lucytop.yaml","ui.control","Lucy Control"),
                 ("lucytop.yaml","limits.read_pane_lines","Lucy Claude"),("lucytop.yaml","limits.log_lines_kept","the Logs pane"),
                 ("lucytop.yaml","limits.","Lazy Terminal"),("data/system_logs.yaml","","the Logs pane"),
                 ("data/connections.yaml","","the Connections pane"),("data/lazy_route.yaml","","Lazy Terminal")]


def restart_target(entry):
    """Which process reads a restart setting once at its start (see config/schema.yaml)."""
    path,name=entry["path"],entry.get("file") or entry.get("key","lucytop.yaml:").partition(":")[0] or "lucytop.yaml"
    return next((what for file,prefix,what in RESTART_TARGETS if name==file and path.startswith(prefix)),"the dashboard panes")


def restart_now(target,tmux=None):
    """Restart what reads a [restart] setting (beta B37; ui.restart.panes maps restart_target()'s words to a pane's
    session option, or "collector"): the collector's login service (kickstart) or its hidden window, else the pane,
    respawned with its own command. Runs on the pool after the ⚠."""
    import lucytop.plane.service as lucy_service
    tmux=tmux or tmux_call
    what=(lucy_config.get("ui.restart.panes") or {}).get(target)
    if what is None:
        raise LookupError(f"{target} has no restart here")
    if what=="collector":
        state=lucy_service.status()
        if state.get("installed") and state.get("loaded"):
            return lucy_service.restart()
        tmux("respawn-pane","-k","-t","main:collector")
        return f"Restarted {target}"
    pane=tmux("show-options","-qv","-t","main","@lucy_"+what)
    if not pane.startswith("%"):
        raise LookupError(f"{target} is not open")
    tmux("respawn-pane","-k","-t",pane)
    return f"Restarted {target}"


def setting_unit(entry):
    """The unit of a setting, from ui.settings.units (its last path part's suffix -> unit); "" when none fits."""
    name=entry["path"].rsplit(".",1)[-1]
    units=lucy_config.get("ui.settings.units") or {}
    found=next((unit for suffix,unit in units.items() if name==suffix.lstrip("_") or name.endswith(suffix)),"")
    words=set(re.findall(r"[a-z]+",str(entry.get("desc") or "").lower()))   # else a unit word its description uses
    return found or next((unit for word,unit in (lucy_config.get("ui.settings.desc_units") or {}).items() if word in words),"")


def setting_range(entry):
    """The allowed values in words, from the schema (min-max, choices, type)."""
    words=lucy_config.get("ui.settings.words")
    if "choices" in entry:
        return " | ".join(map(show,entry["choices"]))
    if "min" in entry or "max" in entry:
        return f"{show(entry.get('min','…'))}–{show(entry.get('max','…'))}"
    return words["types"].get(entry.get("type"),"")


def setting_value(entry,value):
    """A value as one short phrase: a regex, list or mapping goes behind Enter (B29), a number gets its unit."""
    words=lucy_config.get("ui.settings.words")
    if entry.get("type")=="regex":
        return words["regex"]
    if isinstance(value,(list,dict)):
        return words["list" if isinstance(value,list) else "map"].format(n=len(value))
    if isinstance(value,str) and len(value)>int(words["inline_max"]):
        return words["text"].format(n=len(value.split()))
    unit=setting_unit(entry) if isinstance(value,(int,float)) and not isinstance(value,bool) else ""
    return show(value)+(" "+unit if unit else "")


def setting_area(entry):
    """B44: the part of LucyTop a setting belongs to, in plain words (ui.settings.areas: per file, or per top-level key
    of lucytop.yaml); else its first key part, as words."""
    areas=lucy_config.get("ui.settings.areas") or {}
    got=areas.get(entry.get("file") or "lucytop.yaml")
    first=entry["path"].split(".",1)[0]
    if isinstance(got,dict):
        got=got.get(first)
    return str(got or first.replace("_"," ").capitalize())


def setting_label(entry,most=None):
    """B44: a setting's plain label: its area, then its description's first clause (schema.yaml desc), else its key
    in words; cut to most cells (default ui.settings.words label_max)."""
    desc=" ".join(str(entry.get("desc") or "").split())
    short=re.split(r"; | \(|: | — ",desc,maxsplit=1)[0].rstrip(".") if desc else entry["path"].rsplit(".",1)[-1].replace("_"," ")
    most=most or int((lucy_config.get("ui.settings.words") or {}).get("label_max") or 70)
    area=f"{setting_area(entry)} › "
    return area+lucy_layout.elide(short[:1].upper()+short[1:],max(6,most-len(area)),"end")


def settings_lines(entries,width,filter="",selected=0):
    """One row per setting, cut to the width: path = value unit (yours; default …) · range · description [restart]. A
    regex, list or mapping value shows as a phrase (Enter shows it whole). A locked row shows 🔒 (and why, when selected)."""
    rows=visible(entries,filter)
    if not rows:
        return [lucy_layout.fit("No settings match"+(f" “{filter}”" if filter else ""),width)]
    words=lucy_config.get("ui.settings.words")
    out=[]
    for i,e in enumerate(rows):
        mark="▶ " if i==selected else "  "
        # B44: "after restart" in words (B37: ! restarts what reads it, said on the selected row)
        tail=("  "+words["after_restart_selected"].format(key=run_key()) if i==selected else "  "+words["after_restart"]) if e.get("apply")=="restart" else ""
        most=int(words.get("label_max") or 70)
        if not e["editable"]:
            value=f"  🔒 {setting_value(e,e['default'])}"
            head=setting_label(e,min(most,max(16,width-len(value)-4)))+value+(f"  {lock_reason(e['key'])}" if i==selected else "")+f" · {e['path']}"
            tail=""
        else:
            value=" = "+(words["yours"].format(value=setting_value(e,e["yours"]),default=setting_value(e,e["default"]))
                         if e["yours"] is not None else words["default"].format(value=setting_value(e,e["default"])))
            if i==selected and tail and width-len(tail)-len(value)-4<16:   # narrow: the short mark, so label and value show
                tail="  "+words["after_restart"]
            head=setting_label(e,min(most,max(16,width-len(tail)-len(value)-4)))+value   # the value always shows
            head+="".join(f" · {part}" for part in (setting_range(e),e["path"]) if part)   # the key last: experts find it, / finds it
        out.append(lucy_layout.fit(mark+head,width-len(tail))+tail)
    return out


def setting_detail(entry,file_text):
    """Enter on a setting (the leaf): what it is, its unit and range, its whole value (a regex or JSON value too), then
    the file it lives in."""
    words=lucy_config.get("ui.settings.words")
    def whole(value):
        return fenced("json",json.dumps(value,indent=1,ensure_ascii=False)) if isinstance(value,(list,dict)) else f"`{show(value)}`"
    out=[f"# {entry['path']}","",entry.get("desc") or words["no_desc"],""]
    for label,value in ((words["unit"],setting_unit(entry)),(words["range"],setting_range(entry)),
                        (words["applies"],words["apply"].get(entry.get("apply"),""))):
        if value:
            out.append(f"- {label}: {value}")
    out+=["",f"## {words['now']}","",whole(entry["effective"]),""]
    if entry.get("yours") is not None:
        out+=[f"## {words['default_head']}","",whole(entry["default"]),""]
    out+=[f"## {entry['file']}","",words["file_note"],"",fenced("yaml",file_text)]
    return "\n".join(out)


def cadence(name,period,watched,metric,floor):
    """What the collector actually does for a job: watched jobs run at their interval, unwatched state jobs at
    max(interval, floor), unwatched metric jobs not at all (lucy_collector.Collector._interval)."""
    if name in watched:
        return period
    return None if name in metric else max(period,floor)


def services_lines(status,readings,watched,width,jobs=None,metric=(),floor=None,now=None):
    """Collector state and heartbeat age, then each job: cadence, last-collected age, watched mark."""
    now=time.time() if now is None else now
    beat=status.get("beat_age")
    state="running" if status.get("alive") else "not running"
    out=[f"Collector  {state} · "+("no heartbeat" if beat is None else f"heartbeat {age_text(beat)} ago"),
         "Service    "+(("installed" if status.get("installed") else "not installed")+(" · loaded" if status.get("loaded") else "")
                       +(" · turned off by you" if status.get("disabled") else "")),
         "Jobs"]
    names=sorted(set(jobs or {})|set(readings))
    for name in names:
        reading=readings.get(name)
        period=(jobs or {}).get(name)
        if period is not None and floor is not None:
            every=cadence(name,period,watched,set(metric),float(floor))
        elif reading is not None:
            every=max(0,reading.expires_at-reading.collected_at)
        else:
            every=period
        text="idle (metric)" if every is None and period is not None else "-" if every is None else age_text(every)
        last="never" if reading is None else age_text(now-reading.collected_at)+" ago"
        flags=("  ● watched" if name in watched else "")+("  ✗ error" if reading is not None and reading.error else "")
        out.append(lucy_layout.fit(f"  {name:<20} every {text:<13} last {last}{flags}",width))
    return [lucy_layout.fit(line,width) for line in out]


def size_text(size):
    for unit in ("B","KB","MB","GB"):
        if size<1024 or unit=="GB":
            return f"{size:.0f} {unit}" if unit=="B" else f"{size:.1f} {unit}"
        size/=1024


def mb_text(size):
    v=size/1048576
    return size_text(size) if v<1 or v>=1024 else f"{v:.0f} MB" if v>=10 else f"{v:.1f} MB"


def budget_groups(size,b,now):
    """The Store row's parts in groups, each group starting its own line: the file and used/max (FULL), the biggest tables
    (row counts without dbstat), the last pass and eviction, and the data folder total against store.data_max_mb."""
    num=lambda v:f"{v:.0f}" if v>=10 else f"{v:.1f}"
    groups=[[f"{size_text(size)} file",f"used {num(b['used']/1048576)}/{num(b['max']/1048576)} MB"]+(["FULL: latest only"] if b.get("full") else [])]
    if b.get("top"):
        groups.append([f"{t} {mb_text(n)}" for t,n in b["top"]])
    elif b.get("counts"):
        groups.append([f"{t} {n} rows" for t,n in b["counts"].items()])
    last,ev=b.get("last") or {},b.get("evicted") or {}
    timing=[f"pass {age_text(now-last['at'])} ago" if last.get("at") is not None else "pass never"]
    if ev.get("rows"):
        rows=[f"{t} {n}" for t,n in ev["rows"].items()]
        timing+=[f"evicted {age_text(now-ev['at'])} ago: {rows[0]}"]+rows[1:]
    groups.append(timing)
    d=b.get("data")
    if d:
        unit,div=("GB",1073741824) if d["max"]>=1073741824 else ("MB",1048576)
        groups.append([f"data {num(d['total']/div)}/{num(d['max']/div)} {unit}"]+[f"{k} {mb_text(d[k])}" for k in ("baseline","catalog") if d.get(k)]
                      +(["over store.data_max_mb"] if d["total"]>d["max"] else []))
    return groups


def wrap_parts(label,groups,width):
    """Pack " · "-joined parts into lines of width: the first line starts with label, the rest are indented to it; each
    group starts a new line, and a part that does not fit moves to the next one."""
    pad=" "*len(label)
    out=[]
    for group in groups:
        line=""
        for part in group:
            if line and len((pad if out or line else label)+line+" · "+part)>width:
                out.append(line)
                line=part
            else:
                line=f"{line} · {part}" if line else part
        out.append(line)
    return [lucy_layout.fit((label if i==0 else pad)+line,width) for i,line in enumerate(out)]


def access_state(status):
    """on, off or partly on, from lucy_access.status(): on when the MCP server and the SessionStart hook are both there."""
    if status is None:
        return "checking…"
    both,either=status.get("server") and status.get("hook"),status.get("server") or status.get("hook")
    state="on" if both else "partly on ("+("MCP server" if status.get("server") else "SessionStart hook")+" only)" if either else "off"
    return state+("" if status.get("cli") else " · Claude Code CLI not found")


def manage_lines(extra,width,now=None):
    """The Summary, Store and Claude Code access rows (extra: load_rows() results merged; a missing key is loading)."""
    now=time.time() if now is None else now
    s,size,b=extra.get("summary"),extra.get("size",UNSEEN),extra.get("budget")
    def bad(value):
        return isinstance(value,dict) and "error" in value
    if s is None:
        summary="checking…"
    elif bad(s):
        summary=f"unavailable: {s['error']}"
    elif not s.get("built"):
        summary="not built yet · b builds it"
    else:
        tokens=s["chars"]//4
        summary=(f"core {s['chars']} chars ~{tokens}/{s['budget']} tokens"+(" · over budget" if tokens>s["budget"] else "")
                 +f" · built {age_text(now-s['built'])} ago")
    if size is UNSEEN:
        store=[["checking…"]]
    elif bad(size):
        store=[[f"unavailable: {size['error']}"]]
    elif size is None:
        store=[["not created yet"]]
    elif bad(b) or b is None:
        store=[[size_text(size),f"budget unavailable: {b['error']}" if b else "checking the budget…"]]
    else:
        store=budget_groups(size,b,now)
    access=extra.get("access")
    access=f"unavailable: {access['error']}" if bad(access) else access_state(access)
    return ([lucy_layout.fit(f"Summary    {summary}",width)]+wrap_parts("Store      ",store,width)
            +[lucy_layout.fit(f"Claude Code access  {access}",width)])


def install_line(extra,width):
    """The Install row: the installed version (install.json) against the checkout's, and whether u has work to do."""
    got=extra.get("install")
    if got is None:
        text="checking…"
    elif "error" in got:
        text=f"unavailable: {got['error']}"
    elif not got.get("installed"):
        text=f"not installed (checkout {got['checkout']}) · ./install.sh installs it"
    else:
        text=f"installed {got['version']} · checkout {got['checkout']}"+(" · u upgrades" if got.get("behind") else " · current")
    return lucy_layout.fit(f"Install    {text}",width)


def journal_line(extra,width,now=None):
    """The Journal row: recording on/off, entries of the last 24 h by source, open episodes, age of the newest entry."""
    got=extra.get("journal")
    if got is None:
        text="checking…"
    elif "error" in got:
        text=f"unavailable: {got['error']}"
    else:
        now=time.time() if now is None else now
        counts=sorted(got["counts"].items(),key=lambda kv:(-kv[1],kv[0]))
        parts=[f"{k} {n}" for k,n in counts] or ["no entries in 24 h"]
        if got["open"] or counts:
            parts.append(f"{got['open']} open episode{'' if got['open']==1 else 's'}")
        if got["last"] is not None:
            parts.append(f"last {age_text(max(0,now-got['last']))} ago")
        if got.get("dropped"):
            parts.append(f"dropped: {got['dropped']}")
        text=" · ".join([("on" if got["enabled"] else "off")]+parts)
    return lucy_layout.fit(f"Journal    {text}",width)


def bus_line(extra,width,now=None):
    """The Event bus row: the server's pid, subscribers and newest event, or why there is none (subscribers poll the store)."""
    got=extra.get("bus")
    if got is None:
        text="checking…"
    elif "error" in got:
        text=f"unavailable: {got['error']}"
    elif got.get("up"):
        now=time.time() if now is None else now
        last=f"last #{got.get('last_id')}"+(f" {age_text(max(0,now-got['last_at']))} ago" if got.get("last_at") else "")
        text=f"up · pid {got.get('pid')} · {got.get('clients')} subscribers · {last}"
    else:
        text=f"down — {got.get('reason') or 'no server'} (subscribers poll the store)"
    return lucy_layout.fit(f"Event bus  {text}",width)


def running_lines(extra,width,now=None):
    """[(row key, line)]: the Task runner (alive, heartbeat age, tasks.enabled), one row per task (trigger, last run and
    its outcome, model calls today against its budget, on/off), then Pause (who paused, since when)."""
    got=extra.get("running")
    if got is None or "error" in got:
        why="checking…" if got is None else f"unavailable: {got['error']}"
        return [("runner",lucy_layout.fit(f"Task runner  {why}",width)),("pause",lucy_layout.fit(f"Pause      {why}",width))]
    now=time.time() if now is None else now
    beat=got.get("beat")
    alive=beat is not None and now-beat<=got["alive"]
    out=[("runner",("Task runner  "+("running" if alive else "not running")+" · "
                    +("no heartbeat" if beat is None else f"heartbeat {age_text(now-beat)} ago")+" · "+("on" if got["enabled"] else "off")))]
    for t in got["tasks"]:
        last=t["last"]
        when="last never" if last is None else f"last {age_text(now-(last['ended'] or last['created']))} ago {last['state']}"
        body=f"invalid: {t['problem']}" if t["problem"] else f"{t['trigger']:<18} {when}  today {t['calls']}/{t['cap']} calls"
        out.append((f"task:{t['name']}",f"  {t['name']:<14} {body}  "+("on" if t["enabled"] else "off")))
    st=got.get("paused")
    if st:
        since=time.strftime("%H:%M:%S",time.localtime(st["at"])) if st.get("at") else "?"
        pause=f"⏸ PAUSED since {since} by {st['by']} · o resumes"
    else:
        pause="running · o pauses background work (F12)"
    out.append(("pause",f"Pause      {pause}"))
    return [(key,lucy_layout.fit(line,width)) for key,line in out]


def librarian_running(got,now=None):
    """The librarian is running when its recall socket answers or its heartbeat (scope librarian) is fresh."""
    if not got or "error" in got:
        return False
    now=time.time() if now is None else now
    beat=got.get("beat")
    return bool((got.get("status") or {}).get("up")) or (beat is not None and now-beat<=got["alive"])


def knowledge_lines(extra,width,now=None):
    """[(row key, [lines])], one line per row (owner beta round 1: "over verbosity"; key hints and explanations live in
    the leaf on Enter): Librarian (alive, embedder or "keyword only: <reason>", vectors, awake | dreaming: <step> |
    waiting for idle, queue, indexing progress, knowledge.enabled, "needs access: <folders>" macOS refused), one row per indexer (docs, last run, errors), Mind (nodes, open edges, each voice's working-set
    size, monologue entries today, hypotheses against their cap) and Thoughts (Enter opens the stream)."""
    now=time.time() if now is None else now
    got,mind=extra.get("knowledge"),extra.get("mind",UNSEEN)
    out=[]
    if got is None or "error" in got:
        why="checking…" if got is None else f"unavailable: {got['error']}"
        out.append(("librarian",[f"Librarian  {why}"]))
        st={}
    else:
        st=got.get("status") or {}
        beat=got.get("beat")
        parts=["running" if librarian_running(got,now) else "not running",
               "no heartbeat" if beat is None else f"heartbeat {age_text(max(0,now-beat))} ago"]
        if st.get("up"):
            parts.append(f"keyword only: {st.get('reason') or 'no model'}" if st.get("keyword_only") else f"model {st.get('model')}")
            parts.append(f"{st.get('vectors',0)} vectors")
            if st.get("halted"):
                parts.append("paused (F12)")
            parts.append(got.get("dream") or "awake")
            queue=st.get("queue") or []
            parts.append(f"queue {len(queue)}")
            if queue:
                p=got.get("progress") or {}
                parts.append(f"indexing {queue[0]}"+(f" {p.get('done')}/{p.get('total')}" if p.get("indexer")==queue[0] else ""))
        parts.append("on" if got.get("enabled") else "off")
        if got.get("access"):   # one line per row: the folders here, how to grant them in the leaf (Enter)
            parts.append("needs access: "+", ".join(got["access"]))
        out.append(("librarian",["Librarian  "+" · ".join(parts)]))
        for ix in got.get("indexers") or ():
            last,docs=ix.get("last"),ix.get("docs",0)
            count=f"{docs} doc{'' if docs==1 else 's'}"
            if last:
                errors=int(last.get("errors") or 0)
                body=f"{count} · last {age_text(max(0,now-float(last['at'])))} ago · {errors} error{'' if errors==1 else 's'}"
            else:
                body=f"{count} · not run yet"
            out.append((f"index:{ix['name']}",[f"  {ix['name']:<10} {body}"]))
    if mind is UNSEEN:
        text="checking…"
    elif isinstance(mind,dict) and "error" in mind:
        text=f"unavailable: {mind['error']}"
    elif mind is None:
        text="not started yet (the librarian starts it)"
    else:
        h=st.get("hypotheses") or mind.get("hypotheses") or {}
        working=", ".join(f"{v} {n}" for v,n in (mind.get("working") or {}).items())
        text=(f"{mind['nodes']} nodes · {mind['edges']} edges · held {working} · {mind['monologue']} notes today"
              +(f" · hypotheses {h['count']}/{h['max']}" if h else ""))
    out.append(("mind",[f"Mind       {text}"]))
    out.append(("thoughts",["Thoughts   the stream of consciousness"]))
    return [(key,[lucy_layout.fit(line,width) for line in lines]) for key,lines in out]


def ai_line(extra,width):
    """The AI row: how many profiles are ready and how many providers answer; Enter opens the AI view."""
    got=extra.get("ai")
    if got is None:
        text="checking…"
    elif "error" in got:
        text=f"unavailable: {got['error']}"
    else:
        ready=sum(p["problems"]==[] for p in got["profiles"])
        up=sum(bool(p.get("ok")) for p in got["providers"])
        text=f"{len(got['profiles'])} profiles · {ready} ready · providers {up}/{len(got['providers'])} available · Enter opens"
    return lucy_layout.fit(f"AI         {text}",width)


def models_line(extra,width):
    """The interim Models·GPU row (Track R renders the section): servers up, loaded models and their memory, GPU %, free
    memory (free + inactive) against the load threshold; Enter opens the Models·GPU view."""
    got=extra.get("models")
    if got is None:
        text="checking…"
    elif "error" in got:
        text=f"unavailable: {got['error']}"
    else:
        up=[s for s in got["servers"] if s.get("up")]
        loaded=[m for m in got["models"] if m.get("loaded")]
        parts=[f"{len(up)}/{len(got['servers'])} servers up" if got["servers"] else "no model servers yet"]
        if got["servers"]:
            parts.append(f"{len(loaded)} loaded ({lucy_model_jobs.gb(sum(m.get('mem_bytes') or 0 for m in loaded))})")
        g=got["gpu"].get("GPU")
        parts.append(f"GPU {g:.0f}%" if isinstance(g,(int,float)) else "GPU ?")
        mem=got["memory"]
        if mem["free"] is None:
            parts.append("free ?")
        else:
            under=mem["free"]<mem["threshold"]
            parts.append(f"free {lucy_model_jobs.gb(mem['free'])} {'<' if under else '·'} threshold {lucy_model_jobs.gb(mem['threshold'])}")
        text=" · ".join(parts)+" · Enter opens"
    return lucy_layout.fit(f"Models·GPU {text}",width)


def models_items(got):
    """The Models·GPU view's selectable entries: each server, then its models: [("server"|"model", record)]."""
    if not got or "error" in got:
        return []
    out=[]
    for s in got["servers"]:
        out.append(("server",s))
        out+=[("model",m) for m in got["models"] if m.get("server")==s.get("id")]
    return out


def models_lines(got,width,selected=0):
    """The Models·GPU view: servers with their models, then the GPU and memory. [(text, style, item index or None)]."""
    if got is None:
        return [("loading…","dim",None)]
    if "error" in got:
        return [(lucy_layout.fit(f"unavailable: {got['error']}",width),"bad",None)]
    out=[("Servers and models","head",None)]
    for i,(kind,r) in enumerate(models_items(got)):
        mark="▶ " if i==selected else "  "
        text=(f"{mark}{r['id']:<12} {lucy_model_jobs.server_value(r)}" if kind=="server"
              else f"{mark}  {r.get('name')}  {lucy_model_jobs.model_value(r)}")
        out.append((lucy_layout.fit(text,width),"select" if i==selected else "bad" if kind=="server" and not r.get("up") else "norm",i))
    if not got["servers"]:
        out.append(("  no model servers yet (probed: config/data/llm_providers.yaml bases, models.extra_ports, listening processes)","dim",None))
    out.append(("GPU and memory","head",None))
    out+=[(lucy_layout.fit(f"  {k:<22} {v}",width),"norm",None) for k,v in got["gpu"].items()]
    mem=got["memory"]
    out.append((lucy_layout.fit(f"  free + inactive        {lucy_model_jobs.gb(mem['free'])} of {lucy_model_jobs.gb(mem['total'])} · load threshold {lucy_model_jobs.gb(mem['threshold'])}",width),"norm",None))
    return out


def ai_lines(got,width,selected=0,now=None):
    """The AI view: Profiles (provider/model, fallbacks, ready or the first problem), Providers (available or why, billing,
    24 h usage), Recent calls (llm_calls). [(text, style, profile index or None)]."""
    if got is None:
        return [("loading…","dim",None)]
    if "error" in got:
        return [(lucy_layout.fit(f"unavailable: {got['error']}",width),"bad",None)]
    now=time.time() if now is None else now
    out=[("Profiles","head",None)]
    for i,p in enumerate(got["profiles"]):
        route=f"{p['provider']}/{p['model'] or 'default'}"
        backs=", ".join(str(f.get("provider") if isinstance(f,dict) else f) for f in p["fallbacks"]) or "-"
        state="checking…" if p["problems"] is None else role_state(p["problems"],p.get("offline"),p.get("paused"),now)
        text=f"{'▶ ' if i==selected else '  '}{p['name']:<14} {p['role'] or '-':<9} {route:<22} fallbacks {backs}  {state}"
        out.append((lucy_layout.fit(text,width),"select" if i==selected else "bad" if p["problems"] or p.get("offline") else "norm",i))
    out.append(("Providers","head",None))
    for v in got["providers"]:
        if v.get("checking"):
            state="still checking…"
        else:
            import lucytop.models.jobs as lucy_model_jobs   # B66: an optional server nobody started, in plain words
            state=("available" if v["ok"] else lucy_model_jobs.not_running(v["why"]) or f"unavailable — {v['why']}")+f" · {v['billing']}"
            use=v.get("usage")
            if use:
                state+=f" · 24h {use['calls']} calls, {use['ok']} ok, {use['failed']} failed, avg {use['ms']:.0f}ms"
        out.append((lucy_layout.fit(f"  {v['id']:<10} {state}",width),"norm",None))
    out.append(("Recent calls","head",None))
    for r in got["calls"]:
        when=datetime.fromtimestamp(r["at"]).strftime("%H:%M:%S")
        text=(f"  {when}  {r['role'] or '-':<9} {r['provider']}/{r['model'] or 'default'}  {(r['ms'] or 0)/1000:.1f}s  {r['outcome']}  "
              f"{size_text(r['in_bytes'] or 0)}→{size_text(r['out_bytes'] or 0)}")
        out.append((lucy_layout.fit(text,width),"dim" if str(r["outcome"]).startswith("skipped") else "bad" if r["outcome"]!="ok" else "norm",None))
    if not got["calls"]:
        out.append((lucy_layout.fit(lucy_help.empty("ai_calls","(no calls yet)"),width),"dim",None))
    return out


def prompt_lines(name,layers,mode,width):
    """The prompt text in one layer, or a unified diff of base against yours."""
    yours,base=layers.get("yours"),layers.get("base","")
    note=("yours" if yours is not None else "base, no override") if mode=="effective" else mode
    out=[lucy_layout.fit(f"{name} · {note}",width)]
    if mode=="diff":
        if yours is None:
            return out+["(no personal override to compare)"]
        diff=list(difflib.unified_diff(base.splitlines(),yours.splitlines(),"base","yours",lineterm="",n=1))
        if not diff:
            return out+["(identical to base)"]
        for line in diff:
            if line[:1] in "+- " and not line.startswith(("---","+++")):
                out.extend(line[0]+piece for piece in lucy_layout.wrap(line[1:],max(1,width-1),True))
            else:
                out.append(lucy_layout.fit(line,width))
        return out
    text={"effective":layers.get("effective",""),"base":base,"yours":yours}[mode]
    if text is None:
        return out+["(no personal override; press e to write one)"]
    return out+lucy_layout.wrap(text,width,True)


def version_lines(versions,width,selected=0):
    """Saved versions of a prompt, newest first; Enter restores the selected one."""
    if not versions:
        return ["No saved versions"]
    out=[]
    for i,v in enumerate(versions):
        when=datetime.fromtimestamp(v["created"]).strftime("%m-%d %H:%M:%S")
        what="reset to base" if not v["text"] else f"{len(v['text'])} chars"+("  (redacted, can't restore)" if v.get("redacted") else "")
        out.append(lucy_layout.fit(("▶ " if i==selected else "  ")+f"{when}  {what}"+("  ● active" if v["active"] else ""),width))
    return out


def icon_set():
    """The action kind icons: ui.icons, or ui.icons_ascii when ui.ascii_icons is chosen or the terminal's encoding
    cannot draw them (not UTF-8)."""
    plain=bool(lucy_config.get("ui.ascii_icons"))
    if not plain:
        plain="utf8" not in (locale.getpreferredencoding(False) or "").lower().replace("-","")
    return lucy_config.get("ui.icons_ascii" if plain else "ui.icons") or {}


def meta_items(data):
    """What ↑↓ moves over in Command & Decisions: ("open", Action) newest first, then ("recent", Action)."""
    data=data or {}
    return [("open",a) for a in data.get("open",())]+[("recent",a) for a in data.get("recent",())]


def decision_row(a,width,now,icons,soon,stale=None,new=False,selected=False):
    """(text, segments) of one action: <state marker> <icon> <kind>  <title>  <risk word>  <age / ◷ expiry>. The marker
    and the risk word carry the colour; a closed (or stale, or expired) row names its state beside its age."""
    state=None
    if stale or a.state=="stale":
        (mark,tone),state=STATE_MARK["stale"],"stale"
    elif a.state=="proposed" and now>a.expires:
        (mark,tone),state=STATE_MARK["expired"],"expired"
    elif a.state=="proposed":
        mark,tone=("●","new") if new else (" ","norm")
    else:
        (mark,tone),state=STATE_MARK.get(a.state,("?","grey")),a.state
    if state:
        tail,tail_tone=f"{state} {age_text(now-(a.decided_at or a.created))}",tone
    elif a.expires-now<=soon:
        tail,tail_tone=f"◷ {age_text(a.expires-now)}","yellow"
    else:
        tail,tail_tone=age_text(now-a.created),"dim"
    base="select" if selected else "norm"
    head=("▶ " if selected else "  ")
    kind=f" {icons.get(a.kind,'?')} {a.kind:<9} "
    risk=max(len(r) for r in lucy_actions.RISKS)
    room=max(1,width-len(head)-len(mark)-len(kind)-risk-max(len(tail),TAIL)-4)   # risk words and tails line up
    title=lucy_layout.fit(" ".join(str(a.title).split()),room).ljust(room)   # verbatim: what is approved is what runs
    pieces=[(head,base),(mark,tone),(kind+title+"  ",base),(a.risk,RISK_STYLE.get(a.risk,base)),(" "*(risk-len(a.risk)+2),base),(tail,tail_tone)]
    return "".join(p for p,_ in pieces),pieces


def meta_lines(data,width,selected=0,now=None,looked=(),icons=None,soon=None):
    """[(text, style or segments, item index or None)]: Open (newest first, a row not yet looked at marked new), then
    Recent (the last closed ones)."""
    now=time.time() if now is None else now
    icons=icon_set() if icons is None else icons
    soon=float(lucy_config.get("actions.soon_seconds")) if soon is None else soon
    stale=(data or {}).get("stale") or {}
    out=[("Open","head",None)]
    items=meta_items(data)
    for i,(group,a) in enumerate(items):
        if group=="recent" and (i==0 or items[i-1][0]=="open"):
            if not any(g=="open" for g,_ in items):
                out.append((lucy_layout.fit(lucy_help.empty("decisions_open","(nothing waiting on you)"),width),"dim",None))
            out.append(("Recent","head",None))
        text,pieces=decision_row(a,width,now,icons,soon,stale.get(a.id),a.state=="proposed" and a.id not in looked,i==selected)
        out.append((text,pieces,i))
    if not any(g=="open" for g,_ in items) and not any(g=="recent" for g,_ in items):
        out.append((lucy_layout.fit(lucy_help.empty("decisions_open","(nothing waiting on you)"),width),"dim",None))
    if not any(g=="recent" for g,_ in items):
        out+=[("Recent","head",None),(lucy_layout.fit(lucy_help.empty("decisions_recent","(none yet)"),width),"dim",None)]
    return out


def item_key(item):
    """A decision's identity across reloads: its action id."""
    return None if item is None else item[1].id


def run_editor(path):
    """Fallback when leaf is not installed (or not in tmux): curses is suspended and $EDITOR (default nano) runs."""
    editor=shlex.split(os.environ.get("EDITOR") or "nano")
    subprocess.run([*editor,str(path)],check=False)


def editor_name(env=None):
    """leaf's --editor: $VISUAL then $EDITOR when it is a bare name leaf accepts, else ui.control.editor (default nano)."""
    env=os.environ if env is None else env
    for var in ("VISUAL","EDITOR"):
        try:
            words=shlex.split(env.get(var) or "")
        except ValueError:
            words=[]
        if len(words)==1 and os.path.basename(words[0]) in EDITORS:
            return os.path.basename(words[0])
    try:
        chosen=lucy_config.get("ui.control.editor")
    except KeyError:
        chosen="nano"
    return chosen if chosen in EDITORS else "nano"


def tmux_call(*args,timeout=3):
    """One bounded tmux call on LucyTop's own socket (LUCYTOP_SOCKET for a scratch copy). Runs on the pool only."""
    exe=shutil.which("tmux")
    if not exe:
        raise RuntimeError("tmux not found")
    result=subprocess.run([exe,"-L",lucy_config.tmux_socket(),*args],capture_output=True,text=True,timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"tmux {args[0]}: {result.stderr.strip() or result.returncode}")
    return result.stdout.strip()


def detach():
    """B40's quit: detach this terminal (the client showing this pane) (LucyTop, its voices and the collector keep
    running; `lucytop` reattaches). Bounded tmux calls; runs on a daemon thread, never the curses one."""
    pane=os.environ.get("TMUX_PANE")
    wait=float(lucy_config.get("ui.marks_timeout"))*4
    # only this terminal: the client showing this pane (another attached terminal stays attached)
    client=tmux_call("display-message","-p","-t",pane,"#{client_name}",timeout=wait) if pane else ""
    tmux_call("detach-client",*(("-t",client) if client else ()),timeout=wait)


def quit_confirm():
    """The ⚠ quit question (q at the top of Home, Q anywhere; owner ruling B40: it detaches only, never closes
    anything): a keys.Confirm whose y starts detach() on a daemon thread."""
    import threading
    def run():
        threading.Thread(target=lambda: _quietly(detach),name="lucytop-detach",daemon=True).start()
    return lucy_keys.Confirm(str(lucy_config.get("ui.quit.question")),run)


def _quietly(fn):
    try:
        fn()
    except Exception:
        pass


def edit_copy_path(kind,name):
    """The leaf working copy: <data>/prompts/edit/<name>.md for a prompt, <data>/config_edit/<file> for a config file."""
    if kind=="file":
        if name not in lucy_settings.file_names():
            raise ValueError(f"unknown config file: {name}")
        return lucy_config.data_dir()/"config_edit"/name
    if lucy_settings.doc_kind(name)=="spec":
        return lucy_config.data_dir()/"config_edit"/f"{name}.yaml"
    return lucy_config.data_dir()/"prompts"/"edit"/f"{name}.md"


def fenced(lang,text):
    """A Markdown code block whose fence is longer than any backtick run inside (prompts are Markdown themselves)."""
    fence="`"*max(3,1+max((len(run) for run in re.findall(r"`+",text)),default=0))
    return f"{fence}{lang}\n{text.rstrip(chr(10))}\n{fence}\n"


def view_copy_path(label):
    """A view-only copy handed to leaf (0400 while leaf runs, removed after)."""
    return lucy_config.data_dir()/"leaf"/f"{label}.md"


def save_text(kind,name,text):
    """Save edited text through lucy_settings (its validation and versioning); raises ValueError when refused.
    The one trailing newline an editor adds on save is dropped when the text it started from had none."""
    if kind=="file":
        out=lucy_settings.set_file(name,text)
        if not out["changed"]:
            return "no change"
        return f"saved v{out['version']} · {name}: "+", ".join(out["changed"][:4])+(" …" if len(out["changed"])>4 else "")
    start=lucy_settings.doc_layers(name)["effective"]
    if text.endswith("\n") and not start.endswith("\n"):
        text=text[:-1]
    if text==start:
        return "no change"
    lucy_settings.set_doc(name,text)   # the summary spec through lucy_summary.save_spec, a prompt through set_prompt
    return f"saved v{len(lucy_settings.doc_versions(name))} · {name}"


SAVE_WAIT=5.0   # most seconds run_leaf waits, after leaf exits, for a save still running on the watcher
VIEW_EDITED="view only — press e to edit; your changes were not saved"


def stamp(path):
    try:
        st=os.stat(path)
    except FileNotFoundError:
        return None
    return (st.st_mtime_ns,st.st_size)


def read_text(path):
    with open(path,encoding="utf-8",newline="") as f:
        return f.read()


def run_leaf(screen,path,editor,on_save,watch,mouse=None):
    """Hand this pane's terminal to leaf (curses suspended) until the user quits it. With on_save, a daemon thread
    polls path every watch seconds and calls on_save(text) once a change has settled: the same (mtime, size) on three
    polls in a row, so an editor's in-place save (truncate, then write) is never read half done, and only when the
    text differs from what on_save last got. After leaf exits, one final check compares the text itself.
    Returns the last message: the save result, the error, and "unsaved copy kept in <path>" when the last save
    failed, a save had not finished, or leaf did not exit cleanly. With on_save=None the copy is made 0400
    (view-only). mouse: whether the pane had mouse reporting on (default: stdout is a tty). Called from the curses
    thread on purpose: nothing else waits on it."""
    path=Path(path)
    leaf=shutil.which("leaf")
    if not leaf:
        return "leaf failed: leaf not found"+(f" · {KEPT} {path}" if on_save else "")
    if on_save is None:
        os.chmod(path,0o400)
    try:
        start=read_text(path)
    except (OSError,ValueError):
        start=None
    results,lock,stop=[],threading.Lock(),threading.Event()
    state={"text":start,"stamp":stamp(path),"seen":None,"count":0}
    def save(text):
        if text==state["text"]:
            return
        state["text"]=text
        try:
            results.append((str(on_save(text)),True))
        except Exception as exc:
            results.append((str(exc) or type(exc).__name__,False))
    def poll():
        now=stamp(path)
        if now is None or now==state["stamp"]:
            state["seen"],state["count"]=None,0
            return
        if now!=state["seen"]:
            state["seen"],state["count"]=now,1
            return
        state["count"]+=1
        if state["count"]<3:
            return
        state["stamp"],state["seen"],state["count"]=now,None,0
        try:
            text=read_text(path)
        except (OSError,ValueError) as exc:
            results.append((str(exc) or type(exc).__name__,False))
            return
        if stamp(path)==now:   # unchanged while it was read
            save(text)
        else:
            state["stamp"]=None
    def loop():
        while not stop.wait(watch):
            with lock:
                if not stop.is_set():
                    poll()
    mouse=sys.stdout.isatty() if mouse is None else mouse
    if mouse:
        mouse_mode(False)
    curses.def_prog_mode()
    curses.endwin()
    code,failed,watcher,unsettled=0,None,None,False
    try:
        if on_save:
            watcher=threading.Thread(target=loop,name="leaf-watch",daemon=True)
            watcher.start()
        try:
            code=subprocess.run([leaf,"--watch","--editor",editor,str(path)],check=False).returncode
        except (OSError,subprocess.SubprocessError) as exc:
            failed=str(exc) or type(exc).__name__
        stop.set()
        if on_save:
            if lock.acquire(timeout=SAVE_WAIT):
                try:
                    try:
                        save(read_text(path))
                    except (OSError,ValueError) as exc:
                        results.append((str(exc) or type(exc).__name__,False))
                finally:
                    lock.release()
            else:
                unsettled=True
            watcher.join(timeout=1.0)
            unsettled=unsettled or watcher.is_alive()
    finally:
        stop.set()
        curses.reset_prog_mode()
        screen.clear()
        if mouse:
            mouse_mode(True)
    trouble=f"leaf failed: {failed}" if failed else f"leaf exited {code}" if code else ""
    if on_save is None:
        try:
            edited=start is not None and read_text(path)!=start
        except (OSError,ValueError):
            edited=False
        return " · ".join(p for p in (trouble,VIEW_EDITED if edited else "") if p)
    if unsettled:
        trouble=" · ".join(p for p in (trouble,"a save was still running") if p)
    if not results and not trouble:
        return "no change"
    last,ok=results[-1] if results else ("",True)
    if ok and not trouble:
        return last
    parts=[trouble] if trouble else []
    if results:
        parts.append(last if ok else last+" · not saved")
    return " · ".join(parts+[f"{KEPT} {path}"])


class Control:
    """State and key handling for one pane. tick() and key() never wait on I/O."""
    def __init__(self,kind,pool=None,clock=time.monotonic,editor=run_editor,tmux=tmux_call,which=shutil.which,heal=None):
        self.kind,self.pool,self.clock,self.editor=kind,pool or ThreadPoolExecutor(max_workers=2),clock,editor
        self.tmux,self.which,self.heal=tmux,which,heal or request_heal
        self.fileview=False     # Settings: F toggles keys / whole files
        self.leaf=which("leaf") # leaf renders and edits in this pane when found; refreshed on each key
        self.leaf_job=None      # a leaf run waiting for the curses loop: fn(screen)
        self.mouse=None         # view() sets whether mouse reporting is on; run_leaf turns it off and back on
        self.pending={}
        self.message=("",False)
        self.mode=None          # None, "edit" or "filter"
        self.buf=self.err=""
        self.confirm=None       # (text, action)
        self.external=None
        self.sel=self.offset=self.scroll=0
        self.rowmap=[]          # Command & Decisions: item index per body row (None for a group heading)
        self.top,self.rows=1,1
        self.working=""
        self.dirty=True
        self.need=True          # (re)load the pane's data
        self.entries=[]
        self.filter=""
        self.target=None
        self.snap=None
        self.due=self.check_due=0.0   # next store read; next launchctl/systemctl check
        self.loaded=None
        self.names=[]
        self.layers={}
        self.retry={}           # prompt name -> clock time before which a failed layers load is not retried
        self.pmode="effective"
        self.versions=None
        self.vsel=0
        self.data=None          # Command & Decisions: {"open", "recent", "stale", "event"} (load_meta)
        self.seen=UNSEEN        # Command & Decisions, Context & Prompts: newest change event id shown (None: no events)
        self.looked=set()       # Command & Decisions: action ids the cursor has rested on (no longer marked new)
        self.redraw_due=0.0     # Command & Decisions: ages and ◷ expiries are redrawn every refresh_seconds
        self.aiview=False       # Services & Tasks: the AI view (Enter on the AI row) is open
        self.ai_due=0.0         # when the AI view reads its data again
        self.modelsview=False   # Services & Tasks: the Models·GPU view (Enter on the Models·GPU row) is open
        self.extra={}           # Services & Tasks: the Summary, Store and Claude Code access rows (load_rows)
        self.rowkey=MANAGED[0]  # Services & Tasks: the selected row, by key (the list's length changes with tasks.yaml)
        self.mark_due=0.0       # when the first change-event read may (re)start
        self.follower=None      # Settings, Context & Prompts, Command & Decisions: change events from the bus, after one first read

    def close(self):
        if self.follower is not None:
            self.follower.close()
        self.pool.shutdown(wait=False,cancel_futures=True)

    def follow(self,now,handler,ready=True):
        """One store read gives the newest change event (and the newest event id); from then on a bus Follower
        delivers change events, drained here without waiting, and no pane polls the events table."""
        topics,sql=(DECISION_TOPICS,DECISION_EVENTS) if self.kind=="meta" else (CHANGE_TOPICS,CHANGE_EVENTS)
        if self.follower is not None:
            got=self.follower.drain()
            if got:
                handler(max(e["id"] for e in got),None)
        elif ready and now>=self.mark_due and self.submit("events",lambda:change_mark(sql),self._mark(handler,topics)):
            self.mark_due=float("inf")

    def _mark(self,handler,topics=None):
        def done(result,error):
            if error:
                self.mark_due=self.clock()+float(lucy_config.get("ui.control.refresh_seconds"))
                return handler(None,error)
            handler(result[0],None)
            self.follower=lucy_bus.Follower(topics or CHANGE_TOPICS,after=result[1])
        return done

    # ---- background work
    def submit(self,slot,fn,done):
        if slot in self.pending:
            return False
        self.pending[slot]=(self.pool.submit(fn),done)
        return True

    def work(self,fn,done,label="working…"):
        if "work" in self.pending:
            self.message=("busy: "+(self.working or "working…"),True)
            return
        self.working=label
        self.submit("work",fn,done)

    def tick(self):
        """Swap in finished results and start due jobs; returns True when the screen should redraw."""
        for slot,(future,done) in list(self.pending.items()):
            if future.done():
                del self.pending[slot]
                try:
                    result,error=future.result(),None
                except Exception as exc:
                    result,error=None,exc
                done(result,error)
                self.dirty=True
        now=self.clock()
        if self.kind=="settings":
            if self.need and self.submit("load",lucy_settings.entries,self._entries):
                self.need=False
            self.follow(now,self._settings_events)
        elif self.kind=="services" and now>=self.due:
            timed=now>=self.check_due   # the service_seconds cadence (reset to 0 by f and by every action)
            check=timed or self.loaded is None
            if self.submit("load",lambda known=None if check else self.loaded:load_services(known),self._services):
                self.due=float("inf")
                if timed:   # an unknown launchctl answer (loaded None) asks again each load without re-arming the timer
                    self.check_due=now+float(lucy_config.get("ui.control.service_seconds"))
                # the store budget (row counts before a first pass) and ~/.claude.json (several MB) only on the launchctl cadence
                self.submit("rows",lambda full=timed:load_rows(full),self._rows)
                if timed and self.submit("ai",ai_data,self._ai):   # provider probes: on their own threads, bounded
                    self.ai_due=float("inf")
        if self.kind=="services" and self.aiview and now>=self.ai_due and self.submit("ai",ai_data,self._ai):
            self.ai_due=float("inf")
        elif self.kind=="prompts":
            if self.need and self.submit("load",doc_names,self._names):
                self.need=False
            name=self.name()
            if name and name not in self.layers and now>=self.retry.get(name,0.0):
                self.submit("layers",lambda n=name:(n,lucy_settings.doc_layers(n)),self._layers)
            self.follow(now,self._prompt_events)
        elif self.kind=="meta":
            if self.need and self.submit("load",load_meta,self._meta):
                self.need=False
            else:
                self.follow(now,self._events,"load" not in self.pending)
            if now>=self.redraw_due:
                self.dirty,self.redraw_due=True,now+float(lucy_config.get("ui.control.refresh_seconds"))
        dirty,self.dirty=self.dirty,False
        return dirty

    def _entries(self,result,error):
        if error:
            self.message=(lucy_plain.say(error,"control"),True)
        else:
            self.entries=result
            self.sel=min(self.sel,max(0,len(visible(result,self.filter))-1))

    def _services(self,result,error):
        self.due=self.clock()+float(lucy_config.get("ui.control.refresh_seconds"))
        if error:
            self.message=(lucy_plain.say(error,"control"),True)
        else:
            self.snap,self.loaded=result,result["status"].get("loaded")

    def _ai(self,result,error):
        self.extra["ai"]={"error":lucy_secrets.clean(str(error) or type(error).__name__)} if error else result
        self.ai_due=self.clock()+float(lucy_config.get("ui.control.refresh_seconds"))

    def _rows(self,result,error):
        """A periodic refresh: never sets the message line (it may hold an action's result); a failed read shows on
        its own row, and the rows it did not read keep their last values."""
        if not error:
            self.extra.update(result)

    def _meta(self,result,error):
        self.due=self.clock()+float(lucy_config.get("ui.control.refresh_seconds"))
        if error:
            self.message=(lucy_plain.say(error,"control"),True)
            return
        was=item_key(self.item())   # the selection follows its draft (or prompt), not its row
        self.data,self.seen=result,result["event"]
        keys=[item_key(item) for item in self.items()]
        self.sel=keys.index(was) if was in keys else min(self.sel,max(0,len(keys)-1))

    def _events(self,result,error):
        self.due=self.clock()+float(lucy_config.get("ui.control.refresh_seconds"))
        if not error and result!=self.seen:
            self.need=True

    def _prompt_events(self,result,error):
        """A prompt saved elsewhere (an applied draft, another pane): drop the cached layers so they load again."""
        self.due=self.clock()+float(lucy_config.get("ui.control.refresh_seconds"))
        if not error and result!=self.seen:
            if self.seen is not UNSEEN:
                self.layers.clear()
            self.seen=result

    def _settings_events(self,result,error):
        """A setting changed elsewhere (an applied draft, Lucy's setting(), another pane): load the entries again."""
        self.due=self.clock()+float(lucy_config.get("ui.control.refresh_seconds"))
        if not error and result!=self.seen:
            if self.seen is not UNSEEN:
                self.need=True
            self.seen=result

    def _names(self,result,error):
        self.names=result if not error else []
        if error:
            self.message=(lucy_plain.say(error,"control"),True)

    def _layers(self,result,error):
        if error:
            self.retry[self.name() or ""]=self.clock()+5.0
            self.message=(lucy_plain.say(error,"control"),True)
        else:
            self.layers[result[0]]=result[1]

    def _finished(self,reload=True):
        def done(result,error):
            self.working=""
            if error:
                self.message=(str(error) or type(error).__name__,True)
            else:
                self.message=(str(result),str(result).startswith("Failed"))
            if reload:
                self.need=True
                self.due=self.check_due=0.0
        return done

    # ---- keys
    def name(self):
        return self.names[self.sel] if self.names and 0<=self.sel<len(self.names) else None

    def items(self):
        return meta_items(self.data)

    def item(self):
        items=self.items()
        return items[self.sel] if items and 0<=self.sel<len(items) else None

    def rows_now(self):
        return visible(self.entries,self.filter)

    def key(self,key):
        """Returns "back", True (redraw) or False."""
        if key is None:
            return False
        if key==curses.KEY_F2:
            return "back"
        if key==curses.KEY_RESIZE:
            return True
        if isinstance(key,tuple):
            return self.mouse(key)
        self.dirty=True
        if self.confirm:
            text,action=self.confirm
            self.confirm=None
            if key in ("y","Y"):
                action()
            else:
                self.message=("cancelled",False)
            return True
        if self.mode:
            return self.typing(key)
        self.message=("",False)
        self.leaf=self.which("leaf")
        if key in ("q","Q","\x1b") and not (key=="\x1b" and self.filter) and not (self.versions is not None) and not self.aiview and not self.modelsview:
            return "back"
        return getattr(self,"on_"+self.kind)(key) or True

    def move(self,key,count,lines=1):
        step=-1 if key in UP else 1 if key in DOWN else -self.rows if key==curses.KEY_PPAGE else self.rows if key==curses.KEY_NPAGE else None
        if key in (curses.KEY_HOME,):
            return 0
        if key==curses.KEY_END:
            return max(0,count-1)
        return None if step is None else max(0,min(max(0,count-1),self.sel+step))

    def typing(self,key):
        if key=="\x1b":
            if self.mode=="filter":
                self.filter=""
            self.mode,self.err=None,""
            self.sel=0
        elif key in ENTER:
            if self.mode=="filter":
                self.mode=None
            else:
                self.save()
        elif key in BACKSPACE:
            self.buf=self.buf[:-1]
        elif isinstance(key,str) and key.isprintable() and len(self.buf)<500:
            self.buf+=key
        if self.mode=="filter":
            self.filter,self.sel=self.buf,0
        return True

    def files(self):
        return sorted({e["file"] for e in self.entries})

    def on_files(self,key):
        files=self.files()
        target=self.move(key,len(files))
        if target is not None:
            self.sel=target
        elif key=="F":
            self.fileview,self.sel=False,0
        elif key in ENTER and files and self.leaf:
            self.view_file(files[min(self.sel,len(files)-1)])
        elif key in ("e",*ENTER) and files:
            self.start_edit("file",files[min(self.sel,len(files)-1)])

    def on_settings(self,key):
        if self.fileview:
            return self.on_files(key)
        rows=self.rows_now()
        target=self.move(key,len(rows))
        if target is not None:
            self.sel=target
        elif key=="\x1b":
            self.filter,self.sel="",0
        elif key=="/":
            self.mode,self.buf="filter",self.filter
        elif key in ENTER and rows and self.leaf:
            self.view_file(rows[self.sel]["file"])
        elif key=="e" and rows:
            self.start_edit("file",rows[self.sel]["file"])
        elif key in ("=",*ENTER) and rows:
            entry=rows[self.sel]
            if not entry["editable"]:
                self.message=(lock_reason(entry["key"]),True)
            else:
                self.mode,self.buf,self.err,self.target="edit",show(entry["effective"]),"",entry
        elif key=="r" and rows:
            entry=rows[self.sel]
            if not entry["editable"]:
                self.message=(lock_reason(entry["key"]),True)
            elif entry["yours"] is None:
                self.message=(f"{entry['path']} is already the default",False)
            else:
                self.confirm=(f"⚠ Reset {entry['path']}?  Y yes · any other key cancels",
                              lambda:self.work(lambda:_reset(entry),self._finished()))
        elif key=="u":
            self.work(lambda:"Undone" if lucy_settings.undo() is not None else "Nothing to undo",self._finished())
        elif key=="F":
            self.fileview,self.sel=True,0

    def save(self):
        entry,text=self.target,self.buf
        if "work" in self.pending:
            self.err="busy: "+(self.working or "working…")
            return
        def done(result,error):
            self.working=""
            if error:
                self.err=str(error) or type(error).__name__   # the typed value stays
                return
            self.mode,self.err=None,""
            note=f"saved {entry['path']} = {show(result['value'])}"
            if entry.get("apply")=="restart":
                note+=f" · {run_key()} restarts {restart_target(entry)} to apply it"
            self.message=(note,False)
            self.need=True
            self.ai_due=0.0   # the AI view shows a model it just saved
        self.working="saving…"
        self.submit("work",lambda:lucy_settings.set_value(entry["key"],text),done)

    def managed(self):
        """The rows ↑↓ selects: MANAGED, then the Running rows (Task runner, one per task, Pause), AI, Models·GPU, and the knowledge
        rows (Librarian, one per indexer, Mind, Thoughts)."""
        got=self.extra.get("running") or {}
        know=self.extra.get("knowledge") or {}
        return MANAGED+("runner",*(f"task:{t['name']}" for t in got.get("tasks") or ()),"pause","ai","models",
                        "librarian",*(f"index:{i['name']}" for i in know.get("indexers") or ()),"mind","thoughts")

    def here(self):
        """The selected Services & Tasks row's key; a row that is gone (its task left tasks.yaml) clamps to AI, whose o
        acts on nothing, so an action key never lands on a row the owner did not see selected."""
        if self.rowkey not in self.managed():
            self.rowkey="ai"
        return self.rowkey

    @property
    def row(self):
        return self.managed().index(self.here())

    @row.setter
    def row(self,index):
        rows=self.managed()
        self.rowkey=rows[max(0,min(index,len(rows)-1))]

    def on_services(self,key):
        if self.aiview:
            return self.on_ai(key)
        if self.modelsview:
            return self.on_models(key)
        rows=self.managed()
        here=self.here()
        if key in DOWN and self.row<len(rows)-1:
            self.row+=1
        elif key in UP and self.scroll==0:
            self.row=max(0,self.row-1)
        elif key in UP+DOWN+(curses.KEY_PPAGE,curses.KEY_NPAGE,curses.KEY_HOME):   # past the rows: the job list scrolls
            step=1 if key in DOWN else -1 if key in UP else self.rows if key==curses.KEY_NPAGE else -self.rows
            self.scroll=0 if key==curses.KEY_HOME else max(0,self.scroll+step)
            if key==curses.KEY_HOME:
                self.row=0
        elif key=="o" and here=="access":
            status=self.extra.get("access")
            if status is None:
                self.message=("still loading…",False)
            else:
                on=bool(status.get("server") and status.get("hook"))
                fn,verb=(lucy_access.off,"off") if on else (lucy_access.on,"on")
                self.confirm=(f"⚠ Turn {verb} read-only LucyTop access for Claude Code?  Y yes · any other key cancels",
                              lambda:self.work(fn,self._finished(),f"working… (turning Claude Code access {verb})"))
        elif key=="o" and here=="journal":
            got=self.extra.get("journal")
            if got is None or "error" in got:
                self.message=("still loading…" if got is None else "the journal state is unavailable",False)
            else:
                on=bool(got["enabled"])
                verb="Stop" if on else "Start"
                self.confirm=(f"⚠ {verb} recording the journal?  Y yes · any other key cancels",
                              lambda:self.work(lambda:_set_journal(not on),self._finished(),f"working… ({verb.lower()}ping the journal)" if on else "working… (starting the journal)"))
        elif key in ENTER and here in VIEWS:
            self.view_rows(here)
        elif key in ENTER and here=="ai":
            self.aiview,self.sel,self.ai_due=True,0,0.0
        elif key in ENTER and here=="models":
            self.modelsview,self.sel=True,0
        elif key=="o" and here=="runner":
            got=self.extra.get("running")
            if got is None or "error" in got:
                self.message=("still loading…" if got is None else "the task runner state is unavailable",False)
            else:
                on=bool(got["enabled"])
                self.confirm=(f"⚠ Turn the task runner {'off' if on else 'on'}?  Y yes · any other key cancels",
                              lambda:self.work(lambda:_set_runner(not on),self._finished(),"working… (task runner)"))
        elif key=="o" and here.startswith("task:"):
            name=here[5:]
            task=next((t for t in (self.extra.get("running") or {}).get("tasks") or () if t["name"]==name),None)
            if task is not None:
                on=task["enabled"]
                self.confirm=(f"⚠ Turn {'off' if on else 'on'} task {name}?  Y yes · any other key cancels",
                              lambda:self.work(lambda:_set_task(name,not on),self._finished(),f"working… (task {name})"))
        elif key=="g" and here.startswith("task:"):
            name=here[5:]
            self.work(lambda:_run_task(name),self._finished(),f"queueing {name}…")
        elif key=="g" and (here=="librarian" or here.startswith("index:")):
            name=None if here=="librarian" else here[6:]
            got=self.extra.get("knowledge")
            if got is None:
                self.message=("still loading…",False)
            elif not librarian_running(got):
                self.message=("the librarian is not running: nothing would re-check"+("" if got.get("enabled") else " · o turns it on"),True)
            else:
                self.work(lambda:_reindex(name),self._finished(),f"asking the librarian to re-check {name or 'every indexer'}…")
        elif key=="g":
            self.message=("! runs a task now or re-indexes: select a task, the Librarian or an indexer row",False)
        elif key=="o" and here=="librarian":
            got=self.extra.get("knowledge")
            if got is None or "error" in got:
                self.message=("still loading…" if got is None else "the librarian state is unavailable",False)
            else:
                on=bool(got["enabled"])
                self.confirm=(f"⚠ Turn the librarian {'off' if on else 'on'}? (knowledge.enabled: indexing, embedding, recall by meaning)  Y yes · any other key cancels",
                              lambda:self.work(lambda:_set_knowledge(not on),self._finished(),"working… (librarian)"))
        elif key=="o" and here=="pause":
            self.work(_toggle_pause,self._finished(),"working… (pause)")
        elif key=="o" and here!="collector":
            self.message=("o acts on Collector, Claude Code access, the Journal, the Task runner, a task, Pause and the Librarian; b rebuilds the summary, p prunes the store, v compacts it, u upgrades",False)
        elif key=="u":
            got=self.extra.get("install")
            if got is None:
                self.message=("still loading…",False)
            elif not got.get("installed"):
                self.message=("LucyTop is not installed from this checkout: run ./install.sh",False)
            else:
                self.confirm=("⚠ Upgrade LucyTop now? (refresh the environment, rebuild changed Swift helpers, restart the collector)  Y yes · any other key cancels",
                              lambda:self.work(lucy_install.quiet_upgrade,self._finished(),"upgrading LucyTop…"))
        elif key=="b":
            self.work(_rebuild,self._finished(),"rebuilding the summary…")
        elif key=="p":
            self.confirm=("⚠ Run the retention pass now? (thin old history, fold metrics, evict over the size budget)  Y yes · any other key cancels",
                          lambda:self.work(_prune,self._finished(),"pruning the store…"))
        elif key=="v":
            self.confirm=("⚠ Compact the store now? (VACUUM, may take a while)  Y yes · any other key cancels",
                          lambda:self.work(_compact,self._finished(),"compacting the store (VACUUM)…"))
        elif key=="o":
            status=(self.snap or {}).get("status")
            if status is None:
                self.message=("still loading…",False)
            elif status.get("installed") and not status.get("disabled"):
                self.confirm=("⚠ Turn collector off?  Y yes · any other key cancels",
                              lambda:self.work(_turn_off,self._finished(),"working… (removing the collector service)"))
            else:
                self.work(_turn_on,self._finished(),"working… (installing the collector service)")
        elif key=="f":
            self.work(_refresh_now,self._finished(),"requesting refresh…")

    def on_ai(self,key):
        """The AI view: ↑↓ profile, Enter its context preview in leaf, = its model (saved through lucy_settings, the schema
        refuses a bad name), q back."""
        profiles=(self.extra.get("ai") or {}).get("profiles") or []
        target=self.move(key,len(profiles))
        if key in ("q","Q","\x1b"):
            self.aiview,self.sel=False,0
        elif target is not None:
            self.sel=target
        elif not profiles or self.sel>=len(profiles):
            self.message=("still loading…",False)
        elif key=="=":
            p=profiles[self.sel]
            self.mode,self.buf,self.err="edit",p["model"] or "null",""
            self.target={"key":f"lucytop.yaml:llm.profiles.{p['name']}.model","path":f"llm.profiles.{p['name']}.model","apply":"live"}
        elif key in ENTER:
            name=profiles[self.sel]["name"]
            def done(result,error):
                self.working=""
                if error:
                    self.message=(str(error) or type(error).__name__,True)
                else:
                    self.show_text(f"preview-{name}",lambda:result)
            self.work(lambda:_preview(name),done,f"reading the {name} preview…")

    def models_items(self):
        return models_items(self.extra.get("models"))

    def on_models(self,key):
        """The Models·GPU view: ↑↓ server or model; ! loads and s unloads the selected model now (as the owner: a load
        that would leave too little memory becomes a Decision); o starts a stopped server (a command typed into Lazy for
        your Enter) or stops a running one (a Decision, or a command), after a ⚠ confirmation; q back. On the pool."""
        items=self.models_items()
        target=self.move(key,len(items))
        if key in ("q","Q","\x1b"):
            self.modelsview,self.sel=False,0
            return
        if target is not None:
            self.sel=target
            return
        if key not in ("g","s","o"):
            return
        if not items or self.sel>=len(items):
            self.message=("still loading…" if self.extra.get("models") is None else "no model servers yet",False)
            return
        kind,r=items[self.sel]
        if key in ("g","s"):
            if kind!="model":
                self.message=("g and s act on a model: select a model under its server",False)
                return
            verb="load" if key=="g" else "unload"
            self.work(lambda:_model_light(verb,r["server"],r["name"]),self._finished(),f"{verb}ing {r['name']}…")
            return
        if kind!="server":
            self.message=("o starts or stops a server: select a server",False)
            return
        verb="stop" if r.get("up") else "start"
        self.confirm=(f"⚠ {verb.capitalize()} model server {r['id']}? (files a decision or a command for Lazy; nothing runs yet)  Y yes · any other key cancels",
                      lambda:self.work(lambda:_model_heavy(verb,r["id"]),self._finished(),f"working… ({verb} {r['id']})"))

    def view_rows(self,which):
        """Enter on Journal, Event bus, Librarian, Mind or Thoughts: its text view in leaf, view-only (VIEWS). Read on the
        pool; leaf opens on the next tick."""
        if not self.leaf:
            self.message=("leaf is not on PATH; Enter views the journal, bus, librarian, mind and thoughts in leaf",True)
            return
        def done(result,error):
            self.working=""
            if error:
                self.message=(str(error) or type(error).__name__,True)
            else:
                self.leaf_view(f"{which}.view",result)
        fn,label=VIEWS[which]
        self.work(globals()[fn],done,label)

    def on_prompts(self,key):
        if self.versions is not None:
            return self.on_versions(key)
        target=self.move(key,len(self.names))
        if target is not None and key not in (curses.KEY_PPAGE,curses.KEY_NPAGE):
            self.sel,self.scroll=target,0
        elif (key in PROMPT_MODES or key in ENTER) and self.leaf:
            if self.name():
                self.view_prompt(self.name(),"effective" if key in ENTER else PROMPT_MODES[key])
        elif key in PROMPT_MODES:
            self.pmode,self.scroll=PROMPT_MODES[key],0
        elif key==curses.KEY_NPAGE:
            self.scroll+=max(1,self.rows-2)
        elif key==curses.KEY_PPAGE:
            self.scroll=max(0,self.scroll-max(1,self.rows-2))
        elif key=="e" and self.name():
            self.start_edit("prompt",self.name())
        elif key=="r" and self.name():
            name=self.name()
            what=f"{name} to the repo default" if lucy_settings.doc_kind(name)=="spec" else f"{name} prompt"
            if (self.layers.get(name) or {}).get("yours") is None:
                self.message=(f"{name} has no personal override",False)
            else:
                self.confirm=(f"⚠ Reset your {what}?  Y yes · any other key cancels",
                              lambda:self.work(lambda:_reset_prompt(name),self._prompt_done(name)))
        elif key=="v" and self.name():
            name=self.name()
            self.submit("versions",lambda:lucy_settings.doc_versions(name),self._versions)

    def on_meta(self,key):
        target=self.move(key,len(self.items()))
        item=self.item()
        if target is not None:
            self.sel=target
        elif item is None:
            if key in ("?","n","a","x","e") or key in ENTER:
                self.message=("no decision selected",False)
        elif key in ENTER:
            a=item[1]
            def done(result,error):
                self.working=""
                if error:
                    self.message=(str(error) or type(error).__name__,True)
                else:
                    self.show_text(f"decision-{a.id}",lambda:result)
            self.work(lambda:decision_detail(a),done,"reading…")
        elif key in ("?","n"):   # n: the Meta Prompter's old key, an alias of ? for one release
            self.ask(item[1])
        elif key=="e":
            a=item[1]
            if a.kind!="draft" or a.state!="proposed":
                self.message=(f"e edits a draft that waits on you; #{a.id} is a {a.state} {a.kind}",False)
                return
            def loaded(result,error):
                self.working=""
                if error:
                    self.message=(str(error) or type(error).__name__,True)
                else:
                    self.edit_draft(result)
            self.work(lambda:lucy_drafts.load(a.payload.get("draft")),loaded,"reading the draft…")
        elif key in ("a","x"):
            self.decide(item[1],key)

    def decide(self,a,key):
        """a / x: after a ⚠ confirmation that repeats the exact action (id, kind, title, risk, args-hash tag), through
        actions.decide at the control door. A closed, stale or expired row is refused here with why."""
        verb,word=("approve","Approve") if key=="a" else ("reject","Reject")
        stale=((self.data or {}).get("stale") or {}).get(a.id)
        if a.state not in (("proposed",) if key=="a" else ("proposed","approved")):
            self.message=(f"#{a.id} is {a.state}: nothing to {verb}",False)
        elif key=="a" and stale:
            self.message=(f"⊘ stale: {stale}",True)
        elif key=="a" and time.time()>a.expires:
            self.message=(f"#{a.id} expired: it can't be approved",True)
        else:
            title=" ".join(str(a.title).split())
            title=title if len(title)<=60 else title[:59]+"…"
            self.confirm=(f"⚠ {word} #{a.id} {icon_set().get(a.kind,'?')} {a.kind}: {title} ({a.risk}, h:{a.args_hash[:8]})?  Y yes · any other key cancels",
                          lambda:self.work(lambda:_decide(a.id,verb),self._finished(),"approving…" if key=="a" else "rejecting…"))

    def show_text(self,label,text):
        """Enter in Command & Decisions or the AI view: in leaf, view-only; without leaf, $EDITOR on a read-only copy."""
        if self.leaf:
            self.leaf_view(label,text)
            return
        def run():
            path=view_copy_path(label)
            try:
                lucy_config.write_private(path,text())
                os.chmod(path,0o400)
                self.editor(path)
            except (OSError,ValueError) as exc:
                self.message=(f"editor failed: {exc}",True)
            finally:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
        self.external=run

    def edit_draft(self,draft):
        """e on a draft: its proposed text in leaf; each save is re-validated into the same draft (lucy_drafts.revise)."""
        path=lucy_config.data_dir()/"drafts"/"edit"/f"{draft.id}.md"
        def done():
            self.need=True
        if self.leaf:
            def job(screen):
                try:
                    self._leaf(screen,path,lambda:lucy_drafts.load(draft.id).text,lambda t:lucy_drafts.revise(draft.id,t))
                finally:
                    done()
            self.leaf_job=job
            return
        def run():
            try:
                start=lucy_drafts.load(draft.id).text
                lucy_config.write_private(path,start)
                self.editor(path)
                text=read_text(path)
            except (OSError,ValueError) as exc:
                self.message=(f"editor failed: {exc}; your copy is kept in {path}",True)
                return
            if text==start:
                path.unlink(missing_ok=True)
                self.message=("no change",False)
                return
            def saved(result,error):
                self.working=""
                done()
                if error:
                    self.message=(f"{error}; your text is kept in {path}",True)
                else:
                    path.unlink(missing_ok=True)
                    self.message=(str(result),False)
            self.work(lambda:lucy_drafts.revise(draft.id,text),saved,"saving…")
        self.external=run

    def ask(self,a):
        """? on a row: bring Lucy into Lucy Control's AI column and type "about decision #<id>: " into her input without
        Enter (ui/column.ask_lucy, after her pane checks), on the pool; the owner finishes the question there."""
        import lucytop.ui.column as lucy_column
        def done(result,error):
            self.working=""
            if error is None:
                self.message=(ASK["typed"],False)
            elif isinstance(error,Waiting):
                self.message=(ASK["waiting"],True)
            elif isinstance(error,NotClaude):
                self.message=(ASK["notclaude"],True)
            elif isinstance(error,MaybeTyped):
                self.message=(ASK["maybe"],True)
            elif isinstance(error,LookupError):
                self.message=(ASK["open"],True)
            else:
                self.message=(lucy_plain.say(error,"control"),True)
        self.work(lambda:lucy_column.ask_lucy(f"about decision #{a.id}: ","control",self.tmux),done,"asking Lucy…")

    def _prompt_done(self,name):
        def done(result,error):
            self.working=""
            self.message=((str(error) or type(error).__name__),True) if error else (str(result),False)
            self.layers.pop(name,None)
        return done

    def _versions(self,result,error):
        if error:
            self.message=(lucy_plain.say(error,"control"),True)
        else:
            self.versions,self.vsel=list(reversed(result)),0

    def on_versions(self,key):
        count=len(self.versions)
        if key in ("\x1b","q","Q","v"):
            self.versions=None
        elif key in UP+DOWN:
            self.vsel=max(0,min(max(0,count-1),self.vsel+(-1 if key in UP else 1)))
        elif key in ENTER and count and self.leaf:
            version=self.versions[self.vsel]
            when=datetime.fromtimestamp(version["created"]).strftime("%m-%d %H:%M:%S")
            text=version["text"] and (fenced("yaml",version["text"]) if lucy_settings.doc_kind(self.name())=="spec" else version["text"])
            self.leaf_view(f"{self.name()}.version",text or f"*{self.name()} was reset to base at {when}.*\n")
        elif key in ("r",*ENTER) and count:
            name,version=self.name(),self.versions[self.vsel]
            self.versions=None
            self.work(lambda:_restore(name,version),self._prompt_done(name))

    # ---- leaf, in this pane's own terminal
    def leaf_view(self,label,text):
        """Enter: text in leaf, view-only; text may be a function, called when the job runs."""
        self.leaf_job=lambda screen:self._leaf(screen,view_copy_path(label),text,None)

    def view_prompt(self,name,mode):
        layers=self.layers.get(name)
        if layers is None:
            self.message=("still loading…",False)
        elif mode in ("yours","diff") and layers["yours"] is None:
            self.message=(f"{name} has no personal override; e writes one",False)
        elif mode=="diff":
            diff=list(difflib.unified_diff(layers["base"].splitlines(),layers["yours"].splitlines(),"base","yours",lineterm=""))
            if not diff:
                self.message=(f"{name}: yours is identical to base",False)
            else:
                self.leaf_view(f"{name}.diff",f"# {name} · base → yours\n\n"+fenced("diff","\n".join(diff)))
        elif lucy_settings.doc_kind(name)=="spec":
            self.leaf_view(f"{name}.{mode}",f"# {name} · {mode}\n\n"+fenced("yaml",layers[mode]))
        else:
            self.leaf_view(f"{name}.{mode}",layers[mode])

    def view_file(self,name):
        self.leaf_view(name.replace("/","_"),lambda:f"# {name}\n\nView only · q returns · e edits\n\n"+fenced("yaml",lucy_settings.file_text(name)))

    def start_edit(self,kind,name):
        """e: edit in leaf in this pane, each save going through lucy_settings. Without leaf, curses is suspended
        and $EDITOR runs."""
        if not self.leaf:
            self.external=(lambda:self.edit_prompt(name)) if kind=="prompt" else (lambda:self.edit_file(name))
            return
        text=(lambda:lucy_settings.file_text(name)) if kind=="file" else (lambda:lucy_settings.doc_layers(name)["effective"])
        self.leaf_job=lambda screen:self._leaf(screen,edit_copy_path(kind,name),text,lambda t:save_text(kind,name,t),(kind,name))

    def _leaf(self,screen,path,text,on_save,edit=None):
        try:
            lucy_config.write_private(path,text() if callable(text) else text)
        except (OSError,ValueError) as exc:
            self.message=(lucy_plain.say(exc,"control"),True)
            return
        try:
            watch=float(lucy_config.get("ui.control.edit_watch"))
        except (KeyError,TypeError,ValueError):
            watch=0.5
        try:
            result=run_leaf(screen,path,editor_name(),on_save,watch,self.mouse)
        finally:
            if edit:
                self.layers.pop(edit[1],None)
                self.need=self.need or edit[0]=="file"
        kept=KEPT in result
        if not kept:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        self.message=(result,kept or result.startswith(("leaf ",VIEW_EDITED)))

    def run_leaf_job(self,screen):
        fn,self.leaf_job=self.leaf_job,None
        if fn:
            fn(screen)
            self.dirty=True

    def edit_prompt(self,name):
        """Runs with curses suspended (user-driven): edit a copy of your prompt in $EDITOR, then save through lucy_settings."""
        layers=self.layers.get(name) or lucy_settings.doc_layers(name)
        start=layers["yours"] if layers["yours"] is not None else layers["base"]
        lucy_config.private_folder(lucy_config.data_dir())
        folder=lucy_config.data_dir()/"edit"
        lucy_config.private_folder(folder)
        fd,path=tempfile.mkstemp(prefix=f"{name}-",suffix=".txt",dir=folder)   # mode 0600
        with os.fdopen(fd,"w",encoding="utf-8") as f:
            f.write(start)
        try:
            self.editor(path)
            with open(path,encoding="utf-8") as f:
                text=f.read()
        except (OSError,ValueError) as exc:   # ValueError covers a bad $EDITOR (shlex) and undecodable text
            self.message=(f"editor failed: {exc}; your copy is kept in {path}",True)
            return
        if text==start:
            os.unlink(path)
            self.message=("no change",False)
            return
        def done(result,error):
            self.working=""
            self.layers.pop(name,None)
            if error:
                self.message=(f"{error}; your text is kept in {path}",True)
            else:
                os.unlink(path)
                self.message=(f"saved your {name}"+(" prompt" if lucy_settings.doc_kind(name)=="prompt" else ""),False)
        self.work(lambda:lucy_settings.set_doc(name,text) or "saved",done,"saving…")

    def edit_file(self,name):
        """Fallback without leaf, curses suspended: edit the effective YAML in $EDITOR, then save it on the pool."""
        path=edit_copy_path("file",name)
        try:
            start=lucy_settings.file_text(name)
            lucy_config.write_private(path,start)
            self.editor(path)
            with open(path,encoding="utf-8") as f:
                text=f.read()
        except (OSError,ValueError) as exc:
            self.message=(f"editor failed: {exc}; your copy is kept in {path}",True)
            return
        if text==start:
            os.unlink(path)
            self.message=("no change",False)
            return
        def done(result,error):
            self.working=""
            self.need=True
            if error:
                self.message=(f"{error}; your text is kept in {path}",True)
            else:
                os.unlink(path)
                self.message=(str(result),False)
        self.work(lambda:save_text("file",name,text),done,"saving…")

    def run_external(self):
        fn,self.external=self.external,None
        if fn:
            fn()
            self.dirty=True

    def mouse(self,key):
        _,button,x,y=key
        if self.confirm or self.mode:
            return False
        if self.kind=="meta":
            count=len(self.items())
            if button in (64,65) and count:
                self.sel=max(0,min(count-1,self.sel+(3 if button==65 else -3)))
            elif button==0 and 0<=y-self.top<len(self.rowmap) and self.rowmap[y-self.top] is not None:
                self.sel=self.rowmap[y-self.top]
            else:
                return False
            return True
        count=(len(self.files()) if self.fileview else len(self.rows_now())) if self.kind=="settings" else len(self.names) if self.kind=="prompts" else 0
        if button in (64,65) and self.kind=="prompts" and self.versions is None and y>=self.top+len(self.names):
            self.scroll=max(0,self.scroll+(3 if button==65 else -3))
        elif button in (64,65) and count:
            self.sel=max(0,min(count-1,self.sel+(3 if button==65 else -3)))
        elif button==0 and count and self.top<=y<self.top+self.rows:
            self.sel=max(0,min(count-1,self.offset+y-self.top)) if self.kind=="settings" else min(count-1,y-self.top)
        else:
            return False
        return True

    # ---- rendering
    def render(self,height,width):
        """[(text, style)] for the screen: title, body, message line, input/confirm/hint line."""
        out=[(lucy_layout.fit("Lucy Control · "+TITLES[self.kind]+(" · AI" if self.aiview else " · Models·GPU" if self.modelsview else "")+(f"   {self.working}" if self.working else ""),width),"head")]
        shown,style="",None
        if self.mode=="edit" and self.err:
            shown,style=self.err,"bad"
        elif self.message[0]:
            shown,style=self.message[0],"bad" if self.message[1] else "good"
        notes=[(line,style) for line in lucy_layout.wrap(shown,width,True)[:4]] if shown else []
        entry=(self.rows_now() or [None])[min(self.sel,max(0,len(self.rows_now())-1))] if self.kind=="settings" and not self.fileview else None
        if not notes:
            note=entry["desc"] if entry and entry["editable"] else leaf_hint(editor_name()) if self.leaf and self.kind!="services" else ""
            notes=[(lucy_layout.fit(note,width),"dim")]
        room=max(1,height-2-len(notes))
        self.top=1
        body=getattr(self,"body_"+self.kind)(room,width)
        out.extend(body[:room])
        out.extend([("","norm")]*(room-len(body)))
        out.extend(notes)
        if self.confirm:
            last=(self.confirm[0],"bad")
        elif self.mode=="edit":
            last=(f"{self.target['path']} ▸ {self.buf}▏  Enter save · Esc cancel","norm")
        elif self.mode=="filter":
            last=(f"/ {self.buf}▏  Enter keep · Esc clear","norm")
        else:
            hint="files" if self.fileview else "versions" if self.versions is not None else "ai" if self.aiview else "models" if self.modelsview else self.kind
            last=((HINTS if self.leaf else {**HINTS,**NO_LEAF})[hint]+(f"   filter: {self.filter}" if self.filter and not self.fileview else ""),"dim")
        out.append((lucy_layout.fit(last[0],width),last[1]))
        return out[:height]

    def window(self,lines,selected,room):
        self.rows=room
        if selected<self.offset:
            self.offset=selected
        elif selected>=self.offset+room:
            self.offset=selected-room+1
        return [(line,"select" if self.offset+i==selected else "norm") for i,line in enumerate(lines[self.offset:self.offset+room])]

    def body_settings(self,room,width):
        if not self.entries and "load" in self.pending:
            return [("loading…","dim")]
        if self.fileview:
            yours={}
            for e in self.entries:
                yours[e["file"]]=yours.get(e["file"],0)+(e["yours"] is not None)
            lines=[lucy_layout.fit(("▶ " if i==self.sel else "  ")+f"{name}"+(f"  ✎ {yours[name]} yours" if yours.get(name) else ""),width)
                   for i,name in enumerate(self.files())]
            self.top=2
            return [("Config files: e edits the effective YAML; saves become your overrides","dim")]+self.window(lines,self.sel,room-1)
        return self.window(settings_lines(self.entries,width,self.filter,self.sel),self.sel,room)

    def body_services(self,room,width):
        if self.snap is None:
            return [("loading…","dim")]
        if self.aiview or self.modelsview:
            rows=ai_lines(self.extra.get("ai"),width,self.sel) if self.aiview else models_lines(self.extra.get("models"),width,self.sel)
            at=next((r for r,line in enumerate(rows) if line[2]==self.sel),0)
            start=max(0,min(at-1,len(rows)-room)) if at>=room-1 else 0
            return [(text,style) for text,style,_ in rows[start:start+room]]
        s=self.snap
        lines=services_lines(s["status"],s["readings"],s["watched"],width,s["jobs"],s["metric"],s["floor"])
        m=manage_lines(self.extra,width-2)   # Summary, Store (it may take several lines; ▶ marks its first), Claude Code access
        blocks=[("collector",lines[:1]),(None,lines[1:2]),("summary",m[:1]),("store",m[1:-1]),("access",m[-1:]),
                ("journal",[journal_line(self.extra,width-2)]),("bus",[bus_line(self.extra,width-2)]),("install",[install_line(self.extra,width-2)])]
        blocks+=[(key,[line]) for key,line in running_lines(self.extra,width-2)]+[("ai",[ai_line(self.extra,width-2)]),("models",[models_line(self.extra,width-2)])]
        blocks+=knowledge_lines(self.extra,width-2)
        rows=self.managed()
        here=self.here()
        head,at=[],0
        for key,group in blocks:
            for k,line in enumerate(group):
                if key==here and k==0:
                    at=len(head)
                head.append(line)
        head=[lucy_layout.fit(("▶ " if i==at else "  ")+line,width) for i,line in enumerate(head)]+lines[2:3]
        jobs=lines[3:]
        self.rows=room
        self.scroll=max(0,min(self.scroll,max(0,len(jobs)-max(1,room-len(head)))))
        out=[(line,"select" if i==at else "norm") for i,line in enumerate(head)]+[(line,"norm") for line in jobs[self.scroll:]]
        return out[at-room+2:] if at>=room-1 else out   # a selected row below the pane's height stays in view

    def body_prompts(self,room,width):
        if self.versions is not None:
            return [(line,"select" if i==self.vsel else "norm") for i,line in enumerate(version_lines(self.versions,width,self.vsel))]
        names=[("▶ " if i==self.sel else "  ")+n+("  ✎ yours" if (self.layers.get(n) or {}).get("yours") is not None else "")
               for i,n in enumerate(self.names)]
        head=[(lucy_layout.fit(line,width),"select" if i==self.sel else "norm") for i,line in enumerate(names)]
        self.top,self.rows=1,room
        layers=self.layers.get(self.name() or "")
        if self.leaf:
            return head   # items open in leaf; no curses text view
        if layers is None:
            return head+[("loading…","dim")]
        text=prompt_lines(self.name(),layers,self.pmode,width)
        left=max(1,room-len(head)-1)
        self.scroll=max(0,min(self.scroll,max(0,len(text)-left)))
        body=[(line,"add" if self.pmode=="diff" and line.startswith("+") else "del" if self.pmode=="diff" and line.startswith("-") else "norm")
              for line in text[self.scroll:self.scroll+left]]
        return head+[("─"*width,"dim")]+body

    def body_meta(self,room,width):
        if self.data is None:
            return [("loading…","dim")]
        item=self.item()
        if item is not None:
            self.looked.add(item[1].id)
        rows=meta_lines(self.data,width,self.sel,looked=self.looked-{item_key(item)})
        at=next((r for r,line in enumerate(rows) if line[2]==self.sel),0)
        if at<self.offset:
            self.offset=max(0,at-1)   # keep a group heading in view where it fits
        elif at>=self.offset+room:
            self.offset=at-room+1
        self.offset=max(0,min(self.offset,max(0,len(rows)-room)))
        self.top,self.rows=1,room
        shown=rows[self.offset:self.offset+room]
        self.rowmap=[line[2] for line in shown]
        return [(text,style) for text,style,_ in shown]


# ---- background job bodies (run on the pool, never on the curses thread)
def prompt_names():
    return sorted(p.stem for p in (lucy_config.ROOT/"config"/"prompts").glob("*.md"))


def doc_names():
    """What Context & Prompts lists: the prompts, then the summary spec."""
    return prompt_names()+[lucy_settings.SPEC_DOC]


CHANGE_EVENTS="SELECT max(id) FROM events WHERE topic LIKE 'draft.%' OR topic IN ('settings.changed','summary.spec')"
DECISION_EVENTS="SELECT max(id) FROM events WHERE topic LIKE 'draft.%' OR topic LIKE 'action.%' OR topic IN ('settings.changed','summary.spec')"


CHANGE_TOPICS=("draft.*","settings.changed","summary.spec")
DECISION_TOPICS=CHANGE_TOPICS+("action.*",)   # Command & Decisions: also every action transition


def change_mark(sql=CHANGE_EVENTS):
    """(newest change event, newest event id): where a pane's Follower starts."""
    with lucy_store.connect() as db:
        return db.execute(sql).fetchone()[0],db.execute("SELECT max(id) FROM events").fetchone()[0] or 0


def change_event(sql=CHANGE_EVENTS):
    """The newest event that can change what Command & Decisions or Context & Prompts shows: a draft made, revised,
    applied or rejected, an action's transition, or a settings/prompt change (which can make a draft stale)."""
    with lucy_store.connect() as db:
        return db.execute(sql).fetchone()[0]


def load_meta():
    """Command & Decisions: the open actions (newest first), the last RECENT closed ones, and why an open draft can't be
    approved (its target changed since: stale)."""
    event=change_event(DECISION_EVENTS)   # read first: an event after this one triggers another load
    with lucy_store.connect() as db:
        opened=lucy_actions.listing(db,lucy_actions.OPEN)
        recent=lucy_actions.listing(db,CLOSED,limit=RECENT)
    stale,facts={},{}
    for a in opened:
        if a.kind=="draft" and a.state=="proposed":
            try:
                draft=lucy_drafts.load(a.payload.get("draft"))
                if lucy_drafts.changed(draft):
                    stale[a.id]=lucy_drafts.CHANGED
                if draft.kind=="stack":   # what approving records as the owner's: said in the ⚠
                    facts[a.id]=lucy_drafts.stack_facts(draft)
            except (OSError,ValueError) as exc:
                stale[a.id]=str(exc)
    return {"open":opened,"recent":sorted(recent,key=lambda a:-(a.decided_at or a.created)),"stale":stale,"facts":facts,"event":event}


def decision_detail(a):
    """The leaf text for Enter on a decision: what it is, then a draft's diff, or the payload (masked) and, for a task's
    request, its run's state and last output."""
    when=datetime.fromtimestamp(a.created).strftime("%Y-%m-%d %H:%M:%S")
    out=[f"# #{a.id} {a.kind} · {a.state} · {a.risk}","",a.title,"",f"source {a.source} · created {when} · h:{a.args_hash[:8]}"
         +(f" · decided by {a.decided_by}" if a.decided_by else "")]
    if a.note:
        out+=["",f"note: {a.note}"]
    draft=None
    if a.kind=="draft":
        try:
            draft=lucy_drafts.load(a.payload.get("draft"))
        except (OSError,ValueError):
            pass
    if draft is not None:
        out+=["",draft.why,"",fenced("diff",lucy_drafts.diff(draft) or "(no difference from the current text)")]
    else:
        out+=["","## Payload","",fenced("json",json.dumps(a.payload,indent=1,sort_keys=True,default=str))]
        run=a.payload.get("run")
        if isinstance(run,str):
            with lucy_store.connect() as db:
                r=db.execute("SELECT state,output,error FROM tasks WHERE id=?",(run,)).fetchone()
            out+=["",f"## Run {run} · "+(r["state"] if r else "gone"),""]
            if r:
                out.append(fenced("json",r["output"] or "(no output yet)")+(f"\nerror: {r['error']}\n" if r["error"] else ""))
    return lucy_store.mask_text("\n".join(out))[0]


def _decide(id,verb):
    """a / x in Command & Decisions: the control door of actions.decide."""
    with lucy_store.connect() as db:
        return lucy_actions.decide(db,id,verb,"control")


class Waiting(Exception):
    """Lucy Claude · Control shows a question; nothing was typed."""


class NotClaude(Exception):
    """Lucy Claude · Control is open and alive but runs something else (the no-Claude zsh); nothing was typed, and a
    heal would not change it."""


class MaybeTyped(Exception):
    """Typing the request timed out: some or all of it may be in Lucy Claude · Control; it must not be typed again."""


def runs_claude(command):
    """pane_current_command of a live Lucy Claude · Control: Claude Code, or its launcher (lucy/panes.py --launch CC, or
    the old root lucy_panes.py path, runs claude as a child in the launcher's own process group, so tmux names the launcher's
    interpreter: "Python" on macOS)."""
    return command in ("claude","node") or command.lower().startswith("python")


def send_request(tmux,text):
    """Type text into Lucy Claude · Control's input, without Enter, and only there; then focus that pane so the owner
    finishes the question. The pane id comes from @lucy_ctl_claude; right before typing, one display-message reads its
    title, whether it is dead, its current command and how it was started, and nothing is typed unless it is the titled,
    live Claude Code pane started by `--launch CC` (lucy/panes.py, or the old root lucy_panes.py path): LookupError when it
    is missing, retitled or dead (remain-on-exit; a heal reopens it), NotClaude when it is open and alive but runs
    something else (the no-Claude zsh fallback; a heal would not change it). Waiting is raised when its last lines show
    a question. send-keys -l types the text literally (never as key names). Each call is bounded by
    collector.call_timeout; when the typing itself times out, MaybeTyped (part of it may be there: never retyped).
    Returns "typed"."""
    wait=float(lucy_config.get("collector.call_timeout"))
    pane=tmux("show-options","-qv","-t","main","@lucy_ctl_claude",timeout=wait).strip()
    if not pane.startswith("%"):
        raise LookupError(NOT_OPEN)
    try:
        info=tmux("display-message","-p","-t",pane,"#{pane_dead}\t#{pane_current_command}\t#{pane_start_command}\t#{@lucy_title}",
                  timeout=wait).split("\t",3)
    except RuntimeError:
        raise LookupError(NOT_OPEN) from None
    if len(info)!=4:
        raise LookupError(NOT_OPEN)
    dead,command,start,title=(field.strip() for field in info)
    if title!=lucy_panes.CONTROL_NAME or dead!="0":
        raise LookupError(NOT_OPEN)
    if not runs_claude(command) or f"--launch {lucy_panes.CONTROL}" not in start:
        raise NotClaude(NO_CLAUDE)
    screen=[line for line in tmux("capture-pane","-p","-J","-t",pane,timeout=wait).splitlines() if line.strip()]
    if any(QUESTION.search(line) for line in screen[-QUESTION_LINES:]):
        raise Waiting(WAITING)
    try:
        tmux("send-keys","-t",pane,"-l","".join(ch if ch.isprintable() else " " for ch in str(text)),timeout=wait)
    except subprocess.TimeoutExpired:
        raise MaybeTyped(MAYBE_TYPED) from None
    try:
        tmux("select-pane","-t",pane,timeout=wait)
    except (RuntimeError,OSError,subprocess.SubprocessError):
        pass
    return "typed"


def request_heal():
    """Ask lucytop.py to heal main:Control (the path F8 and start_control use): a detached child, waited for on the
    pool only, at most ui.control.lock_wait plus a margin."""
    child=subprocess.Popen([sys.executable,str(lucy_config.ROOT/"lucytop.py"),"--control"],start_new_session=True,
                           stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        child.wait(timeout=float(lucy_config.get("ui.control.lock_wait"))+15)
    except subprocess.TimeoutExpired:
        pass


def load_services(loaded=None):
    """loaded: the last launchctl answer, reused between checks (ui.control.service_seconds); every call is bounded."""
    import lucytop.plane.collector as lucy_collector
    status=lucy_service.status(loaded=loaded)
    jobs={name:period for name,(fn,period) in lucy_collector.default_jobs("all").items()}
    readings,watched=[{},set()]
    try:
        with lucy_store.connect() as db:
            host=lucy_store.local_host()
            readings=lucy_store.read(db,host,list(jobs))
            watched=lucy_store.wanted(db,host,time.time())
    except Exception:
        pass
    return {"status":status,"readings":readings,"watched":watched,"jobs":jobs,
            "metric":set(lucy_config.get("collector.metric") or []),"floor":float(lucy_config.get("collector.floor_seconds"))}


def summary_row():
    """The Summary row: when the core was built, its size and the budget; built None when there is none (or no store)."""
    budget=int(lucy_config.get("summary.core_tokens"))
    if not lucy_store.path().exists():   # never create the store just to show it
        return {"built":None,"chars":0,"budget":budget}
    with lucy_store.connect() as db:
        core=db.execute("SELECT at, text FROM documents WHERE id=?",(f"summary:{lucy_store.local_host()}:core",)).fetchone()
    return {"built":core["at"] if core else None,"chars":len(core["text"]) if core else 0,"budget":budget}


def store_size():
    """The store's bytes on disk (file and WAL), or None when there is no store yet. A stat, no query."""
    path=lucy_store.path()
    if not path.exists():
        return None
    return sum(os.path.getsize(f) for f in (path,Path(f"{path}-wal")) if os.path.exists(f))


def store_budget():
    """The store budget (lucy_store.budget: used/max, full, last pass and eviction) and its biggest tables: the top 3 by
    size from the last retention pass (dbstat), else row counts of history, changes and metrics (full scans). Only on
    the service_seconds cadence and after an action."""
    if not lucy_store.path().exists():
        return None
    with lucy_store.connect() as db:
        out=lucy_store.budget(db)
        tables=(out["last"] or {}).get("tables")
        if tables:
            out["top"]=sorted(tables.items(),key=lambda kv:-kv[1])[:3]
        else:
            out["counts"]={t:db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("history","changes","metrics")}
    out["data"]=data_total()
    return out


def data_total():
    """The data folder's bytes on disk (state, Lazy's baseline and catalog databases with their WAL, logs, conversations,
    every other file; links not followed) against store.data_max_mb, a display ceiling only: nothing is deleted for it."""
    folder=lucy_config.data_dir()
    total,lazy=0,{}
    for root,dirs,files in os.walk(folder):
        for name in files:
            try:
                size=os.lstat(os.path.join(root,name)).st_size
            except OSError:
                continue
            total+=size
            if root==str(folder):
                for db in ("baseline","catalog"):
                    if name.startswith(f"{db}.sqlite3"):
                        lazy[db]=lazy.get(db,0)+size
    return {"total":total,"max":int(float(lucy_config.get("store.data_max_mb"))*1048576),**lazy}


def journal_row():
    """{"enabled", "counts": {source: n} for the last 24 h, "open": open episodes, "last": newest entry's time | None}."""
    since=time.time()-86400
    with lucy_store.connect() as db:
        counts={r[0]:r[1] for r in db.execute("SELECT source,COUNT(*) FROM journal WHERE at>=? GROUP BY source",(since,))}
        opened=db.execute("SELECT COUNT(*) FROM episodes WHERE ended IS NULL").fetchone()[0]
        last=db.execute("SELECT MAX(at) FROM journal").fetchone()[0]
    return {"enabled":bool(lucy_config.get("journal.enabled")),"counts":counts,"open":opened,"last":last,"dropped":lucy_journal.last_error}


def bus_row():
    """lucy_bus.status() (bounded by bus.hello_seconds), plus the time of the newest event when the store can say."""
    got=lucy_bus.status()
    if got.get("up") and got.get("last_id"):
        try:
            with lucy_store.connect() as db:
                row=db.execute("SELECT at FROM events WHERE id=?",(got["last_id"],)).fetchone()
            got=dict(got,last_at=row[0] if row else None)
        except Exception:
            pass
    return got


def journal_view():
    """The journal timeline (the newest journal.view_rows entries, an episode per block) as text for leaf."""
    now=time.time()
    lines=lucy_journal.format_timeline(lucy_journal.timeline(0),now)
    return "# Journal · view only · q returns\n\n"+(fenced("",lucy_store.mask_text(chr(10).join(lines))[0]) if lines else "No entries.\n")


def bus_view():
    """The last BUS_VIEW events (#id time topic source payload) as text for leaf."""
    with lucy_store.connect() as db:
        found=db.execute("SELECT id,at,topic,source,payload FROM events ORDER BY id DESC LIMIT ?",(BUS_VIEW,)).fetchall()
    lines=[]
    for r in reversed(found):
        try:
            payload=json.loads(r["payload"])
        except (TypeError,ValueError):
            payload=r["payload"]
        lines.append(lucy_bus.format_event({"id":r["id"],"at":r["at"],"topic":r["topic"],"source":r["source"],"payload":payload}))
    return f"# Event bus · last {len(lines)} events · view only · q returns\n\n"+(fenced("",lucy_store.mask_text(chr(10).join(lines))[0]) if lines else "No events.\n")


def running_row():
    """The Running rows' data: the task runner's heartbeat (scope tasks), tasks.enabled, the pause flag, and per task in
    config/data/tasks.yaml (with your overrides; disabled ones too) its trigger, last run, model calls today and budget."""
    import lucytop.plane.tasks as lucy_tasks
    now=time.time()
    raw=lucy_config.load(lucy_tasks.FILE) or {}
    bad=lucy_tasks.problems()
    t=time.localtime(now)
    day=time.mktime((t.tm_year,t.tm_mon,t.tm_mday,0,0,0,0,0,-1))
    tasks=[]
    with lucy_store.connect() as db:
        beat=db.execute("SELECT MAX(at) FROM heartbeat WHERE host=? AND scope='tasks'",(lucy_store.local_host(),)).fetchone()[0]
        paused=lucy_pause.state(db)
        for name,d in raw.items():
            if not isinstance(d,dict):
                continue
            last=db.execute("SELECT state,created,ended FROM tasks WHERE name=? ORDER BY created DESC, rowid DESC LIMIT 1",(name,)).fetchone()
            calls=db.execute("SELECT COUNT(*) FROM llm_calls WHERE at>=? AND COALESCE(outcome,'')<>? AND task IN (SELECT id FROM tasks WHERE name=?)",
                           (day,lucy_tasks.GATE_OUTCOME,name)).fetchone()[0]
            trigger=d.get("trigger") if isinstance(d.get("trigger"),dict) else {}
            kind,value=next(iter(trigger.items()),("?",""))
            tasks.append({"name":name,"trigger":f"every {value}s" if kind=="every" else f"{kind} {value}","enabled":d.get("enabled") is not False,
                          "last":dict(last) if last else None,"calls":calls,"cap":(d.get("budget") or {}).get("calls_per_day","?"),
                          "problem":"; ".join(bad.get(name) or [])})
    return {"enabled":bool(lucy_config.get("tasks.enabled")),"beat":beat,"alive":float(lucy_config.get("collector.alive_age")),
            "paused":paused,"tasks":tasks}


def models_row():
    """The Models·GPU row's data: models/jobs.py state() from the stored readings (never a probe)."""
    with lucy_store.connect() as db:
        return lucy_model_jobs.state(db)


def _model_light(verb,server,model):
    import lucytop.models.actions as lucy_model_actions
    out=lucy_model_actions.light(verb,server,model,None,"control")
    if out.startswith("Error: "):
        raise ValueError(out.removeprefix("Error: "))
    return out.removeprefix("OK: ")


def _model_heavy(verb,server):
    import lucytop.models.actions as lucy_model_actions
    i=lucy_model_actions.heavy(verb,server,None,"control")
    return f"Filed #{i} ({verb} {server}) in Decisions (F8 0): approve it there"


def knowledge_row():
    """The Librarian and indexer rows' data: its heartbeat (scope librarian), knowledge.enabled, its socket status
    (bounded by knowledge.recall_wait), what it last said on the bus (dream state, indexing progress), and from
    knowledge.sqlite3 (read-only, never created) each indexer's docs and last pass and the folders macOS refused."""
    import lucytop.knowledge.librarian as lucy_librarian
    import lucytop.knowledge.library as lucy_library
    import lucytop.knowledge.recall as lucy_recall
    with lucy_store.connect() as db:
        beat=db.execute("SELECT MAX(at) FROM heartbeat WHERE host=? AND scope='librarian'",(lucy_store.local_host(),)).fetchone()[0]
        act=lucy_librarian.activity(db)
    docs,passes,access={},{},[]
    try:
        kdb=lucy_recall.open_library(wait=.5)
    except FileNotFoundError:
        kdb=None
    if kdb is not None:
        try:
            docs=dict(kdb.execute("SELECT source, COUNT(*) FROM docs GROUP BY source").fetchall())
            for name in lucy_librarian.ORDER:
                raw=lucy_library.meta(kdb,f"pass.{name}")
                passes[name]=json.loads(raw) if raw else None
            access=sorted(k[len("access."):] for (k,) in kdb.execute("SELECT key FROM meta WHERE key LIKE 'access.%'"))
        finally:
            kdb.close()
    return {"enabled":bool(lucy_config.get("knowledge.enabled")),"beat":beat,"alive":float(lucy_config.get("collector.alive_age")),
            "status":lucy_librarian.status(),"dream":act["dream"],"progress":act["progress"],"access":access,
            "indexers":[{"name":n,"docs":docs.get(n,0),"last":passes.get(n)} for n in lucy_librarian.ORDER]}


def mind_row():
    """The Mind row's data (knowledge/mind.py overview, read-only; None before the mind has started)."""
    import lucytop.knowledge.mind as lucy_mind
    return lucy_mind.overview()


def _cli_text(fn,args):
    import io
    out=io.StringIO()
    fn(args,out)
    return out.getvalue()


def knowledge_view():
    """Enter on the Librarian row: `--knowledge status` as text for leaf."""
    import lucytop.knowledge.librarian as lucy_librarian
    return "# Librarian · view only · q returns\n\n"+fenced("",lucy_store.mask_text(_cli_text(lucy_librarian.run_cli,["status"]))[0])


def mind_view():
    """Enter on the Mind row: `--mind show` (both voices) as text for leaf."""
    import lucytop.knowledge.mind as lucy_mind
    return "# State of mind · view only · q returns\n\n"+fenced("",lucy_store.mask_text(_cli_text(lucy_mind.run_cli,["show"]))[0])


def thoughts_view():
    """Enter on the Thoughts row: `lucytop.py --thoughts --since THOUGHTS_SINCE` (the stream of consciousness, design 32
    §10; it never calls a model) run as a child bounded by THOUGHTS_WAIT, as text for leaf; a failed run says its last
    error line."""
    argv=[sys.executable,str(lucy_service.REPO/"lucytop.py"),"--thoughts","--since",THOUGHTS_SINCE]
    try:
        got=subprocess.run(argv,capture_output=True,text=True,stdin=subprocess.DEVNULL,timeout=THOUGHTS_WAIT)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"the thoughts stream took over {THOUGHTS_WAIT:.0f}s; try lucytop.py --thoughts") from None
    if got.returncode!=0:
        last=(got.stderr.strip().splitlines() or [f"exit {got.returncode}"])[-1]
        raise RuntimeError("thoughts: "+lucy_store.mask_text(last)[0][:200])
    text=lucy_store.mask_text(got.stdout)[0]
    return f"# Thoughts · last {THOUGHTS_SINCE} · view only · q returns\n\n"+(fenced("",text) if text.strip() else "No thoughts yet.\n")


def _set_knowledge(on):
    lucy_settings.set_value("lucytop.yaml:knowledge.enabled",on)
    return f"Librarian turned {'on' if on else 'off'} · restart the collector to apply"


def _reindex(name):
    """g on the Librarian (every indexer) or an indexer row: knowledge.reindex for the running librarian."""
    import lucytop.knowledge.librarian as lucy_librarian
    with lucy_store.connect() as db:
        lucy_librarian.reindex(db,name)
    return f"Asked the librarian to re-check {name or 'every indexer'}"


# Guarded self-modification (plan 35 T12): the Knowledge section's Self-modification rows. Control is an owner door: it
# passes the literal "control" (selfmod.OWNER_DOORS / UNFREEZE_DOORS), never a value from a model or a voice.
def selfmod_data():
    """knowledge/trial.py status(): enabled, the trial with its numbers, the watch, the last outcome, the self-modified
    names (newest version each) and the newest selfmod.ui_checkpoints checkpoints."""
    import lucytop.knowledge.trial as lucy_trial
    got=lucy_trial.status()
    got["checkpoints"]=got["checkpoints"][:max(0,int(lucy_config.number("selfmod.ui_checkpoints",3)))]
    return got


def selfmod_versions(name=None):
    import lucytop.core.keys as lucy_keys
    import lucytop.knowledge.selfmod as lucy_selfmod
    key=lambda verb:lucy_keys.key_for("control",verb) or "?"
    head=f"# Self-modification versions{' · '+name if name else ''}"
    return f"{head}\n\n```\n{lucy_selfmod.versions_text(name)}\n```\n\n{key('revert')} reverts a name's newest version · {key('restore')} restores a checkpoint · {key('toggle')} freezes or unfreezes (each ⚠)\n"


def selfmod_freeze(on):
    """o on a Self-modification row, after its ⚠: freeze (on) or unfreeze it."""
    import lucytop.knowledge.selfmod as lucy_selfmod
    if on:
        lucy_selfmod.freeze()
        return "Self-modification frozen: nothing is self-applied"
    lucy_selfmod.unfreeze(by="control")
    return "Self-modification enabled"


def selfmod_revert(name,version):
    import lucytop.knowledge.selfmod as lucy_selfmod
    try:
        n=lucy_selfmod.revert(name,int(version),by="control")
    except ValueError as exc:
        return f"⊘ not reverted: {exc}"
    return f"Reverted {name} to before v{version} (v{n})"


def selfmod_restore(label):
    import lucytop.knowledge.selfmod as lucy_selfmod
    try:
        moved=lucy_selfmod.restore(label,by="control")
    except ValueError as exc:
        return f"⊘ not restored: {exc}"
    return f"Restored checkpoint {label}: "+(", ".join(moved) if moved else "nothing differed")


def ai_data():
    """The AI view's data: each LLM profile (provider/model, fallbacks, its check() problems), each registry provider
    (available or why, billing, 24 h usage) and the newest llm_calls. Providers are probed on their own threads (the
    gateway caches each answer for llm.availability_seconds); one not answering within 2 x llm.probe_seconds + 1 s is
    listed as still checking, and a profile routed to it waits for the next read."""
    import lucytop.llm.gateway as lucy_llm
    ids=list(lucy_llm.ADAPTERS)
    box={}
    def probe(pid):
        try:
            box[pid]=lucy_llm.available(pid)
        except Exception as exc:
            box[pid]=(False,lucy_secrets.clean(str(exc) or type(exc).__name__))
    threads=[threading.Thread(target=probe,args=(pid,),daemon=True) for pid in ids]
    for t in threads:
        t.start()
    end=time.monotonic()+2*float(lucy_config.get("llm.probe_seconds"))+1
    for t in threads:
        t.join(max(0.0,end-time.monotonic()))
    answered=dict(box)
    usage={}
    for u in lucy_llm.usage(time.time()-86400):
        got=usage.setdefault(u["provider"],{"calls":0,"ok":0,"failed":0,"total":0.0})
        got["calls"]+=u["calls"]; got["ok"]+=u["ok"]; got["failed"]+=u["failed"]; got["total"]+=u["ms_avg"]*u["calls"]
    providers=[]
    for pid in ids:
        if pid not in answered:
            providers.append({"id":pid,"checking":True})
            continue
        use=usage.get(pid)
        providers.append({"id":pid,"ok":bool(answered[pid][0]),"why":answered[pid][1],"billing":lucy_llm.billing(pid),
                          "usage":use and {**use,"ms":use["total"]/max(1,use["calls"])}})
    profiles=[]
    for name in lucy_config.get("llm.profiles") or {}:
        p=lucy_llm.profile(name)
        known=all(provider in answered or provider not in lucy_llm.ADAPTERS for provider,_ in lucy_llm.route(name))
        profiles.append({"name":name,"role":p["role"],"provider":p["provider"],"model":p["model"],"fallbacks":p["fallbacks"] or [],
                         "problems":lucy_llm.check(name) if known else None})
    import lucytop.plane.tasks as lucy_tasks
    t=time.localtime()
    with lucy_store.connect() as db:
        calls=[dict(r) for r in db.execute("SELECT at,role,provider,model,ms,in_bytes,out_bytes,outcome FROM llm_calls "
                                           "ORDER BY id DESC LIMIT ?",(AI_CALLS,))]
        gate=lucy_tasks.gate_counts(db,time.mktime((t.tm_year,t.tm_mon,t.tm_mday,0,0,0,0,0,-1)))
        try:   # the self-modification paired probes' calls and tokens today against their budget (knowledge/trial.py)
            import lucytop.knowledge.trial as lucy_trial
            probes=lucy_trial.probe_spend(db,time.mktime((t.tm_year,t.tm_mon,t.tm_mday,0,0,0,0,0,-1)))
        except Exception as exc:
            probes={"error":lucy_secrets.clean(str(exc) or type(exc).__name__)}
        import lucytop.llm.offline as lucy_offline   # B48: a provider whose calls answer unavailable is not "ready"
        import lucytop.plane.pause as lucy_pause
        offline={pid:lucy_offline.state(db,pid) for pid in ids}
        paused=bool(lucy_pause.blocks(db,"task"))
    for v in providers:
        off=offline.get(v["id"])
        if off and v.get("ok"):
            v["ok"],v["why"]=False,off["reason"]
    for p in profiles:
        off=offline.get(p["provider"])   # only background (task) roles are held; Lazy's calls still try
        p["offline"],p["paused"]=(off if p["role"]=="task" or not off else dict(off,until=None)),paused and p["role"]=="task"
    return {"profiles":profiles,"providers":providers,"calls":calls,"gate":gate,"probes":probes,
            "offline":offline.get(str(lucy_config.get("llm.offline.provider")))}


def role_state(problems,offline=None,paused=False,now=None):
    """B48: a role's true state: unavailable with the reason (a route problem, or its provider answering unavailable,
    with "paused until HH:MM" while its background runs wait), paused (F12, background roles), else available."""
    if offline:   # first: a fallback's own problem (ollama not running) must not hide the primary's outage
        held=offline.get("until") and offline["until"]>(time.time() if now is None else now)
        return f"unavailable — {offline['reason']}"+(f" · paused until {datetime.fromtimestamp(offline['until']).strftime('%H:%M')}" if held else "")
    if problems:
        import lucytop.models.jobs as lucy_model_jobs
        plain=lucy_model_jobs.not_running(problems[0])   # B66: "ollama not running (optional) · …"
        return f"unavailable — {problems[0].partition(':')[0]} {plain}" if plain else f"unavailable — {problems[0]}"
    return "paused (F12)" if paused else "available"


def _preview(name):
    import lucytop.llm.recipes as lucy_recipes
    return lucy_recipes.preview(name)


def _set_runner(on):
    lucy_settings.set_value("lucytop.yaml:tasks.enabled",on)
    return f"Task runner turned {'on' if on else 'off'} · restart the collector to apply"


def _set_task(name,on):
    lucy_settings.set_value(f"data/tasks.yaml:{name}.enabled",on)
    return f"Task {name} turned {'on' if on else 'off'}"


def _run_task(name):
    """g on a task row: one run now (trigger demand, within its daily budget; while F12 pauses it waits; an event task
    is refused)."""
    import lucytop.plane.tasks as lucy_tasks
    with lucy_store.connect() as db:
        got=lucy_tasks.queue_demand(db,name)
    return f"Queued {name} ({got})" if got else f"{name} already has a queued run"


def _toggle_pause():
    with lucy_store.connect() as db:
        on=lucy_pause.toggle(db,"control")
    return "Paused: tasks, handoffs and approved actions wait (o or F12 resumes)" if on else "Resumed background work"


def _set_journal(on):
    lucy_settings.set_value("lucytop.yaml:journal.enabled",on)
    return "Journal recording is on" if on else "Journal recording is off"


def load_rows(check=True):
    """The Summary, Store, Claude Code access, Install, Running and knowledge (Librarian, indexers, Mind) rows of Services & Tasks, on the pool. Each read fails alone (its row
    shows "unavailable: …"). With check (the service_seconds cadence, or right after an action) the store budget
    and ~/.claude.json (lucy_access.status, possibly several MB) are read too; otherwise the last ones stay."""
    reads=[("summary",summary_row),("size",store_size),("running",running_row),("knowledge",knowledge_row),("mind",mind_row),("models",models_row)]+([("budget",store_budget),("access",lucy_access.status),("journal",journal_row),("bus",bus_row),("install",lucy_install.status)] if check else [])
    out={}
    for key,fn in reads:
        try:
            out[key]=fn()
        except Exception as exc:
            out[key]={"error":lucy_secrets.clean(str(exc) or type(exc).__name__)}
    return out


def _rebuild():
    secs=lucy_summary.build()
    core=lucy_summary.core()
    return f"Summary rebuilt: {len(secs)} sections, core {core.chars if core else 0} chars"


def _prune():
    """The collector's retention + budget pass, run now on the pool."""
    import lucytop.lazy.baseline as lazy_baseline
    now=time.time()
    with lucy_store.connect() as db:
        gone=lucy_store.prune(db,now,source="control")
    lazy=lazy_baseline.prune(now)   # Lazy's baseline and catalog databases, as the collector's pass does
    text="Pruned "+" · ".join(f"{t} {n}" for t,n in gone.items() if isinstance(n,int) and not isinstance(n,bool) and t!="used")
    if gone.get("evicted"):
        text+=" · evicted "+" · ".join(f"{t} {n}" for t,n in gone["evicted"].items())
    for name,got in lazy.items():
        text+=f" · lazy {name} {got['deleted']+got['evicted']}"
    return text+(" · store full: history and rollups stopped" if gone.get("full") else "")


def _compact():
    """VACUUM, owner action only (Store v, after a ⚠ confirmation); never automatic."""
    with lucy_store.connect() as db:
        before,after=lucy_store.compact(db)
    return f"Compacted the store: {size_text(before)} → {size_text(after)}"


def _reset(entry):
    lucy_settings.reset(entry["key"])
    return f"{entry['path']} reset to default"+(f" · {run_key()} restarts {restart_target(entry)} to apply it" if entry.get("apply")=="restart" else "")


def _turn_off():
    """Remove the service, then set collector.off; a refused remove (lucy_service.refusal) changes nothing and says why."""
    message=lucy_service.remove()
    if not message.startswith("Failed"):
        lucy_service.set_disabled(True)
    return message


def _turn_on():
    """Clear the collector.off marker, then install; if install fails, the marker is put back (off stays off)."""
    was_off=lucy_service.disabled()
    lucy_service.set_disabled(False)
    try:
        result=lucy_service.install()
    except Exception as exc:
        result="Failed: "+lucy_secrets.clean(str(exc) or type(exc).__name__)
    if result.startswith("Failed") and was_off:
        lucy_service.set_disabled(True)
    return result


def _refresh_now():
    with lucy_store.connect() as db:
        lucy_store.want_now(db,lucy_store.local_host())
    return "Refresh requested"


def _reset_prompt(name):
    lucy_settings.reset_doc(name)
    return f"{name} reset to base"


def _restore(name,version):
    text=version["text"]
    if version.get("redacted"):
        raise ValueError("this version had secrets redacted when it was saved; restoring would write [redacted] into the prompt")
    if text:
        lucy_settings.set_doc(name,text)   # the summary spec is validated again by save_spec
        return f"{name} restored"
    lucy_settings.reset_doc(name)
    return f"{name} reset to base"


# ---- curses
def palette():
    styles={"norm":0,"head":curses.A_BOLD,"dim":curses.A_DIM,"select":curses.A_BOLD|curses.A_UNDERLINE,
            "bad":curses.A_BOLD,"good":curses.A_BOLD,"add":curses.A_BOLD,"del":curses.A_BOLD,
            "new":curses.A_BOLD,"green":curses.A_BOLD,"yellow":curses.A_BOLD,"red":curses.A_BOLD,"grey":curses.A_DIM,
            "bold":curses.A_BOLD,"uline":curses.A_UNDERLINE,"button":curses.A_REVERSE,"title":curses.A_BOLD|curses.A_UNDERLINE,   # title: clickable
            "title_on":curses.A_BOLD|curses.A_UNDERLINE|curses.A_REVERSE,"front":curses.A_BOLD|curses.A_REVERSE,
            "warn":curses.A_BOLD|curses.A_REVERSE,"warn_text":curses.A_BOLD,
            **{f"p_{c}{x}":curses.A_BOLD*bool(x) | curses.A_UNDERLINE*(x=="_bu")
               for c in ("green","cyan","yellow","magenta","white") for x in ("","_b","_bu")}}
    try:
        if curses.has_colors() and "NO_COLOR" not in os.environ:
            try:
                curses.use_default_colors()
                background=-1
            except curses.error:
                background=curses.COLOR_BLACK
            for pair,(style,color) in enumerate((("bad",curses.COLOR_RED),("good",curses.COLOR_GREEN),
                                                 ("add",curses.COLOR_GREEN),("del",curses.COLOR_RED)),61):
                curses.init_pair(pair,color,background)
                styles[style]=curses.color_pair(pair)|curses.A_BOLD
            for pair,(name,color) in enumerate((("green",curses.COLOR_GREEN),("cyan",curses.COLOR_CYAN),("yellow",curses.COLOR_YELLOW),
                                                ("magenta",curses.COLOR_MAGENTA),("white",curses.COLOR_WHITE)),69):
                curses.init_pair(pair,color,background)   # the original cards' panel colours (overview.CARD_COLOURS)
                card=curses.color_pair(pair)
                styles.update({"p_"+name:card,"p_"+name+"_b":card|curses.A_BOLD,"p_"+name+"_bu":card|curses.A_BOLD|curses.A_UNDERLINE})
                if name=="green":
                    styles["front"]=card|curses.A_BOLD|curses.A_REVERSE
                if name=="yellow":
                    styles["warn"]=card|curses.A_BOLD|curses.A_REVERSE
                    styles["warn_text"]=card|curses.A_BOLD
            grey=8 if getattr(curses,"COLORS",8)>8 else curses.COLOR_WHITE
            for pair,(style,color) in enumerate((("green",curses.COLOR_GREEN),("yellow",curses.COLOR_YELLOW),
                                                 ("red",curses.COLOR_RED),("grey",grey)),65):
                curses.init_pair(pair,color,background)
                styles[style]=curses.color_pair(pair)|(curses.A_DIM if style=="grey" and grey!=8 else 0)
    except curses.error:
        pass
    return styles


def draw(screen,ctl,styles):
    screen.erase()
    height,width=screen.getmaxyx()
    for row,(text,style) in enumerate(ctl.render(height,width)):
        if row>=height or width<=1:
            continue
        x=0
        for piece,name in style if isinstance(style,list) else [(text,style)]:   # a list: coloured segments in order
            if x>=width-1:
                break
            try:
                screen.addnstr(row,x,piece,width-1-x,styles.get(name,0))
            except curses.error:
                pass
            x+=len(piece)
    screen.refresh()


MOUSE_ON=b"\x1b[?1000h\x1b[?1002h\x1b[?1006h"
MOUSE_OFF=b"\x1b[?1006l\x1b[?1002l\x1b[?1000l"


def mouse_mode(on):
    try:
        os.write(1,MOUSE_ON if on else MOUSE_OFF)
    except OSError:
        pass


def view(screen,kind,read_key,back,ctl=None):
    """q/Esc/F2 call back() and keep running (the pane process never exits). The loop redraws on a key, a resize
    or a finished background job; ctl is injectable for tests."""
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    screen.timeout(100)
    ctl=ctl or Control(kind)
    styles=palette()
    mouse=False
    if sys.stdout.isatty():
        mouse=True
        mouse_mode(True)
    ctl.mouse=mouse
    ctl.tick()
    draw(screen,ctl,styles)
    try:
        while True:
            redraw=ctl.tick()
            if redraw:
                draw(screen,ctl,styles)
            try:
                key=read_key(screen)
            except curses.error:
                continue
            got=ctl.key(key)
            if got=="back" and back:
                try:
                    back()
                except Exception:
                    pass
            if ctl.leaf_job:
                try:
                    ctl.run_leaf_job(screen)
                except Exception as exc:
                    ctl.message=(lucy_plain.say(exc, "control"),True)
            if ctl.external:
                if mouse:
                    mouse_mode(False)
                curses.def_prog_mode()
                curses.endwin()
                try:
                    ctl.run_external()
                except Exception as exc:
                    ctl.message=(lucy_plain.say(exc, "control"),True)
                finally:
                    curses.reset_prog_mode()
                    screen.refresh()
                    if mouse:
                        mouse_mode(True)
            if got or key is not None:
                draw(screen,ctl,styles)
    finally:
        if mouse:
            mouse_mode(False)
        ctl.close()
