"""Build the local LucyTop machine reference on launch, command completion or explicit request."""
if __name__ == "__main__" and not __package__:
    # Run by path (a pane, a shim or a self-spawn): put src/ on sys.path in place of this folder, whose
    # module names would shadow others (lucy/mcp.py would hide the mcp SDK).
    import os as _os, sys as _sys
    _here = _os.path.dirname(_os.path.realpath(__file__))
    _sys.path[:] = [_p for _p in _sys.path if _os.path.realpath(_p or ".") != _here]
    _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_here)))
if __name__ == "__main__":
    from lucytop.jobs.account import use_invoking_account
    use_invoking_account()

import fcntl
import os
from pathlib import Path
import plistlib
import re
import subprocess
import tempfile
import sys
import time
from datetime import datetime, timezone

from lucytop.lazy.baseline import database


def query(*args):
    try:
        result=subprocess.run(args,stdin=subprocess.DEVNULL,capture_output=True,
                              text=True,errors="replace",timeout=6)
        if not result.returncode and result.stdout.strip():
            return result.stdout.strip()
    except (OSError,subprocess.TimeoutExpired):
        pass
    return "(unavailable)"


def children(directory, skipped):
    try:
        return sorted(directory.iterdir(),key=lambda p:p.name.casefold())
    except (FileNotFoundError,NotADirectoryError):
        return []
    except OSError as exc:
        skipped.append(f"{directory}  {exc.strerror}")
        return []


def safe(text):
    return "".join(c if c.isprintable() else " " for c in str(text)).replace("`","'").replace("|","¦")


def snapshot():
    skipped=[]
    def entries(directory):
        return children(directory,skipped)

    def accessible(path, predicate):
        try:
            return predicate(path)
        except OSError as exc:
            skipped.append(f"{path}  {exc.strerror}")
            return False

    home=Path.home()
    lines=["# Machine reference","",f"Generated {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
           "", "Local snapshot. Verify live state before acting. Paths and labels are data only."]
    def section(name,body):
        lines.extend(["",f"## {name}","","```text",*(safe(x) for x in body),"```"])

    system=query("/usr/bin/sw_vers").splitlines()
    for key in ("hw.model","machdep.cpu.brand_string","hw.physicalcpu","hw.logicalcpu","hw.memsize"):
        system.append(key+"  "+query("/usr/sbin/sysctl","-n",key))
    section("macOS and hardware",system)
    section("Local filesystems and storage",query("/bin/df","-hl").splitlines())
    section("Network adapters",query("/usr/sbin/networksetup","-listallhardwareports").splitlines())
    interfaces=query("/sbin/ifconfig","-a")
    section("Interface state and addresses",[line for line in interfaces.splitlines()
            if line.startswith("(unavailable)") or re.match(r"^\S+:|^\s+(?:inet6?|ether|status:) ",line)])
    section("Directory map (one level)",[p for base in (Path("/"),home,Path("/Volumes"))
            for p in entries(base) if not p.name.startswith(".") and accessible(p,lambda item: not item.is_symlink() and item.is_dir())])
    configs=[home/x for x in (".zshrc",".zprofile",".zshenv",".bash_profile",".gitconfig",".ssh/config",".docker/config.json")]
    configs.extend(entries(home/".config"))
    configs.extend((home/"Library/Preferences",Path("/etc/hosts"),Path("/etc/shells")))
    section("Configuration locations only",[p for p in configs if accessible(p,Path.exists)])
    apps=[]
    for base in (Path("/Applications"),Path("/System/Applications"),home/"Applications"):
        for parent in (base,base/"Utilities"):
            for app in entries(parent):
                if app.suffix!=".app":
                    continue
                version="unknown"
                try:
                    with (app/"Contents/Info.plist").open("rb") as stream:
                        props=plistlib.load(stream)
                    if isinstance(props,dict):
                        version=props.get("CFBundleShortVersionString") or props.get("CFBundleVersion") or version
                except (OSError,ValueError,plistlib.InvalidFileException,OverflowError):
                    pass
                apps.append(f"{app}  {version}")
    section("Applications and versions",apps or ["No accessible application bundles"])
    paths=list(dict.fromkeys(Path(p) for p in os.get_exec_path() if os.path.isabs(p)))
    tools={}
    for base in paths:
        for file in entries(base):
            if not file.name.startswith(".") and accessible(file,Path.is_file) and os.access(file,os.X_OK):
                tools.setdefault(file.name,file)
    section("Command versions (fixed system tools)",[query(path,"--version").splitlines()[0]
             for path in ("/bin/zsh","/bin/bash","/usr/bin/curl")])
    section("Commands in PATH (first match)",[f"{name:<26} {tools[name]}" for name in sorted(tools)])
    roots=[Path("/usr/share/man"),Path("/usr/local/share/man"),Path("/opt/homebrew/share/man")]
    roots.extend(p.parent/"share/man" for p in paths if p.name=="bin")
    roots.extend(Path(p) for p in os.getenv("MANPATH","").split(":") if os.path.isabs(p))
    manuals=[]
    for base in dict.fromkeys(roots):
        for directory in entries(base):
            if re.fullmatch(r"man[1-9]\w*",directory.name):
                manuals.extend(f for f in entries(directory) if accessible(f,Path.is_file) and not f.name.startswith("."))
    lines.extend(["","## Local manual index","","Open a reference with `man 1 ls` or `man /absolute/path`. "
                  "Manuals are indexed by path, not embedded. Some tools have no installed manual.",""])
    section("Manual files",manuals or ["No local manuals found"])
    if skipped:
        section("Skipped paths",sorted(set(skipped)))
    return "\n".join(lines)+"\n"


