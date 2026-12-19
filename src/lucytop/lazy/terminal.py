"""LucyTop F5. Proposal generation and shell execution are separate states."""
if __name__ == "__main__" and not __package__:
    # Run by path (a pane, a shim or a self-spawn): put src/ on sys.path in place of this folder, whose
    # module names would shadow others (lucy/mcp.py would hide the mcp SDK).
    import os as _os, sys as _sys
    _here = _os.path.dirname(_os.path.realpath(__file__))
    _sys.path[:] = [_p for _p in _sys.path if _os.path.realpath(_p or ".") != _here]
    _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_here)))
if __name__ == "__main__":
    from lucytop.core.python import ensure
    ensure(__file__)
    from lucytop.jobs.account import use_invoking_account
    use_invoking_account()

import collections
import lucytop.core.config as lucy_config
import curses as c
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import shutil
import signal
import subprocess as sp
import tempfile
import textwrap
import time
import threading
import lucytop.lazy.baseline as baseline
import lucytop.lazy.catalog as catalog
import lucytop.llm.gateway as lucy_llm

CHECKS={
    "network":("/sbin/ifconfig","-a"),
    "route":("/sbin/route","-n","get","default"),
    "routes":("/usr/sbin/netstat","-rn","-f","inet"),
    "adapters":("/usr/sbin/networksetup","-listallhardwareports"),
    "dns":("/usr/sbin/scutil","--dns"),
    "listeners":("/usr/sbin/lsof","-nP","-iTCP","-sTCP:LISTEN"),
    "processes":("/bin/ps","-axo","pid=,ppid=,%cpu=,%mem=,state=,comm="),
    "services":("/bin/launchctl","list"),
    "disks":("/bin/df","-h","-l"),
    "memory":("/usr/bin/vm_stat",),
    "system":("/usr/bin/sw_vers",),
    "files":("/bin/ls","-1A", "."),
    "containers":("docker","ps","-a","--format","{{.Names}}  {{.Image}}  {{.Status}}  {{.Ports}}"),
    "projects":("docker","compose","ls"),
}
L=lucy_config.get("limits")
PROMPT=lucy_config.prompt("lazy_agent",checks=", ".join(CHECKS),checks_per_round=L["checks_per_round"],
                          rounds=L["rounds"],checks_total=L["checks_total"],lazy_context=L["lazy_context"])


def recent_log(folder):
    path=folder/"activity.log"
    if not path.exists():
        return []
    with path.open("rb") as stream:
        stream.seek(max(0,path.stat().st_size-32768))
        lines=stream.read().decode(errors="replace").splitlines()
    result=[]
    for line in reversed(lines):
        fields=line.split("  ",2)
        if len(fields)<3:
            continue
        if fields[1]=="Clear":
            break
        if fields[1]=="Local":
            result.append(fields[0]+"  Local command withheld")
        elif fields[1] in ("Ask","Approved","Exit","Plan","Finding","Check","Claude","Result","Draft","Cancelled"):
            result.append(clean(line)[:350])
        if len(result)>=12:
            break
    return result[::-1]


def inspect_local(name,cwd):
    if name=="hardware_mac":
        import lucytop.jobs.metrics as lucy_metrics
        return "\n".join(f"{k} {v}" for k,v in lucy_metrics.network()
                         if k.startswith(("Hardware en","Adapter en")) or k.endswith("HW MAC"))
    args=CHECKS.get(name)
    if re.fullmatch(r"port:[1-9]\d{0,4}",name) and int(name[5:])<=65535:
        args=("/usr/sbin/lsof","-nP","-i:"+name[5:])
    if re.fullmatch(r"pid:[1-9]\d{0,7}",name):
        args=("/bin/ps","-p",name[4:],"-o","pid,ppid,user,state,%cpu,%mem,comm")
    if not args:
        raise ValueError("Unknown check. Request a specific command for review.")
    if args[0]=="docker":
        binary=next((p for p in ("/usr/local/bin/docker","/opt/homebrew/bin/docker",
                    "/Applications/Docker.app/Contents/Resources/bin/docker") if os.access(p,os.X_OK)),None)
        if not binary:
            return "Docker CLI unavailable"
        args=(binary,*args[1:])
    run=sp.run(args,cwd=cwd,stdin=sp.DEVNULL,capture_output=True,text=True,errors="replace",timeout=6)
    raw=run.stdout or run.stderr
    if name=="processes":
        raw="\n".join(sorted(raw.splitlines(),key=lambda row:float(row.split()[2]) if len(row.split())>2 and row.split()[2].replace(".","").isdigit() else 0,reverse=True))
    text="\n".join(clean(line) for line in raw[:9000].splitlines())
    return f"exit {run.returncode}\n"+text+("\n[truncated]" if len(raw)>9000 else "")


LIMIT=lucy_config.get("limits.terminal_capture_kb")*1024
def setting(env,path):
    """An environment override, else the value from config/lucytop.yaml."""
    return os.getenv(env) or lucy_config.get(path)


CALL_LIMIT=int(setting("LAZY_CALL_TIMEOUT","lazy.timeouts.call"))
TOTAL_LIMIT=int(setting("LAZY_TIMEOUT","lazy.timeouts.total"))
from lucytop.core.secrets import SECRET_RULES, clean  # noqa: F401  (masking lives in lucy_secrets)


def identity(data):
    if str(data.get("PID","")).isdigit():
        cmd=["ps","-p",str(data["PID"]),"-o","lstart=,comm="]
    elif re.fullmatch("[a-f0-9]{12,64}",str(data.get("container",""))):
        cmd=["docker","inspect","--type","container","--format","{{.Id}}",data["container"]]
    else:
        return ""
    try:
        return sp.check_output(cmd,timeout=2,text=True,stderr=sp.DEVNULL).strip()
    except (sp.SubprocessError,OSError):
        return None


def publish(panel,**fields):
    if not os.getenv("TMUX"):
        return
    data={"panel":panel,"time":int(time.time()),**fields}
    if panel=="Cleared":
        data={}
    elif "PID" in fields or "container" in fields:
        data["identity"]=identity(fields)
    if panel!="Cleared":
        import lucytop.plane.journal as lucy_journal
        who=fields.get("Name") or fields.get("name") or data.get("identity")
        lucy_journal.action(panel,f"selected {who}" if who else "selected")
    try:
        sp.run(["tmux","set-option","-t","main","@lazy_context",json.dumps(data)[:lucy_config.get("limits.lazy_context")]],
               timeout=.5,stdout=sp.DEVNULL,stderr=sp.DEVNULL)
    except (OSError,sp.TimeoutExpired):
        pass


