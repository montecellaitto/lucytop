"""Lucy Control window panes (F8): Settings, Services & Tasks, Context & Prompts.
Render functions are pure (lines in, lines out). Every store, service, launchctl and settings call runs on a small
pool, one pending job per kind, and its result is swapped in by tick() on the next loop: the curses thread never waits.
Edits write only through lucy_settings (personal overrides in the data folder), never to the repo's config/."""
import curses
import difflib
import fnmatch
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import lucy_config
import lucy_layout
import lucy_secrets
import lucy_service
import lucy_settings
import lucy_store

TITLES={"settings":"Settings     F8","services":"Services & Tasks","prompts":"Context & Prompts"}
HINTS={"settings":"↑↓ move · e edit · r reset · u undo · / filter · Esc clear · F files · q back",
       "files":"↑↓ file · e edit the whole file in leaf · F keys · q back",
       "services":"↑↓ scroll · o collector on/off · f refresh now · q back",
       "prompts":"↑↓ prompt · 1 effective 2 base 3 yours 4 diff · e edit (leaf) · r reset · v versions · q back"}
EDITORS=("nano","vim","code","subl","emacs")   # what leaf --editor accepts
LEAF_KEY="Ctrl-E"                             # leaf's key for "open in the external editor"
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


def settings_lines(entries,width,filter="",selected=0):
    """One row per setting: path  yours→ value / default value  [restart]. A locked row shows 🔒 (and why, when selected)."""
    rows=visible(entries,filter)
    if not rows:
        return [lucy_layout.fit("No settings match"+(f" “{filter}”" if filter else ""),width)]
    out=[]
    for i,e in enumerate(rows):
        mark="▶ " if i==selected else "  "
        tail="  [restart]" if e.get("apply")=="restart" else ""
        if not e["editable"]:
            head=f"{e['path']}  🔒 {show(e['default'])}"+(f"  {lock_reason(e['key'])}" if i==selected else "")
            tail=""
        elif e["yours"] is not None:
            head=f"{e['path']}  yours→ {show(e['yours'])} / default {show(e['default'])}"
        else:
            head=f"{e['path']}  default {show(e['default'])}"
        out.append(lucy_layout.fit(mark+head,width-len(tail))+tail)
    return out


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


def tmux_call(*args):
    """One bounded tmux call on LucyTop's own socket (LUCYTOP_SOCKET for a scratch copy). Runs on the pool only."""
    exe=shutil.which("tmux")
    if not exe:
        raise RuntimeError("tmux not found")
    result=subprocess.run([exe,"-L",lucy_config.tmux_socket(),*args],capture_output=True,text=True,timeout=3)
    if result.returncode:
        raise RuntimeError(f"tmux {args[0]}: {result.stderr.strip() or result.returncode}")
    return result.stdout.strip()


def edit_copy_path(kind,name):
    """The leaf working copy: <data>/prompts/edit/<name>.md for a prompt, <data>/config_edit/<file> for a config file."""
    if kind=="file":
        if name not in lucy_settings.file_names():
            raise ValueError(f"unknown config file: {name}")
        return lucy_config.data_dir()/"config_edit"/name
    return lucy_config.data_dir()/"prompts"/"edit"/f"{name}.md"


def write_copy(path,text):
    """Owner-only working copy (0600 in 0700 folders), replaced atomically."""
    lucy_config.data_dir().mkdir(mode=0o700,parents=True,exist_ok=True)
    for folder in reversed(path.relative_to(lucy_config.data_dir()).parents[:-1]):
        (lucy_config.data_dir()/folder).mkdir(mode=0o700,exist_ok=True)
        os.chmod(lucy_config.data_dir()/folder,0o700)
    tmp=path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd=os.open(tmp,os.O_CREAT|os.O_WRONLY|os.O_TRUNC,0o600)
    with os.fdopen(fd,"w",encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp,path)


def copy_text(kind,name):
    return lucy_settings.file_text(name) if kind=="file" else lucy_config.prompt_layers(name)["effective"]


def mtime(path):
    try:
        return os.stat(path).st_mtime_ns
    except FileNotFoundError:
        return None


