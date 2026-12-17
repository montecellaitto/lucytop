"""A conversation without any model: the owner's doors, the real hooks and tool wrappers, and voices whose words are given."""
import io
import json
import os
import time
from unittest import mock

import contract

import lucytop.lucy.mcp as lucy_mcp
import lucytop.lucy.panes as lucy_panes
import lucytop.plane.chat as chat
import lucytop.plane.journal as lucy_journal
import lucytop.plane.store as lucy_store
import lucytop.plane.turns as lucy_turns
import lucytop.storage.log as lucy_log
import lucytop.storage.relay as relay
from tests.plane.test_chat import Panes

PANE = {"lucy": "%7", "luke": "%8"}
KEY = {"lucy": "C", "luke": "CC"}


class Talk:
    def __init__(self, folder):
        self.folder, self.tmux = folder, Panes()
        lucy_store.open_db().close()
        for voice in KEY:   # each has had a turn: the journal's evidence that its pane is idle
            with lucy_store.connect() as db, db:
                lucy_journal.record_now(db, "lucy-claude", "reply", "turn", key=KEY[voice], end=True)

    def hook(self, voice, event, **payload):
        out = io.StringIO()
        with mock.patch.object(lucy_panes, "hook_output", lambda *a, **kw: ""):
            assert lucy_panes.journal_hook(KEY[voice], io.BytesIO(json.dumps({"hook_event_name": event, "session_id": "s", **payload}).encode()), out) == 0

    def typed(self, voice, prompt):
        """Somebody's line at that voice's prompt: the owner's, or the last one LucyTop typed there."""
        self.hook(voice, "UserPromptSubmit", prompt=prompt)

    def deliver(self, voice):
        assert chat.deliver(KEY[voice], self.tmux) == "typed"
        self.typed(voice, self.tmux.typed(PANE[voice])[-1])

    def tool(self, voice, fn, **args):
        with mock.patch.dict(os.environ, {"LUCY_PANE": KEY[voice]}):
            try:
                return lucy_mcp._lucy_journaled(fn)(**args)
            finally:
                lucy_turns.flush()

    def native(self, voice, name, given, gave, **more):
        self.hook(voice, "PostToolUse", tool_name=name, tool_input=given, tool_response=gave, **more)

    def reply(self, voice, text):
        path = self.folder/f"{voice}-{time.monotonic_ns()}.jsonl"
        path.write_text(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}})+"\n" if text else "")
        self.hook(voice, "Stop", transcript_path=str(path))


def kept(check=True):
    """The whole log, oldest first; every contract holds on it."""
    lucy_journal.flush(10)
    with lucy_store.connect() as db:
        relay.drain(db)
    if check:
        wrong = contract.broken(lucy_log.Log())
        assert not wrong, "\n".join(wrong)
    return lucy_log.Log().read(limit=10**6)


def of(rows, kind, src=None):
    return [m for m in rows if m["kind"] == kind and src in (None, m["src"])]
