"""Shared by the plane tests: a fake tmux holding a voice's pane (handoff and initiative delivery).
Import it as `from tests.plane.helpers import VoiceTmux`."""
import lucytop.core.config as lucy_config


class VoiceTmux:
    """A tmux with Lucy's pane (@lucy_C, %7) unless told otherwise; records every call and its timeout."""
    def __init__(self, title=None, dead="0", command="Python", start="/usr/bin/python3 /repo/src/lucytop/lucy/panes.py --launch C",
                 screen="╭─\n│ > \n╰─\n  ? for shortcuts", option="@lucy_C"):
        self.options = {option: "%7"}
        self.state = {"#{pane_dead}": dead, "#{pane_current_command}": command, "#{pane_start_command}": start,
                      "#{@lucy_title}": lucy_config.get("claude.lucy.title") if title is None else title}
        self.screen, self.calls, self.timeouts, self.input = screen, [], [], ""
    def __call__(self, *args, timeout=None):
        self.calls.append(args)
        self.timeouts.append(timeout)
        if args[0] == "show-options":
            return self.options.get(args[-1], "")
        if args[0] == "display-message":
            fmt = args[-1]
            for name, value in self.state.items():
                fmt = fmt.replace(name, value)
            return fmt
        if args[0] == "capture-pane":   # a list: one screen per capture, the last one repeating
            if isinstance(self.screen, list):
                return self.screen.pop(0) if len(self.screen) > 1 else self.screen[0]
            return self.screen.replace("│ > \n", f"│ > {self.input}\n", 1)   # what was typed shows in the prompt
        if args[0] == "send-keys":
            self.input = "" if args[-1] == "Enter" and "-l" not in args else self.input+args[-1]
        return ""
    def sends(self):
        return [a for a in self.calls if a[0] == "send-keys"]