def target_words(target,now=None):
    """The dashboard selection a question carries, said in words (lazy.context.target_words), never as JSON: which
    view, what (Name, PID or container, as publish() stores them) and how long ago it was selected."""
    now=time.time() if now is None else now
    words=lucy_config.get("lazy.context.target_words")
    what=next((str(target[k]) for k in ("Name","name","container") if target.get(k)),"")
    pid=target.get("PID") or target.get("pid")
    what=(what+(f" (PID {pid})" if pid else "")).strip() or str(target.get("identity") or "")
    age=max(0,int(now-float(target.get("time") or now)))
    try:
        return str(words).format(view=target.get("panel") or "-",what=what or "-",age=f"{age}s" if age<60 else f"{age//60}m",
                                 minutes=lucy_config.get("lazy.context.selection_minutes"))
    except (KeyError,IndexError,ValueError,AttributeError):
        return what or "-"


def context():
    if os.getenv("TMUX"):
        try:
            value=json.loads(sp.check_output(["tmux","show-options","-qv","-t","main","@lazy_context"],
                             timeout=.5,stderr=sp.DEVNULL))
            if isinstance(value,dict):
                return value
        except (OSError,ValueError,sp.SubprocessError):
            pass
    return {}


def local_command(text,cwd,names=()):
    """Resolve the first word without evaluating the submitted line."""
    text=text.strip()
    if re.match(r"(?i)^go\s+to\s+",text):
        return False
    if re.match(r"^(?:[A-Za-z_]\w*=|[({<>$]|\d*[<>]|\w+\s*\(\s*\))",text):
        return True
    lexer=shlex.shlex(text,posix=True,punctuation_chars=True)
    lexer.whitespace_split=True
    lexer.commenters=""
    try:
        word=next(lexer,"")
    except ValueError:
        return True
    if not word:
        return False
    if word in names or word.startswith(("/","./","../","~/","!","[")):
        return True
    return sp.run(["/bin/zsh","-fc",'whence -w -- "$1"', "lazy",word],
                  cwd=cwd,stdin=sp.DEVNULL,stdout=sp.DEVNULL,stderr=sp.DEVNULL,timeout=2).returncode==0


def proposal(text):
    text=text.strip()
    if not text or len(text)>2048 or not text.isprintable():
        raise ValueError("Expected one printable command line. Try a shorter request.")
    if text.startswith(("ASK ","NOTE ")):
        return "Ask",text
    if text.startswith(("`","$ ","#","Error:","API Error","Not logged in")):
        raise ValueError("No command returned. Check Claude in F4.")
    if sp.run(["/bin/zsh","-fnc",text],capture_output=True,timeout=2).returncode:
        raise ValueError("Invalid zsh syntax. Rephrase the request.")
    return "Review",text


LOG_KINDS={"Plan":"finding","Check":"command","Result":"output","Finding":"finding","Local draft":"reply",
           "Claude":"error","Timeout":"error","Retry":"error","Cancelled":"action"}   # Session.log kinds the journal records