def pane_state(tmux,pane):
    """(dead, @lucy_edit) for a pane, or None when it is gone (tmux prints empty fields, exit 0, for a missing pane)."""
    try:
        found,dead,what=(tmux("display-message","-p","-t",pane,"#{pane_id}\t#{pane_dead}\t#{@lucy_edit}")+"\t\t").split("\t")[:3]
    except (RuntimeError,OSError,subprocess.SubprocessError):
        return None
    return (dead=="1",what) if found==pane else None


def open_leaf(tmux,leaf,editor,here,kind,name):
    """Pool job: focus the one leaf edit pane if it is open, else write the working copy and split a leaf pane
    under this Control pane. The pane id lives in the session option @lucy_ctl_leaf (shared by all Control panes)."""
    pane=tmux("show-options","-qv","-t",here,"@lucy_ctl_leaf")
    if pane:
        state=pane_state(tmux,pane)
        if state and not state[0]:
            tmux("select-window","-t",pane)
            tmux("select-pane","-t",pane)
            what=state[1]
            other_kind,_,other=what.partition(":")
            path=edit_copy_path(other_kind,other) if other else None
            return {"focused":pane,"what":what,"kind":other_kind,"name":other,"path":path,"mtime":mtime(path) if path else None}
        if state:
            tmux("kill-pane","-t",pane)   # a dead leftover
    path=edit_copy_path(kind,name)
    write_copy(path,copy_text(kind,name))
    new=tmux("split-window","-v","-l","50%","-t",here,"-P","-F","#{pane_id}",leaf,"--watch","--editor",editor,str(path))
    tmux("set-option","-p","-t",new,"remain-on-exit","off")
    tmux("set-option","-p","-t",new,"@lucy_title","Edit")
    tmux("set-option","-p","-t",new,"@lucy_edit",f"{kind}:{name}")
    tmux("set-option","-t",here,"@lucy_ctl_leaf",new)
    return {"opened":new,"kind":kind,"name":name,"path":path,"mtime":mtime(path)}


def watch_copy(tmux,pane,path):
    """Pool job: is the leaf pane still open, and the working copy's mtime."""
    state=pane_state(tmux,pane)
    return bool(state and not state[0]),mtime(path)


def save_copy(kind,name,path):
    """Pool job: save the working copy through lucy_settings (its validation and versioning)."""
    with open(path,encoding="utf-8") as f:
        text=f.read()
    if kind=="file":
        out=lucy_settings.set_file(name,text)
        if not out["changed"]:
            return "no change"
        return f"saved v{out['version']} · {name}: "+", ".join(out["changed"][:4])+(" …" if len(out["changed"])>4 else "")
    if text==lucy_config.prompt_layers(name)["effective"]:
        return "no change"
    lucy_settings.set_prompt(name,text)
    return f"saved v{len(lucy_settings.prompt_versions(name))} · {name}"