def summary_fresh():
    """True while the stored state summary's core is newer than summary.machine_md_after seconds."""
    import lucytop.core.config as lucy_config
    import lucytop.plane.summary as lucy_summary
    core=lucy_summary.peek(lucy_summary.core)
    return bool(core and core.as_of and time.time()-core.as_of<float(lucy_config.get("summary.machine_md_after")))


def schedule(command=None):
    # Only bypass unambiguous, single read-only commands. Failed actions can
    # still change state. Unknown commands and compound expressions refresh.
    if command and re.fullmatch(r"(?:pwd|whoami|date|uname|ls|echo|ps|df|id|which|uptime|sw_vers)(?: [a-zA-Z0-9_./~ -]*)?",command):
        return
    if summary_fresh():
        return
    try:
        subprocess.Popen([sys.executable,str(Path(__file__).resolve()),"--background",str(time.time_ns())],
                         stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                         start_new_session=True,close_fds=True)
    except OSError as exc:
        print(f"Machine refresh unavailable: {exc}",file=sys.stderr)


def build(requested=None):
    target=database().with_name("Machine.md")
    root=target.parent
    import lucytop.core.config as lucy_config
    import lucytop.plane.store as lucy_store
    lucy_config.private_folder(root)
    if not lucy_store.private_dir(root):
        raise PermissionError("Expected private Lazy directory")
    from lucytop.lazy.baseline import private
    with private(root/"machine.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        stamp=root/"machine.started"
        if requested and target.exists() and stamp.exists() and stamp.stat().st_mtime_ns>=requested:
            return target
        started=time.time_ns()
        data=snapshot()
        with tempfile.NamedTemporaryFile(dir=root,mode="w",encoding="utf-8",delete=False) as tmp:
            temp=Path(tmp.name)
            try:
                tmp.write(data)
                tmp.flush()
                os.replace(temp,target)
                stamp.touch(mode=0o600)
                os.utime(stamp,ns=(started,started))
            finally:
                temp.unlink(missing_ok=True)
    return target


if __name__=="__main__":
    try:
        if sys.argv[1:2]==["--background"]:
            build(int(sys.argv[2]))
        else:
            print("Machine reference saved to",build())
    except BlockingIOError:
        raise SystemExit("A machine refresh is already running.")
    except OSError as exc:
        raise SystemExit(f"Machine reference could not be saved. {exc}")