class Session:
    def __init__(self,folder):
        self.folder=Path(folder)
        self.cwd=os.getcwd()
        self.events=collections.deque(maxlen=300)
        self.output=collections.deque(maxlen=4000)
        self.history=collections.deque(maxlen=5)
        self.shell=self.child=None
        self.mode="Ask"
        self.last=""
        self.target={}
        self.clarify=None
        self.trace=baseline.Trace()
        self.busy=None
        self.turns=[]
        self.names=set()
        self.local=False
        self.counter=0
        self.path=None
        self.entry=0


    def log(self,kind,text):
        if kind in ("Plan","Finding","Check","Result","Retry","Cancelled","Timeout","Context"):
            self.trace.workflow.append((kind,catalog.sample(str(text),400)))
        if kind in ("Plan","Check","Finding") and self.busy is not None:   # B19: the plan inline, on the busy line
            self.busy.detail=f"{kind}: "+" ".join(clean(str(text)).split())
        if kind in LOG_KINDS:
            catalog.note(self.trace.rid,LOG_KINDS[kind],clean(text)[:lucy_config.get("limits.log_line")])
        self.entry+=1
        line=f"{self.entry:03d} {time.strftime('%H:%M:%S')}  {kind}  {clean(text)[:lucy_config.get('limits.log_line')]}"
        self.events.append(line)
        path=self.folder/"activity.log"
        if path.exists() and path.stat().st_size>LIMIT:
            path.replace(path.with_name("previous.log"))
        with path.open("a") as f:
            f.write(line+"\n")

    def ask(self,request,force=False):
        if self.mode!="Ask" or not request.strip():
            return
        entries=recent_log(self.folder)
        self.log("Ask",request)
        self.local=not force and (request.startswith(":") or local_command(request,self.cwd,self.names))
        if self.local:
            self.clarify=None
            self.target={}
            self.mode,self.last=proposal(request.removeprefix(":"))
            self.log("Local draft",self.last)
            return
        self.target=context()
        if self.target and time.time()-self.target.get("time",0)>lucy_config.get("lazy.context.selection_minutes")*60:
            self.log("Context","Dashboard selection is too old. Continuing without it.")
            self.target={}
        facts={"activity_log":entries,"request":request,"cwd":self.cwd,"selection":self.target}
        if getattr(self,"terminal_results",None):
            facts["terminal_results"]=self.terminal_results
        facts["conversation"]=self.turns
        if getattr(self,"intent",None)=="write":
            facts["intent"]="write_command"
        if self.clarify:
            facts["clarification"]=self.clarify
        self.request=request
        if self.target and "identity" in self.target and (not self.target["identity"] or identity(self.target)!=self.target["identity"]):
            # Stale selection: drop it quietly and answer without it.
            self.target={}
            facts["selection"]={}
        if self.target:
            self.log("Target",target_words(self.target))   # B34: the context that goes with the question, in words
        if re.search(r"\b(that|its?|previous|last|again|why|failed|error|those|them|earlier)\b",request,re.I) and self.history and not self.history[-1].get("local"):
            facts["recent"]=[x for x in list(self.history)[-2:] if not x.get("local")]
            self.log("Context","Using recent entries "+" ".join(str(x["entry"]) for x in facts["recent"]))
        self.log("Context",f"Reviewed {len(entries)} recent activity entries")
        if getattr(self,"use_reference",False):
            import lucytop.lazy.optimize as lazy_optimize
            try:
                lazy_optimize.lookup(facts,self.trace)
            except (OSError,ValueError,baseline.sqlite3.Error):
                self.trace.end("failed")
                self.log("Context","Reference unavailable")
        self.facts=facts
        try:
            columns=os.get_terminal_size(2).columns
        except OSError:
            columns=0
        facts["terminal_columns"]=columns or 80
        facts["scratchpad"]=[]
        self.retries=0
        self.rounds=0
        self.resent=False
        self.started=time.monotonic()
        self.generate()

    def generate(self):
        if self.busy:
            self.busy.label=("Reviewing results" if self.rounds else
                             "Preparing response" if self.facts["scratchpad"] else "Planning next steps")
        facts=self.facts
        self.payload=json.dumps(facts,ensure_ascii=False).encode()+b"\n"
        self.trace.begin("claude",len(self.payload)+len(PROMPT.encode()))
        self.call_started=time.monotonic()
        self.child=lucy_llm.start("lazy_answer",PROMPT,self.payload,model=os.getenv("LAZY_MODEL") or None,cwd=self.folder,
                                  source="lazy",task=self.trace.rid,timeout=TOTAL_LIMIT)
        self.mode="Thinking"

    def review(self):
        result=self.child.wait(.01)
        if result is None:
            now=time.monotonic()
            if now-self.started>TOTAL_LIMIT:
                self.trace.outcome="timeout"
                self.cancel(quiet=True)
                self.log("Timeout",f"Claude did not respond within {TOTAL_LIMIT} seconds")
            elif now-self.call_started>CALL_LIMIT and not self.resent:
                # One slow call should not consume the whole budget. Ask once more.
                self.resent=True
                self.cancel(quiet=True)
                self.trace.end("timeout")
                self.log("Retry",f"No reply after {CALL_LIMIT} seconds. Asking Claude again.")
                self.generate()
            return None
        self.trace.end("ok" if result.ok else "timeout" if result.outcome=="timeout" else "failed",result.usage["out_bytes"])
        self.child=None
        self.mode="Ask"
        if not result.ok:
            self.log("Claude",(result.error or result.outcome)[:400])
            try:   # what to do when Claude Code is missing or not signed in (beta B22, B31)
                import lucytop.lucy.panes as lucy_panes
                hint=lucy_panes.setup_hint("lazy")
            except Exception:
                hint=""
            if hint:
                self.log("Next",hint)
            return ""
        response=result.text.strip()
        pad=self.facts["scratchpad"]
        stage="FINDING" if pad else "PLAN"
        update,_,action=response.partition("\n")
        tag,_,summary=update.partition(" ")
        action=action.strip()
        ref=self.facts.get("machine_reference")
        supported=bool((ref and ref.get("matched",True)) or self.facts.get("reviewed_guidance"))
        handoff = ""
        if action.startswith("ASK {"):
            try:
                packet = json.loads(action[4:])
                question = packet["question"]
                context_note = packet["context"]
                if not all(isinstance(v,str) and v.strip() for v in (question,context_note)):
                    raise ValueError
                action = "ASK " + clean(" ".join(question.split()))
                handoff = clean(" ".join(context_note.split()))[:lucy_config.get("limits.lazy_context")]
            except (KeyError,TypeError,ValueError):
                action = ""
        valid=(supported and action.startswith("NOTE ")) or action.startswith(("ASK ", "CHECK ")) or (
            action.startswith(("COMMAND ","ASK ","NOTE ")) if pad else action=="READY")
        if (tag!=stage or not summary.strip() or not valid
                or ("\n" in action and not action.startswith("NOTE "))
                or re.match(r"COMMAND (?:python[0-9.]*|perl|ruby|(?:ba|z)?sh)\s+-[a-z]*[ce]\b",action)):
            if self.retries>=2:
                raise ValueError("No usable workflow returned. See Ctrl-L for completed checks.")
            self.retries+=1
            self.trace.retries=self.retries
            self.facts["feedback"]=f"Return {stage} and one allowed action on separate lines. No scripts."
            self.log("Retry",self.facts["feedback"])
            self.generate()
            return None
        self.facts.pop("feedback",None)
        summary=clean(summary)[:350]
        self.log(stage.title(),summary)
        pad.append({"stage":stage,"summary":summary})
        if action=="READY":
            self.generate()
            return None
        response=action.removeprefix("COMMAND ")
        if action.startswith("CHECK "):
            checks=self.facts.setdefault("results",{})
            names=list(dict.fromkeys(response.split()[1:]))
            L=lucy_config.get("limits")
            if self.rounds>=L["rounds"] or len(names)>L["checks_per_round"] or len(checks)+len(names)>L["checks_total"] or not names:
                raise ValueError("Diagnostic limit reached. Narrow the request.")
            self.rounds+=1
            pad[-1]["checks"]=[name for name in names if name not in checks]
            if all(name in checks for name in names):
                raise ValueError("No new diagnostic checks requested.")
            for name in names:
                if name in checks:
                    continue
                if self.busy:
                    self.busy.label="Checking "+name
                self.trace.begin("check."+name.partition(":")[0] if name in CHECKS or name=="hardware_mac" or re.fullmatch(r"(pid|port):[0-9]+",name) else "check.invalid")
                self.log("Check",name)
                try:
                    checks[name]=inspect_local(name,self.cwd)
                except (OSError,sp.SubprocessError) as exc:
                    checks[name]=clean(exc)
                result=checks[name]
                self.trace.end("ok" if result.startswith("exit 0\n") or (name=="hardware_mac" and result) else "failed")
                lines=result.splitlines()
                preview=" | ".join(lines[:3])[:240] or "No data"
                self.log("Result",f"{name}  {preview}  ({len(lines)} lines)")
            self.generate()
            return None
        if action.startswith("NOTE "):
            rows=[clean(row.expandtabs(4)).rstrip() for row in action[5:].splitlines()]
            self.mode,self.last="Ask","NOTE "+"\n".join(rows)
        else:
            self.mode,self.last=proposal(response)
        if self.last.startswith("ASK "):
            prior = self.clarify or {}
            exchanges = list(prior.get("exchanges",[]))
            if prior:
                exchanges.append({"question":prior["question"],"answer":clean(self.request)[:1500],
                                  "context":prior.get("context","")})
            self.clarify = {
                "request":prior.get("request",clean(self.request)),
                "question":self.last[4:], "context":handoff or summary,
                "exchanges":exchanges[-6:], "steps":list(pad),
                "activity_log":recent_log(self.folder),
                "check_results":{name:clean(value)[:lucy_config.get("limits.sample")] for name,value in self.facts.get("results",{}).items()},
            }
        else:
            self.clarify = None
        self.log("Draft" if self.mode=="Review" else "Claude",self.last)
        return self.last if self.mode=="Review" else ""

    def execute(self,command):
        if self.mode!="Review" or proposal(command)[0]!="Review":
            return
        if self.target and (context()!=self.target or time.time()-self.target["time"]>300 or ("identity" in self.target and identity(self.target)!=self.target["identity"])):
            self.mode="Ask"
            self.log("Cancelled","Selection changed or expired. Ask again.")
            return
        if not self.shell or self.shell.poll() is not None:
            self.names.clear()
            self.shell=sp.Popen(["/bin/zsh","-f"],cwd=self.cwd,stdin=sp.PIPE,stdout=sp.PIPE,
                                stderr=sp.STDOUT,start_new_session=True,bufsize=0)
            os.set_blocking(self.shell.stdout.fileno(),False)
        self.counter+=1
        self.path=self.folder/f"run-{self.counter}.log"
        self.path.touch(mode=0o600)
        old=self.folder/f"run-{self.counter-lucy_config.get('limits.run_logs_kept')}.log"
        if old.exists():
            old.unlink()
            self.log("Retention","Removed oldest output (20 runs retained)")
        self.output.clear()
        self.command=command
        self.local=self.local or command!=self.last
        self.log("Edited + run" if command!=self.last else "Run",command)
        self.started=time.monotonic()
        self.marker=secrets.token_hex(16)
        self.buffer=b""
        self.count=0
        self.matches=0
        self.truncated=False
        self.mode="Running"
        script="{\n"+command+"\n} </dev/null\n"+'builtin printf "\\n'+self.marker+'%s\\t%s\\t%s\\n" "$?" "$PWD" "${(j: :)${(k)aliases}} ${(j: :)${(k)functions}}"\n'
        self.shell.stdin.write(script.encode())

    def poll(self):
        if self.mode!="Running":
            return
        block=self.shell.stdout.read(65536)
        if block is None:
            return
        if not block:
            self.shell.wait()
            self.shell.stdin.close()
            self.shell.stdout.close()
            self.shell=None
            self.mode="Ask"
            self.log("Shell","Shell ended. Next approved command starts a new shell.")
            return
        self.buffer+=block
        if len(self.buffer)>65536 and b"\n" not in self.buffer:
            self.buffer+=b"\n"
        parts=self.buffer.split(b"\n")
        self.buffer=parts.pop()
        with self.path.open("a") as f:
            for number,part in enumerate(parts):
                line=part.decode(errors="replace")
                if line.startswith(self.marker):
                    code,cwd,names=line[len(self.marker):].split("\t",2)
                    self.names=set(names.split())
                    if cwd:
                        self.cwd=cwd
                    self.mode="Ask"
                    self.log("Exit",f"{code}   {time.monotonic()-self.started:.1f}s   {self.count} lines   {self.path.name}")
                    if self.count>20:
                        self.log("Summary",f"{self.matches} lines mention error, failure or warning. Tab opens output. Ctrl-L shows log path.")
                    self.history.append(dict(entry=self.entry,command=clean(self.command),exit=code,
                        local=self.local,tail="\n".join(list(self.output)[-5:])[-lucy_config.get("limits.sample"):]))
                    return
                line=clean(line)
                if not part and number+1<len(parts) and parts[number+1].startswith(self.marker.encode()):
                    continue
                self.output.append(line)
                self.count+=1
                self.matches+=bool(re.search(r"\b(error|failed|failure|warning|fatal)\b",line,re.I))
                if not self.truncated and f.tell()+len(line.encode())+1<=LIMIT:
                    f.write(line+"\n")
                elif not self.truncated:
                    self.truncated=True
                    self.log("Limit","Saved excerpt capped at 512 KiB. Live tail continues.")

    def cancel(self,quiet=False):
        if self.mode=="Thinking" and self.child:
            self.child.cancel()
            self.child.wait(lucy_llm.KILL_AFTER+.1)
        obj=self.shell if self.mode=="Running" else None
        if obj and obj.poll() is None:
            try:
                os.killpg(obj.pid,signal.SIGTERM)
                obj.wait(timeout=.4)
            except sp.TimeoutExpired:
                os.killpg(obj.pid,signal.SIGKILL)
                obj.wait()
            except ProcessLookupError:
                pass
        if self.mode=="Running":
            self.shell.stdin.close()
            self.shell.stdout.close()
            self.shell=None
            self.log("Stopped","Shell reset. Completed changes remain.")
        elif not quiet:
            self.log("Cancelled",self.mode)
        self.mode="Ask"
        self.child=None

    def close(self):
        if self.mode in ("Running","Thinking"):
            self.cancel()
        if self.shell:
            self.shell.stdin.close()
            try:
                self.shell.wait(timeout=.5)
            except sp.TimeoutExpired:
                self.shell.kill()
                self.shell.wait()
            self.shell.stdout.close()