class Control:
    """State and key handling for one pane. tick() and key() never wait on I/O."""
    def __init__(self,kind,pool=None,clock=time.monotonic,editor=run_editor,tmux=tmux_call,which=shutil.which):
        self.kind,self.pool,self.clock,self.editor=kind,pool or ThreadPoolExecutor(max_workers=2),clock,editor
        self.tmux,self.which=tmux,which
        self.fileview=False     # Settings: F toggles keys / whole files
        self.edit=None          # the open leaf edit this pane watches: {kind, name, path, pane, mtime, opened, ok}
        self.watch_due=0.0
        self.pending={}
        self.message=("",False)
        self.mode=None          # None, "edit" or "filter"
        self.buf=self.err=""
        self.confirm=None       # (text, action)
        self.external=None
        self.sel=self.offset=self.scroll=0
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

    def close(self):
        self.pool.shutdown(wait=False,cancel_futures=True)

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
        if self.kind=="settings" and self.need and self.submit("load",lucy_settings.entries,self._entries):
            self.need=False
        elif self.kind=="services" and now>=self.due:
            check=now>=self.check_due or self.loaded is None
            if self.submit("load",lambda known=None if check else self.loaded:load_services(known),self._services):
                self.due=float("inf")
                if check:
                    self.check_due=now+float(lucy_config.get("ui.control.service_seconds"))
        elif self.kind=="prompts":
            if self.need and self.submit("load",prompt_names,self._names):
                self.need=False
            name=self.name()
            if name and name not in self.layers and now>=self.retry.get(name,0.0):
                self.submit("layers",lambda n=name:(n,lucy_config.prompt_layers(n)),self._layers)
        if self.edit and now>=self.watch_due and not {"watch","save"}&set(self.pending):
            edit=self.edit
            try:
                every=float(lucy_config.get("ui.control.edit_watch"))
            except (KeyError,TypeError,ValueError):
                every=0.5
            self.watch_due=now+every
            self.submit("watch",lambda:watch_copy(self.tmux,edit["pane"],edit["path"]),self._watched)
        dirty,self.dirty=self.dirty,False
        return dirty

    def _entries(self,result,error):
        if error:
            self.message=(f"Unavailable: {error}",True)
        else:
            self.entries=result
            self.sel=min(self.sel,max(0,len(visible(result,self.filter))-1))

    def _services(self,result,error):
        self.due=self.clock()+float(lucy_config.get("ui.control.refresh_seconds"))
        if error:
            self.message=(f"Unavailable: {error}",True)
        else:
            self.snap,self.loaded=result,result["status"].get("loaded")

    def _names(self,result,error):
        self.names=result if not error else []
        if error:
            self.message=(f"Unavailable: {error}",True)

    def _layers(self,result,error):
        if error:
            self.retry[self.name() or ""]=self.clock()+5.0
            self.message=(f"Unavailable: {error}",True)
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
        if key in ("q","Q","\x1b") and not (key=="\x1b" and self.filter) and not (self.versions is not None):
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
        elif key in ("e",*ENTER) and rows:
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
                note+=f" · restart {restart_target(entry)} to apply"
            self.message=(note,False)
            self.need=True
        self.working="saving…"
        self.submit("work",lambda:lucy_settings.set_value(entry["key"],text),done)

    def on_services(self,key):
        if key in UP+DOWN+(curses.KEY_PPAGE,curses.KEY_NPAGE,curses.KEY_HOME):
            step=1 if key in DOWN else -1 if key in UP else self.rows if key==curses.KEY_NPAGE else -self.rows
            self.scroll=0 if key==curses.KEY_HOME else max(0,self.scroll+step)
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

    def on_prompts(self,key):
        if self.versions is not None:
            return self.on_versions(key)
        target=self.move(key,len(self.names))
        if target is not None and key not in (curses.KEY_PPAGE,curses.KEY_NPAGE):
            self.sel,self.scroll=target,0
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
            if (self.layers.get(name) or {}).get("yours") is None:
                self.message=(f"{name} has no personal override",False)
            else:
                self.confirm=(f"⚠ Reset your {name} prompt?  Y yes · any other key cancels",
                              lambda:self.work(lambda:_reset_prompt(name),self._prompt_done(name)))
        elif key=="v" and self.name():
            name=self.name()
            self.submit("versions",lambda:lucy_settings.prompt_versions(name),self._versions)

    def _prompt_done(self,name):
        def done(result,error):
            self.working=""
            self.message=((str(error) or type(error).__name__),True) if error else (str(result),False)
            self.layers.pop(name,None)
        return done

    def _versions(self,result,error):
        if error:
            self.message=(f"Unavailable: {error}",True)
        else:
            self.versions,self.vsel=list(reversed(result)),0

    def on_versions(self,key):
        count=len(self.versions)
        if key in ("\x1b","q","Q","v"):
            self.versions=None
        elif key in UP+DOWN:
            self.vsel=max(0,min(max(0,count-1),self.vsel+(-1 if key in UP else 1)))
        elif key in ENTER and count:
            name,version=self.name(),self.versions[self.vsel]
            self.versions=None
            self.work(lambda:_restore(name,version),self._prompt_done(name))

    # ---- leaf edit pane
    def start_edit(self,kind,name):
        """e: open (or focus) the one leaf edit pane; the curses thread only submits the job. Without leaf or tmux,
        the old flow: suspend curses and run $EDITOR."""
        leaf,here=self.which("leaf"),os.environ.get("TMUX_PANE")
        if not leaf or not here:
            self.external=(lambda:self.edit_prompt(name)) if kind=="prompt" else (lambda:self.edit_file(name))
            return
        editor=editor_name()
        if not self.submit("leaf",lambda:open_leaf(self.tmux,leaf,editor,here,kind,name),
                           lambda result,error:self._leaf_opened(result,error,editor)):
            self.message=("busy: opening leaf…",False)

    def _leaf_opened(self,result,error,editor):
        if error:
            self.message=(f"leaf failed: {str(error) or type(error).__name__}",True)
            return
        if "focused" in result:
            if self.edit is None and result["kind"]==("file" if self.kind=="settings" else "prompt") and result["path"]:   # adopt a pane this process lost
                self.edit={"kind":result["kind"],"name":result["name"],"path":result["path"],"pane":result["focused"],
                           "mtime":result["mtime"],"opened":result["mtime"],"ok":True}
            self.message=(f"leaf edit pane already open ({result['what'] or 'another edit'}): {LEAF_KEY} opens the editor · q closes leaf",False)
            return
        self.edit={"kind":result["kind"],"name":result["name"],"path":result["path"],"pane":result["opened"],
                   "mtime":result["mtime"],"opened":result["mtime"],"ok":True}
        self.watch_due=0.0
        self.message=(f"editing {result['name']} in leaf: {LEAF_KEY} opens {editor}; each save there is saved here · q closes leaf",False)

    def _watched(self,result,error):
        edit=self.edit
        if edit is None:
            return
        if error:
            self.message=(f"leaf watch: {error}",True)
            return
        alive,stamp=result
        if stamp is not None and stamp!=edit["mtime"]:
            edit["mtime"],edit["closing"]=stamp,not alive
            self.working="saving…"
            self.submit("save",lambda:save_copy(edit["kind"],edit["name"],edit["path"]),self._saved)
        elif not alive:
            self._close_edit()

    def _saved(self,result,error):
        edit=self.edit
        self.working=""
        if edit is None:
            return
        self.layers.pop(edit["name"],None)
        self.need=self.need or edit["kind"]=="file"
        if error:
            edit["ok"]=False
            self.message=(f"{str(error) or type(error).__name__} · not saved; your copy is kept in {edit['path']}",True)
        else:
            edit["ok"]=True
            self.message=(str(result),False)
        if edit.get("closing"):
            self._close_edit()

    def _close_edit(self):
        """The leaf pane closed: stop watching. The copy is removed when its last save worked (or nothing changed);
        after a failed save it is kept, and the next e overwrites it from the effective text."""
        edit,self.edit=self.edit,None
        if edit and edit["ok"]:
            self.submit("cleanup",lambda:os.unlink(edit["path"]) if os.path.exists(edit["path"]) else None,lambda r,e:None)
        elif edit:
            self.message=(self.message[0] if self.message[1] else f"leaf closed; your unsaved copy is kept in {edit['path']}",True)

    def edit_prompt(self,name):
        """Runs with curses suspended (user-driven): edit a copy of your prompt in $EDITOR, then save through lucy_settings."""
        layers=self.layers.get(name) or lucy_config.prompt_layers(name)
        start=layers["yours"] if layers["yours"] is not None else layers["base"]
        lucy_config.data_dir().mkdir(mode=0o700,parents=True,exist_ok=True)
        folder=lucy_config.data_dir()/"edit"
        folder.mkdir(mode=0o700,parents=True,exist_ok=True)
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
                self.message=(f"saved your {name} prompt",False)
        self.work(lambda:lucy_settings.set_prompt(name,text) or "saved",done,"saving…")

    def edit_file(self,name):
        """Fallback without leaf, curses suspended: edit the effective YAML in $EDITOR, then save it on the pool."""
        path=edit_copy_path("file",name)
        try:
            start=lucy_settings.file_text(name)
            write_copy(path,start)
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
        self.work(lambda:save_copy("file",name,path),done,"saving…")

    def run_external(self):
        fn,self.external=self.external,None
        if fn:
            fn()
            self.dirty=True

    def mouse(self,key):
        _,button,x,y=key
        if self.confirm or self.mode:
            return False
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
        out=[(lucy_layout.fit("Lucy Control · "+TITLES[self.kind]+(f"   {self.working}" if self.working else ""),width),"head")]
        shown,style="",None
        if self.mode=="edit" and self.err:
            shown,style=self.err,"bad"
        elif self.message[0]:
            shown,style=self.message[0],"bad" if self.message[1] else "good"
        notes=[(line,style) for line in lucy_layout.wrap(shown,width,True)[:4]] if shown else []
        entry=(self.rows_now() or [None])[min(self.sel,max(0,len(self.rows_now())-1))] if self.kind=="settings" and not self.fileview else None
        if not notes:
            notes=[(lucy_layout.fit(entry["desc"] if entry and entry["editable"] else "",width),"dim")]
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
            last=((f"✎ leaf: {self.edit['name']} ({LEAF_KEY} edits) · " if self.edit else "")
                  +HINTS["files" if self.fileview else self.kind]+(f"   filter: {self.filter}" if self.filter and not self.fileview else ""),"dim")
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
            return [("Config files: e opens the effective YAML in leaf; saves become your overrides","dim")]+self.window(lines,self.sel,room-1)
        return self.window(settings_lines(self.entries,width,self.filter,self.sel),self.sel,room)

    def body_services(self,room,width):
        if self.snap is None:
            return [("loading…","dim")]
        s=self.snap
        lines=services_lines(s["status"],s["readings"],s["watched"],width,s["jobs"],s["metric"],s["floor"])
        self.rows=room
        self.scroll=max(0,min(self.scroll,max(0,len(lines)-room)))
        return [(line,"norm") for line in lines[:3]+lines[3+self.scroll:]]

    def body_prompts(self,room,width):
        if self.versions is not None:
            return [(line,"select" if i==self.vsel else "norm") for i,line in enumerate(version_lines(self.versions,width,self.vsel))]
        names=[("▶ " if i==self.sel else "  ")+n+("  ✎ yours" if (self.layers.get(n) or {}).get("yours") is not None else "")
               for i,n in enumerate(self.names)]
        head=[(lucy_layout.fit(line,width),"select" if i==self.sel else "norm") for i,line in enumerate(names)]
        self.top,self.rows=1,room
        layers=self.layers.get(self.name() or "")
        if layers is None:
            return head+[("loading…","dim")]
        text=prompt_lines(self.name(),layers,self.pmode,width)
        left=max(1,room-len(head)-1)
        self.scroll=max(0,min(self.scroll,max(0,len(text)-left)))
        body=[(line,"add" if self.pmode=="diff" and line.startswith("+") else "del" if self.pmode=="diff" and line.startswith("-") else "norm")
              for line in text[self.scroll:self.scroll+left]]
        return head+[("─"*width,"dim")]+body


