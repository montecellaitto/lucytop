"""Fixed Lazy Terminal header. The shell keeps its own scrollback."""
if __name__ == "__main__" and not __package__:
    # Run by path (a pane, a shim or a self-spawn): put src/ on sys.path in place of this folder, whose
    # module names would shadow others (lucy/mcp.py would hide the mcp SDK).
    import os as _os, sys as _sys
    _here = _os.path.dirname(_os.path.realpath(__file__))
    _sys.path[:] = [_p for _p in _sys.path if _os.path.realpath(_p or ".") != _here]
    _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_here)))
import os
from pathlib import Path
import subprocess as sp
import sys
import time

LAZY = (' _       ___   ________   __', '| |     / _ \\ |___  /\\ \\ / /', '| |    / /_\\ \\   / /  \\ V /', '| |    |  _  |  / /    \\ /', '| |____| | | |./ /___  | |', '\\_____/\\_| |_/\\_____/  \\_/')

def layout(width,height,mode="on"):
    rows=[]
    def row(*parts):
        size=sum(len(text) for text,color in parts)
        left=max(0,(width-size)//2)
        remaining=width-left
        line=" "*left
        for text,color in parts:
            if len(text)>remaining:
                # Never cut mid-word: drop the words that don't fit.
                cut=text[:remaining+1]
                text=cut[:cut.rfind(" ")].rstrip() if " " in cut.strip() else ""
                line+=f"\033[{color}m"+text
                break
            line+=f"\033[{color}m"+text
            remaining=max(0,remaining-len(text))
        rows.append(line+"\033[0m")

    gold="1;33"
    cyan="1;36"
    gray="2;37"
    date=time.strftime("%Y-%m-%d")
    state=("ON","1;32") if mode=="on" else ("OFF","1;33")
    if width>=52 and height>=15:
        for line in LAZY:
            row((line.ljust(28),gold))
    elif width>=28 and height>=7:
        for line in LAZY:
            row((line.ljust(28),gold))
    elif width>=20 and height>=7:
        for text in ("|    /\\   ___  \\ /","|   /__\\   /    Y ","|_ /    \\ /__   | "):
            row((text,gold))
        row(("v0.1",gold))
        row(("Ismael Montecel","37"))
        row(("lazy help",cyan))
        row(state)
        return rows
    else:
        row(("L A Z Y",gold),("   v0.1" if width>=37 else "","37"),("   ","0"),state)
    if 7<=height<11 and width>=28:
        row(("v0.1   ",gold),("lazy help",cyan))
        row((mode.upper(),state[1]),(" · ^T advice · ^L feed",gray))
        return rows[:height]
    if height>=5:
        if height>=11 and (height<15 or width<52):
            row(("v0.1  ·  Ismael Montecel" if width>=34 else "v0.1","37"))
        else:
            row((("v0.1  ·  " if height>=15 else "")+"by Ismael Montecel  ·  "+date,"37"))
    if width>=52:
        row(("lazy ","33"),("on   off   status   machine   catalog   help",cyan))
        row(("lazy ","33"),("timings   comment   optimize",cyan),("    optimize sage","35"))
    else:
        row(("lazy ","33"),("on  off  status  help  machine",cyan))
        row(("lazy ","33"),("catalog  timings  optimize",cyan))
    if len(rows)<height-1:
        gap="    " if width>=32 else "  "
        row(("^T","33"),(" Advice"+gap,gray),("^L","33"),(" Feed"+gap,gray),("^G","33"),(" Clear",gray))
    if len(rows)<height:
        if mode=="on":
            row(state,("  Claude sees input + output" if width>=30 else "  Claude sees I/O",gray),("  ·  Catalog on" if width>=45 else "",gray))
        elif mode=="local":
            row(("lazy status  ·  check mode",cyan))
        else:
            row(state,("  Local shell  ·  Capture paused",gray))
    return rows[:height]


def banner_height(width,height):
    if width>=28 and height>=19:
        return 11
    return 8 if height>=14 else 4


# The compact Lazy pane (owner beta B19): one pane whose header is its border title (@lucy_live_title, cli.BORDER_FORMAT),
# lazy_rows high, growing while it answers, asks or a draft waits, then shrinking back. The state is the session option
# STATE_OPTION (read by cli.size_main on any resize) and the file <session>/state (so an unchanged state costs no tmux call).
STATES=("ready","answering","review","reply")
ACTIVE=frozenset({"answering","review","reply"})   # the states Lazy grows in
STATE_OPTION="@lucy_lazy_state"
LIVE_TITLE="@lucy_live_title"   # pane option the border shows over @lucy_title (cli.BORDER_FORMAT)


def _setting(path,default):
    try:
        import lucytop.core.config as lucy_config
        value=lucy_config.get(path)
        return default if value is None else value
    except Exception:
        return default


def companions():
    """ui.lazy.companions: whether Lazy opens its banner and Activity Feed panes (default off)."""
    return bool(_setting("ui.lazy.companions",False))


def rows(height,state="ready",with_companions=None):
    """Lazy's rows for a window height and state: lazy_rows (grown to lazy_rows_share of the height while ACTIVE), or
    lazy_rows_share always when the companions are on; it gives way down to lazy_min_rows so the grid keeps
    grid_min_rows, and never takes the whole window."""
    lay=_setting("ui.layout",{}) or {}
    share=round(height*float(lay.get("lazy_rows_share",0.4)))
    on=companions() if with_companions is None else with_companions
    want=share if on else max(int(lay.get("lazy_rows",9)),share if state in ACTIVE else 0)
    want=max(int(lay.get("lazy_min_rows",6)),min(want,height-int(lay.get("grid_min_rows",12))-1))
    return max(1,min(want,height-3))


def title(state="ready",slot="lucytop"):
    """The one-line header: ui.lazy.header filled with the slot, the state's words and its key hints."""
    state=state if state in STATES else "ready"
    words=(_setting("ui.lazy.states",{}) or {}).get(state,state)
    hints=(_setting("ui.lazy.hints",{}) or {}).get(state,"")
    text=str(_setting("ui.lazy.header","Lazy · {slot} · {state} · {hints}"))
    try:
        text=text.format(slot=slot,state=words,hints=hints)
    except (KeyError,IndexError,ValueError):
        text=f"Lazy · {slot} · {words} · {hints}"
    return text.rstrip(" ·")


def announce(state,folder=None,pane=None,tmux=None):
    """A state change in the Lazy pane (the helper calls it): the header shows it and the pane grows or shrinks to
    rows(). Only in LucyTop's layout (LUCY_DASHBOARD in tmux); a state equal to the last one written to
    <folder>/state does nothing. Each tmux call bounded by ui.lazy.state_timeout; a zoomed window is not resized (the
    unzoom re-runs the resize, which reads STATE_OPTION). Never raises; returns whether it changed anything."""
    pane=pane or os.getenv("TMUX_PANE")
    if state not in STATES or not pane or not (tmux or os.getenv("TMUX") and os.getenv("LUCY_DASHBOARD")):
        return False
    mark=Path(folder)/"state" if folder else None
    try:
        if mark is not None and mark.exists() and mark.read_text().strip()==state:
            return False
    except OSError:
        pass
    wait=float(_setting("ui.lazy.state_timeout",0.5))
    def call(*args):
        if tmux:
            return str(tmux(*args) or "")
        return sp.run(["tmux",*args],capture_output=True,text=True,timeout=wait).stdout.strip()
    try:
        if mark is not None:
            mark.write_text(state+"\n")
        call("set-option","-t","main",STATE_OPTION,state)
        call("set-option","-p","-t",pane,LIVE_TITLE,title(state,"lucytop"))
        got=call("display-message","-p","-t",pane,"#{window_height} #{window_zoomed_flag}").split()
        if len(got)==2 and got[1]=="0":
            # the same split as cli.size_main (the grid gets height-rows-1 of height = window_height+1): Lazy's own
            # rows are what is left under its border line
            call("resize-pane","-t",pane,"-y",str(max(1,rows(int(got[0])+1,state)-2)))
        elif len(got)==2:
            call("set-option","-t","main","@lucy_resize_pending","1")
        return True
    except (OSError,ValueError,sp.SubprocessError):
        return False


def pin(pane,folder):
    def tmux(*args):
        return sp.check_output(["tmux",*args],text=True,timeout=3,stderr=sp.DEVNULL).strip()
    try:
        w,h=map(int,tmux("display-message","-p","-t",pane,"#{pane_width} #{pane_height}").split())
        if h<9:
            return None
        lines=banner_height(w,h)
        target=tmux("split-window","-d","-b","-v","-l",str(lines),"-t",pane,"-P","-F","#{pane_id}",
                    sys.executable,str(Path(__file__).resolve()),str(folder),pane)
        if os.getenv("LUCY_DASHBOARD"):
            sp.run(["tmux","set-option","-t","main","@lucy_header",target],capture_output=True)
        sp.run(["tmux","set-option","-p","-t",target,"@lucy_title","Lazy   ·   F5"],capture_output=True)
        return target
    except (ValueError,OSError,sp.SubprocessError):
        return None


def main():
    if sys.argv[1]=="--once":
        width=os.get_terminal_size().columns or 80
        print("\n".join(layout(width,18)))
        return
    root=Path(sys.argv[1])
    last=None
    while sys.argv[1]=="-" or root.is_dir():
        size=os.get_terminal_size()
        try:
            mode=(root/"mode").read_text().strip() if sys.argv[1]!="-" else "local"
        except OSError:
            mode="on"
        if last!=(size,mode):
            lines=layout(*size,mode)
            print("\033[?25l\033[2J"+"".join(f"\033[{n};1H{line}" for n,line in enumerate(lines,1)),end="",flush=True)
            last=size,mode
        time.sleep(.35)


if __name__=="__main__":
    main()