def event(folder,kind,text):
    path=folder/"activity.log"
    if path.exists() and path.stat().st_size>4*1024*1024:
        path.replace(folder/"previous.log")
    with path.open("a") as stream:
        stream.write(f"{time.strftime('%H:%M:%S')}  {kind}  {clean(text)[:lucy_config.get('limits.log_line')]}\n")


INTENT=lucy_config.prompt("lazy_intent")


def classify(line,folder,turns,trace):
    payload={"line":line}
    if turns:
        payload["previous_turn"]=turns[-1]
    encoded=json.dumps(payload)
    trace.begin("classify",len(encoded.encode())+len(INTENT.encode()))
    result=lucy_llm.call("lazy_classify",INTENT,encoded,model=os.getenv("LAZY_CLASSIFY_MODEL") or None,cwd=folder,source="lazy",task=trace.rid)
    if result.outcome=="failed":
        raise sp.CalledProcessError(1,"lazy_classify",stderr=result.error)
    if result.outcome=="timeout":
        raise sp.TimeoutExpired("lazy_classify",lucy_llm.profile("lazy_classify")["timeout"])
    if result.outcome=="unavailable":
        raise Unavailable(result.error or result.outcome)
    if not result.ok:
        raise OSError(result.error or result.outcome)
    verdict=result.text.strip()
    if verdict not in ("YES","NO"):
        raise ValueError("Invalid classification")
    trace.end(received=result.usage["out_bytes"])
    return verdict

class Unavailable(OSError):
    """The classifier's provider cannot answer at all (no CLI, not signed in): B68 says so instead of "could not tell"."""


def unavailable_lines(reason):
    """B68: Lazy's words while the AI is unavailable (llm.offline.lazy), then what to do (the voices' card hint)."""
    import lucytop.llm.offline as lucy_offline
    out=[lucy_offline.words("lazy",reason=clean(str(reason))[:200])]
    try:
        import lucytop.lucy.panes as lucy_panes
        out.append(lucy_panes.setup_hint("lazy"))
    except Exception:
        pass
    return "\n".join(x for x in out if x)