# ---- background job bodies (run on the pool, never on the curses thread)
def prompt_names():
    return sorted(p.stem for p in (lucy_config.ROOT/"config"/"prompts").glob("*.yaml"))


def load_services(loaded=None):
    """loaded: the last launchctl answer, reused between checks (ui.control.service_seconds); every call is bounded."""
    import lucy_collector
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


def _reset(entry):
    lucy_settings.reset(entry["key"])
    return f"{entry['path']} reset to default"+(f" · restart {restart_target(entry)} to apply" if entry.get("apply")=="restart" else "")


def _turn_off():
    message=lucy_service.remove()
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
    lucy_settings.reset_prompt(name)
    return f"{name} reset to base"


def _restore(name,version):
    text=version["text"]
    if version.get("redacted"):
        raise ValueError("this version had secrets redacted when it was saved; restoring would write [redacted] into the prompt")
    if text:
        lucy_settings.set_prompt(name,text)
        return f"{name} restored"
    lucy_settings.reset_prompt(name)
    return f"{name} reset to base"


# ---- curses
def palette():
    styles={"norm":0,"head":curses.A_BOLD,"dim":curses.A_DIM,"select":curses.A_BOLD|curses.A_UNDERLINE,
            "bad":curses.A_BOLD,"good":curses.A_BOLD,"add":curses.A_BOLD,"del":curses.A_BOLD}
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
    except curses.error:
        pass
    return styles


def draw(screen,ctl,styles):
    screen.erase()
    height,width=screen.getmaxyx()
    for row,(text,style) in enumerate(ctl.render(height,width)):
        if row<height and width>1:
            try:
                screen.addnstr(row,0,text,width-1,styles.get(style,0))
            except curses.error:
                pass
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
            if ctl.external:
                if mouse:
                    mouse_mode(False)
                curses.def_prog_mode()
                curses.endwin()
                try:
                    ctl.run_external()
                except Exception as exc:
                    ctl.message=(f"{type(exc).__name__}: {exc}",True)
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
