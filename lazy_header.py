"""Fixed Lazy Terminal header. The shell keeps its own scrollback."""
import os
from pathlib import Path
import subprocess as sp
import sys
import time

LAZY = (' _       ___   ________   __', '| |     / _ \\ |___  /\\ \\ / /', '| |    / /_\\ \\   / /  \\ V /', '| |    |  _  |  / /    \\ /', '| |____| | | |./ /___  | |', '\\_____/\\_| |_/\\_____/  \\_/')
TERMINAL = (' _____ ______________  ________ _   _   ___   _', '|_   _|  ___| ___ \\  \\/  |_   _| \\ | | / _ \\ | |', '  | | | |__ | |_/ / .  . | | | |  \\| |/ /_\\ \\| |', '  | | |  __||    /| |\\/| | | | | . ` ||  _  || |', '  | | | |___| |\\ \\| |  | |_| |_| |\\  || | | || |____', '  \\_/ \\____/\\_| \\_\\_|  |_/\\___/\\_| \\_/\\_| |_/\\_____/')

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
        for line in (*LAZY,"",*TERMINAL):
            row((line.ljust(52),gold))
    elif width>=28 and height>=7:
        for line in LAZY:
            row((line.ljust(28),gold))
    elif width>=20 and height>=7:
        for text in ("|    /\\   ___  \\ /","|   /__\\   /    Y ","|_ /    \\ /__   | "):
            row((text,gold))
        row(("TERMINAL  v0.1",gold))
        row(("Ismael Montecel","37"))
        row(("lazy help",cyan))
        row(state)
        return rows
    else:
        row(("L A Z Y   T E R M I N A L",gold),("   v0.1" if width>=37 else "","37"),("   ","0"),state)
    if 7<=height<11 and width>=28:
        row(("TERMINAL  v0.1   ",gold),("lazy help",cyan))
        row((mode.upper(),state[1]),(" · ^T advice · ^L feed",gray))
        return rows[:height]
    if height>=5:
        if height>=11 and (height<15 or width<52):
            row(("TERMINAL  ",gold),("v0.1  ·  Ismael Montecel" if width>=34 else "v0.1","37"))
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
    if width>=52 and height>=28:
        return 18
    if width>=28 and height>=19:
        return 11
    return 8 if height>=14 else 4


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