class BusyLine:
    def __init__(self,trace,label="Checking intent"):
        self.trace=trace
        self.stop=threading.Event()
        self.cancelled=False
        self.editing=False
        self.label=label
        self.detail=""   # the newest plan, check or finding (Session.log), shown after the label
        self.t0=time.monotonic()
        self.worker=threading.Thread(target=self.animate,daemon=True)

    def animate(self):
        import codecs,select
        frames="⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
        i=0
        editing=None
        notice=""
        until=0
        decoder=codecs.getincrementaldecoder("utf-8")("ignore")
        channel=Path(os.environ["LUCY_SESSION"])/"advice.pipe"
        fd=os.open(channel,os.O_RDWR|os.O_NONBLOCK) if channel.exists() else None
        try:
            while not self.stop.is_set() or (editing is not None and not self.cancelled):
                width=os.get_terminal_size(2).columns or 80
                if editing is not None:
                    head="Advice • Enter save / Esc cancel  " if width>55 else "Advice  "
                    line=head+editing[-max(1,width-len(head)-2):]
                elif time.monotonic()<until:
                    line=notice
                else:
                    elapsed=int(time.monotonic()-self.t0)
                    keys="   ^C cancel"+("  ^T advice" if fd is not None else "")
                    line=frames[i%len(frames)]+"  "+self.label+(f"  {elapsed}s" if elapsed>=2 else "")
                    room=max(0,width-1-len(line)-len(keys)-3)
                    line+=(" · "+self.detail[:room] if self.detail and room>8 else "")+keys
                color="36" if editing is not None else "2;37"
                os.write(2,("\r\033[2K\033["+color+"m"+line[:max(0,width-1)]+"\033[0m").encode())
                i+=1
                if fd is None:
                    self.stop.wait(.09)
                    continue
                if not select.select([fd],[],[],.07)[0]:
                    continue
                chunk=os.read(fd,4096)
                if not chunk:
                    break
                for ch in re.sub(r"\x1b\[[0-9;]*[A-Za-z~]","",decoder.decode(chunk)):
                    if editing is None:
                        if ch=="\x14":
                            editing=""
                            self.editing=True
                            stage=self.label
                        continue
                    if ch in "\r\n":
                        if editing.strip():
                            try:
                                catalog.advice(self.trace.rid,stage,editing.strip())
                                notice="Advice saved"
                            except (OSError,baseline.sqlite3.Error):
                                notice="Could not save advice"
                            until=time.monotonic()+1
                        editing=None
                        self.editing=False
                    elif ch in "\x1b\x03":
                        editing=None
                        self.editing=False
                    elif ch in "\x7f\b":
                        editing=editing[:-1]
                    elif ch=="\x15":
                        editing=""
                    elif ch.isprintable() and len(editing)<1000:
                        editing+=ch
        finally:
            if fd is not None:
                os.close(fd)

    def __enter__(self):
        if os.isatty(2) and os.getenv("TERM")!="dumb":
            self.worker.start()
        return self

    def __exit__(self,*exc):
        self.cancelled=exc[0] is not None
        if self.worker.ident is not None:
            wait=time.monotonic() if self.editing else None
            self.stop.set()
            self.worker.join()
            if wait is not None:
                self.trace.steps.append(("advice wait",wait,(time.monotonic()-wait)*1000,"ok",0,0))
            os.write(2,b"\r\033[2K")


def helper(args):
    folder=Path(os.environ["LUCY_SESSION"])
    if args[0]=="--optimize":
        import lucytop.lazy.optimize as lazy_optimize
        try:
            print(lazy_optimize.operate(args[1:],folder))
        except BlockingIOError:
            print("Another optimization is being queued or applied. Try again in a moment.")
            return 1
        except (OSError,ValueError,baseline.sqlite3.Error) as exc:
            print(exc if str(exc).startswith("Optimization unavailable") else f"Optimization unavailable: {exc}")
            return 1
        return 0
    if args[0]=="--catalog":
        try:
            print(catalog.report(args[1:]))
        except (OSError,baseline.sqlite3.Error) as exc:
            print("Catalog unavailable",exc)
        return 0
    if args[0]=="--baseline":
        import sys
        try:
            print(baseline.report(folder.name,args[1],clean(sys.stdin.read().strip()) if args[1]=="comment" else ""))
        except (OSError,baseline.sqlite3.Error) as exc:
            print("Baseline unavailable:",exc)
        return 0
    trace=baseline.Trace()
    rc=None
    try:
        rc=process(args,trace)
        return rc
    finally:
        _state_after(args,rc,folder)
        if args[0]=="--draft":
            try:
                catalog.complete(trace.rid,trace.outcome,trace.workflow,getattr(trace,"reply",""))
            except (OSError,baseline.sqlite3.Error):
                os.write(2,b"Catalog unavailable\n")
            try:
                trace.publish(folder)
            except OSError:
                pass
            try:
                import lucytop.plane.journal as lucy_journal
                lucy_journal.flush(lucy_config.get("journal.flush_wait"))
            except Exception:
                pass


def _state_after(args,rc,folder):
    """The compact pane's state once a helper call ends (B19; lazy/header.announce, best-effort): a drafted command
    waits for review (0), a question waits for the answer (12), an answer, a kept context or a cancel is ready again
    (1, 13); a command run natively (10) changes nothing. A command starting (Local, Approved), ending (Exit) and Ctrl-G
    (--clear) are ready. The helper's exit codes are never changed here."""
    state={0:"review",12:"reply",1:"ready",13:"ready",None:"ready"}.get(rc) if args[0]=="--draft" else \
        "ready" if args[0]=="--clear" or args[0]=="--event" and args[1:2] and args[1] in ("Local","Approved","Exit") else None
    if state:
        import lucytop.lazy.header as lazy_header
        lazy_header.announce(state,folder)


def memory_path():
    """Conversation kept across pane restarts: one slot for LucyTop's F5, one for standalone."""
    slot="lucytop" if os.getenv("LUCY_DASHBOARD") else "standalone"
    return baseline.database().with_name("conversations")/(slot+".json")


def save_history(path,data):
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(path)
    try:
        keep=memory_path()
        lucy_config.private_folder(keep.parent)
        temp=keep.with_name(f".{keep.stem}.{os.getpid()}.tmp")
        fd=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
        with os.fdopen(fd,"w") as stream:
            json.dump(data,stream)
        temp.replace(keep)
    except OSError:
        pass


def keep_interrupted(history,turns,saved,request,s,replying):
    findings=[step["summary"] for step in getattr(s,"facts",{}).get("scratchpad",[]) if step["stage"]=="FINDING"]
    turns.append({"request":clean(request)[:1500],"kind":"interrupted",
                  "reply":"(no reply: the request timed out, failed or was cancelled)",
                  "cwd":clean(s.cwd),"time":time.time(),"findings":findings})
    clarification=saved.get("clarification") if replying else None
    save_history(history,{"turns":turns[-6:],"clarification":clarification})


