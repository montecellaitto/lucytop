"""LucyTop Control window panes (F8). Stub views; the real viewers arrive in the next update.
Never blocks: reads keys with the shared read_key (100 ms timeout) and redraws on resize."""
import curses

TITLES={"settings":"Settings     F8","services":"Services & Tasks","prompts":"Context & Prompts"}
NOTE="coming in the next update"


def draw(screen,kind):
    screen.erase()
    height,width=screen.getmaxyx()
    for row,text in ((0,TITLES.get(kind,kind)),(2,NOTE)):
        if row<height and width>1:
            try:
                screen.addnstr(row,0,text,width-1)
            except curses.error:
                pass
    screen.refresh()


def view(screen,kind,read_key,back):
    """Draw the pane title and a note. q/Esc/F2 call back() and keep running (the pane process never exits);
    the screen redraws on a key or resize only."""
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    screen.timeout(100)
    draw(screen,kind)
    while True:
        try:
            key=read_key(screen)
        except curses.error:
            continue
        if key in ("q","Q","\x1b",curses.KEY_F2) and back:
            try:
                back()
            except Exception:
                pass
        if key is not None:
            draw(screen,kind)