def question_text(clarification):
    try:
        last=clarification[-1] if isinstance(clarification,list) else clarification
        return str(last.get("question") if isinstance(last,dict) else last)[:300]
    except (AttributeError,IndexError,TypeError):
        return "a question is pending"


def restore_history(folder):
    """Bring back the last conversation for this slot if it is recent."""
    keep=memory_path()
    try:
        if not keep.exists() or time.time()-keep.stat().st_mtime>lucy_config.get("lazy.context.keep_hours")*3600:
            return
        data=json.loads(keep.read_text())
        turns=data.get("turns",[])
        if not turns:
            return
        if time.time()-keep.stat().st_mtime>lucy_config.get("lazy.context.question_minutes")*60:
            data["clarification"]=None  # too old to answer by reflex; the turns still give context
        (Path(folder)/"conversation.json").write_text(json.dumps(data))
        note=f"Context restored: {len(turns)} turn{'s'[:len(turns)!=1]} from {time.strftime('%H:%M',time.localtime(turns[-1].get('time',0)))}. Ctrl-G starts fresh."
        if data.get("clarification"):
            note+=" Pending question: "+question_text(data["clarification"])
        event(Path(folder),"Context",note)
        data["note"]=note
        return data
    except (OSError,ValueError,AttributeError):
        return None


def process(args,trace):
    import sys
    folder=Path(os.environ["LUCY_SESSION"])
    state=folder/"selection.json"
    history=folder/"conversation.json"
    recent=folder/"recent.json"
    pending=folder/"running.json"
    output=folder/"output.txt"
    if args[0]=="--event":
        value=sys.stdin.read().strip()
        event(folder,args[1],value)
        if args[1] in ("Local","Approved"):
            output.unlink(missing_ok=True)
            pending.write_text(json.dumps({"entry":args[1],"command":clean(value)[:1500],"cwd":os.getcwd(),"time":time.time(),"exit":"running"}))
        elif args[1]=="Exit" and pending.exists():
            info=json.loads(pending.read_text())
            info["exit"]=value
            info["output"]=output.read_text() if output.exists() else "[capture unavailable or interactive]"
            runs=json.loads(recent.read_text()) if recent.exists() else []
            tmp=recent.with_suffix(".tmp")
            tmp.write_text(json.dumps(runs[-5:]+[info]))
            tmp.replace(recent)
            from lucytop.lazy.machine import schedule
            schedule(None if info["entry"]=="Approved" else info["command"])
            pending.unlink()
            output.unlink(missing_ok=True)
        return 0
    if args[0]=="--clear":
        publish("Cleared")
        event(folder,"Clear","Context cleared")
        pending.unlink(missing_ok=True)
        output.unlink(missing_ok=True)
        history.unlink(missing_ok=True)
        recent.unlink(missing_ok=True)
        memory_path().unlink(missing_ok=True)
        return 0
    if args[0]=="--status":
        saved=json.loads(history.read_text()) if history.exists() else {}
        turns=saved.get("turns",[])
        print(f"Context    {len(turns)} turn{'s'[:len(turns)!=1]}"+(f", last at {time.strftime('%H:%M',time.localtime(turns[-1].get('time',0)))}" if turns else ""))
        if saved.get("clarification"):
            print("Waiting    "+question_text(saved["clarification"]))
        return 0
    if args[0]=="--verify":
        target=json.loads(state.read_text())
        if target and (target!=context() or time.time()-target.get("time",0)>300 or
                       ("identity" in target and identity(target)!=target["identity"])):
            return 1
        return 0
    request=sys.stdin.read().removesuffix("\n")
    intent="ask"
    try:
        trace.begin("history")
        saved=json.loads(history.read_text()) if history.exists() else {}
        turns=saved.get("turns",[])
        if "--reply" in args:
            if not saved.get("clarification"):
                print("The pending question has expired. Ask again.")
                return 1
            verdict="NO"
        else:
            from lucytop.lazy.route import decide
            recent_turn=bool(turns) and time.time()-turns[-1].get("time",0)<900
            route,why=decide(request,os.getenv("LUCY_FIRST_KIND",""),os.getcwd(),recent_turn)
            trace.begin("route")
            if route=="memory":   # the owner's remember/forget: kept locally, no model
                from lucytop.lazy.route import memory
                trace.outcome="memory"
                print(memory(request))
                return 1
            if route=="run":
                verdict="YES"
            elif route in ("ask","write"):
                verdict="NO"
                intent=route
                if os.isatty(2):
                    os.write(2,f"\033[2;37m{'Write' if route=='write' else 'Lazy'} · {why}\033[0m\n".encode())
            else:
                with BusyLine(trace):
                    verdict=classify(request,folder,turns,trace)
        if verdict=="YES":
            trace.outcome="command"
            return 10
        try:
            catalog.start(trace.rid,folder.name,request)
        except (OSError,baseline.sqlite3.Error):
            os.write(2,b"Catalog unavailable\n")
    except KeyboardInterrupt:
        trace.outcome="cancelled"
        print("Cancelled. Nothing ran.")
        return 13
    except Unavailable as exc:
        trace.outcome="failed"
        print(unavailable_lines(exc))
        return 13
    except (OSError,sp.SubprocessError,ValueError) as exc:
        trace.outcome="timeout" if isinstance(exc,sp.TimeoutExpired) else "failed"
        print("Claude could not tell whether this is a command. Nothing ran.\n"
              "Press Enter to retry, start the line with ? to ask Lazy, or Alt-Enter to run it as typed.")
        return 13
    trace.begin("context")
    import lucytop.lazy.header as lazy_header
    lazy_header.announce("answering",folder)   # B19: the header says so and the pane grows while Lazy works
    if os.isatty(2):
        os.write(2,("Ask  "+clean(request)+"\n").encode())
    request=request.lstrip("?").strip() if request.startswith("?") else request
    if turns and turns[-1].get("kind")=="interrupted" and turns[-1].get("request")==clean(request)[:1500]:
        turns.pop()
    s=Session(folder)
    s.intent=intent
    s.trace=trace
    s.use_reference=True
    if recent.exists():
        s.terminal_results=json.loads(recent.read_text())
    s.turns=turns
    s.clarify=saved.get("clarification") if "--reply" in args else None
    try:
        with BusyLine(trace,"Reading activity") as busy:
            s.busy=busy
            s.ask(request,force=True)
            while s.mode=="Thinking":
                s.review()
                time.sleep(.04)
        if s.last:
            kind="draft" if s.mode=="Review" else "question" if s.clarify else "answer"
            trace.outcome=kind
            trace.reply=s.last
            reply=s.last if kind=="draft" else s.last.partition(" ")[2]
            turns.append({"request":clean(request)[:1500],"kind":kind,
                          "reply":"\n".join(clean(row) for row in reply.splitlines())[:6000],
                          "cwd":clean(s.cwd),"time":time.time(),
                          "findings":[step["summary"] for step in s.facts["scratchpad"]
                                      if step["stage"]=="FINDING"]})
            save_history(history,{"turns":turns[-6:],"clarification":s.clarify})
            s.saved=True
        else:
            keep_interrupted(history,turns,saved,request,s,"--reply" in args)
            reason=s.events[-1].split("  ",2)[-1] if s.events else "No reply"
            print(f"{reason}\nContext kept. Press Enter to retry, or edit the line first.")
            return 13
        if s.mode!="Review":
            if s.last.startswith("ASK "):
                print("Question: " + s.last[4:])
                return 12
            print(s.last.removeprefix("NOTE ") or s.events[-1])
            return 1
        state.write_text(json.dumps(s.target))
        print(s.last)
        return 0
    except (Exception,KeyboardInterrupt) as exc:
        trace.outcome="cancelled" if isinstance(exc,KeyboardInterrupt) else "failed"
        try:
            if not getattr(s,"saved",False):
                keep_interrupted(history,turns,saved,request,s,"--reply" in args)
        except (OSError,ValueError,NameError):
            pass
        print((clean(exc) or "Cancelled")+"\nContext kept. Press Enter to retry, or edit the line first.")
        return 13
    finally:
        s.close()


def terminal_relay(root,env):
    import errno,fcntl,pty,select,termios,tty
    recorder=baseline.Recorder(root)
    channel=root/"advice.pipe"
    os.mkfifo(channel,0o600)
    advising=False
    original=termios.tcgetattr(0)
    token=secrets.token_hex(16)
    env["LUCY_MARK"]=token
    prefix=b"\033]777;"+token.encode()
    pid,master=pty.fork()
    if not pid:
        signal.signal(signal.SIGINT,signal.SIG_DFL)
        os.execve("/bin/zsh",["zsh","-i"],env)

    def resize(*_):
        size=fcntl.ioctl(0,termios.TIOCGWINSZ,b"\0"*8)
        fcntl.ioctl(master,termios.TIOCSWINSZ,size)

    def write(fd,data):
        while data:
            data=data[os.write(fd,data):]

    tail=None
    pending=b""
    output=root/"output.txt"
    old=signal.signal(signal.SIGWINCH,resize)
    try:
        resize()
        tty.setraw(0,termios.TCSANOW)
        while True:
            ready=select.select([master,0],[],[])[0]
            if master in ready:
                try:
                    chunk=os.read(master,65536)
                except OSError as exc:
                    if exc.errno==errno.EIO:
                        break
                    raise
                if not chunk:
                    break
                data=pending+chunk
                pending=b""
                while data:
                    pos=data.find(prefix)
                    if pos<0:
                        start=data.rfind(b"\033")
                        if start>=0 and (prefix.startswith(data[start:]) or data[start:]==prefix):
                            pending=data[start:]
                            data=data[:start]
                        pos=len(data)
                    part=data[:pos]
                    write(1,part)
                    if tail is not None:
                        tail=(tail+part)[-32768:]
                    data=data[pos:]
                    if not data:
                        break
                    if len(data)<len(prefix)+2:
                        pending=data
                        break
                    mark=data[len(prefix):len(prefix)+2]
                    data=data[len(prefix)+2:]
                    excerpt=output_excerpt(tail) if mark==b"E\a" and tail is not None else None
                    if excerpt is not None:   # before the timing write: the Exit event (its own process) reads this file
                        output.write_text(excerpt)
                    if mark[1]==7 and mark[:1] in (b"S",b"D",b"B",b"E"):
                        try:
                            recorder.mark(chr(mark[0]),excerpt=excerpt)
                        except (OSError,ValueError,baseline.sqlite3.Error):
                            write(2,b"\r\nLazy timing unavailable\r\n")
                    if mark==b"B\a":
                        tail=b""
                        output.unlink(missing_ok=True)
                    elif mark==b"E\a":
                        tail=None
            if 0 in ready:
                keys=os.read(0,4096)
                if not keys:
                    break
                if advising or b"\x14" in keys:
                    try:
                        pipe=os.open(channel,os.O_WRONLY|os.O_NONBLOCK)
                    except OSError:
                        if advising:
                            advising=False
                            continue
                    else:
                        try:
                            if not advising:
                                keys=keys[keys.index(b"\x14"):]
                            os.write(pipe,keys)
                            advising=not (keys.endswith(b"\x1b") or any(key in keys for key in (b"\r",b"\n",b"\x03")))
                        except (BrokenPipeError,BlockingIOError):
                            advising=False
                        finally:
                            os.close(pipe)
                        continue
                if tail is not None:
                    tail=None  # Interactive input may be echoed by the application.
                write(master,keys)
    finally:
        termios.tcsetattr(0,termios.TCSANOW,original)
        signal.signal(signal.SIGWINCH,old)
        os.close(master)
    return os.waitstatus_to_exitcode(os.waitpid(pid,0)[1])


def output_excerpt(raw):
    text=raw.decode(errors="replace")
    if "\033[?1049h" in text or "-----BEGIN " in text and "PRIVATE KEY" in text:
        return "[interactive or sensitive output omitted]"
    text=re.sub(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\].*?(?:\a|\x1b\\|$))","",text,flags=re.S)
    text=re.sub(r"[%#] {5,}\r[ \r]*\Z","",text)  # zsh PROMPT_SP
    text="\n".join(clean(line) for line in text.splitlines())
    return ("[earlier output omitted]\n" if len(raw)>=32768 or len(text)>6000 else "")+text[-6000:]


def native(folder):
    import sys
    root=Path(folder)
    helper_path=str(Path(__file__).resolve())
    shutil.copyfile(Path(__file__).with_suffix(".zsh"),root/".zshrc")
    original=os.environ.get("ZDOTDIR",str(Path.home()))
    env=dict(os.environ,ZDOTDIR=folder,LUCY_SESSION=folder,LUCY_HELPER=helper_path,
             LUCY_PYTHON=sys.executable,LUCY_ORIGINAL_DOTDIR=original,LUCY_DATA_DIR=str(lucy_config.data_dir()),
             LUCY_APPROVE_DELAY=str(lucy_config.get("lazy.approve_delay")))
    event(root,"Ready","Interactive zsh. Commands run directly; questions go to Lazy. ? asks, ?? writes a command, Alt-Enter runs as typed. Ctrl-L opens activity history.")
    restored=restore_history(root)
    if restored:
        env["LUCY_RESTORED"]=restored["note"]
        if restored.get("clarification"):
            env["LUCY_REPLYING"]="1"
    feed=None
    pane=os.getenv("TMUX_PANE")
    import lucytop.lazy.header as lazy_header
    extra=lazy_header.companions() or not os.getenv("LUCY_DASHBOARD")   # B19: the banner and feed panes are optional
    env["LUCY_ZOOM_KEY"]=str(lucy_config.get("ui.lazy.zoom_key") or "")
    if pane and os.getenv("LUCY_DASHBOARD"):
        sp.run(["tmux","set-option","-p","-t",pane,"@lucy_session_dir",str(root)],capture_output=True)
        lazy_header.announce("ready",root,pane)   # the one-line header, at lazy_rows
    if pane and os.getenv("LUCY_DASHBOARD") and extra:
        try:
            feed=sp.check_output(["tmux","split-window","-d","-v","-l","14%","-t",pane,
                "-P","-F","#{pane_id}","tail","-n",str(lucy_config.get("limits.feed_tail")),"-F",str(root/"activity.log")],
                text=True,stderr=sp.DEVNULL,timeout=3).strip()
            sp.run(["tmux","set-option","-t","main","@lucy_feed",feed],capture_output=True)
            sp.run(["tmux","set-option","-p","-t",feed,"@lucy_title","Activity Feed"],capture_output=True)
        except (OSError,sp.SubprocessError):
            feed=None
    header=lazy_header.pin(pane,root) if pane and extra else None
    if header:
        env["LUCY_HEADER"]=header
    elif pane and not extra:
        env["LUCY_HEADER"]="border"   # the header is the pane's border title: no banner printed into the shell
    old=signal.signal(signal.SIGINT,signal.SIG_IGN)
    try:
        return terminal_relay(root,env)
    finally:
        signal.signal(signal.SIGINT,old)
        if header and header.startswith("%"):
            if os.getenv("LUCY_DASHBOARD"):
                sp.run(["tmux","set-option","-u","-t","main","@lucy_header"],capture_output=True)
            sp.run(["tmux","kill-pane","-t",header],capture_output=True)
        if feed and feed.startswith("%"):
            sp.run(["tmux","set-option","-u","-t","main","@lucy_feed"],capture_output=True)
            sp.run(["tmux","kill-pane","-t",feed],capture_output=True)


def attach():
    """The client owns only its local tty; Ctrl-] detaches from the daemon's shell."""
    import base64, termios, tty, select
    from lucytop.plane import api
    if not os.isatty(0):
        raise ValueError("Lazy needs an interactive terminal")
    api.ensure()
    with api.Client(owner=True) as client:
        size = shutil.get_terminal_size()
        opened = client.request("pty.open", {"slot":"lucytop" if os.getenv("LUCY_DASHBOARD") else "standalone", "kind":"lazy",
                                             "cwd":os.getcwd(), "rows":size.lines, "cols":size.columns})
        after, resized = 0, True
        original = termios.tcgetattr(0)
        def resize(*_):
            nonlocal resized
            resized = True
        def stop(*_):
            raise SystemExit
        old = {sig:signal.signal(sig, resize if sig == signal.SIGWINCH else stop)
               for sig in (signal.SIGWINCH, signal.SIGHUP, signal.SIGTERM)}
        def write(data):
            while data:
                data = data[os.write(1, data):]
        try:
            tty.setraw(0, termios.TCSANOW)
            while True:
                if resized:
                    size = shutil.get_terminal_size()
                    client.request("pty.resize", {"id":opened["id"], "rows":size.lines, "cols":size.columns})
                    resized = False
                if select.select([0], [], [], .04)[0]:
                    keys = os.read(0, 4096)
                    if not keys or b"\x1d" in keys:
                        return 0
                    client.request("pty.write", {"id":opened["id"], "data":base64.b64encode(keys).decode()})
                got = client.request("pty.read", {"id":opened["id"], "after":after})
                if got["gap"]:
                    write(b"\r\n[earlier terminal output is no longer buffered]\r\n")
                write(base64.b64decode(got["data"], validate=True))
                after = got["end"]
                if got["status"] is not None:
                    return got["status"]
        finally:
            termios.tcsetattr(0, termios.TCSANOW, original)
            for sig, handler in old.items():
                signal.signal(sig, handler)


def main():
    import sys
    if not os.getenv("LUCY_DAEMON_TERMINAL"):
        return attach()
    if os.getenv("LUCY_DAEMON_SESSION"):
        return native(os.environ["LUCY_DAEMON_SESSION"])
    if (not os.getenv("TMUX") and shutil.which("tmux") and os.isatty(0)
            and os.get_terminal_size(0).lines>=10 and not os.getenv("LUCY_STANDALONE")):
        # Isolate standalone scrollback and key bindings from existing tmux sessions.
        env=dict(os.environ,LUCY_STANDALONE="1")
        rc=sp.call(["tmux","-L","lazy-"+secrets.token_hex(6),"-f","/dev/null",
                        "new-session",sys.executable,str(Path(__file__).resolve()),
                        ";","set-option","mouse","on",";","set-option","status","off"],env=env)
        if not rc:
            return 0
    if not os.getenv("LUCY_DASHBOARD"):
        from lucytop.lazy.machine import schedule
        schedule()
    def stop(*_):
        raise SystemExit
    for sig in (signal.SIGHUP,signal.SIGTERM):
        signal.signal(sig,stop)
    import fcntl
    base=Path(tempfile.gettempdir())/f"lucytop-{os.getuid()}"
    base.mkdir(mode=0o700,exist_ok=True)
    from lucytop.plane.store import private_dir
    if not private_dir(base):
        raise RuntimeError("Private LucyTop temporary directory unavailable")
    for old in base.glob("session-*"):
        if old.is_symlink() or not (old/"owner").is_file():
            continue
        try:
            with (old/"owner").open() as lock:
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                shutil.rmtree(old)
        except OSError:
            pass
    if os.getenv("LUCY_DASHBOARD") and os.isatty(1):   # LucyTop's Lazy pane: one line on what Lazy is for (beta B31)
        try:
            print("\033[2m"+str(lucy_config.get("claude.card.intro.lazy"))+"\033[0m",flush=True)
        except Exception:
            pass
    with tempfile.TemporaryDirectory(prefix="session-",dir=base) as folder:
        lock=(Path(folder)/"owner").open("x")
        fcntl.flock(lock,fcntl.LOCK_EX)
        try:
            return native(folder)
        finally:
            lock.close()


if __name__=="__main__":
    import sys
    raise SystemExit(helper(sys.argv[1:]) if sys.argv[1:] else main())
