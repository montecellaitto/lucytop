"""A recorded real day replayed (Beta 3 M0; design 56): the owner's own bus, journal and readings (knowledge/evals.py
record) fed, minute by minute, to the mind this code builds, in a scratch data folder with a fake clock.

What goes in: the collector's history, changes and per-minute metrics, the journal (the owner's lines, the voices'
turns, acts), outcomes, Decisions, memories and every bus event the mind did not make itself (made_by_mind): what it
raises is this code's, not the recording's. Rows from before the first event are the past it starts with.

What is judged, with no model and nobody asked (score()):
- wakes: each event a voice's Nudger wants; a nudge is one it would also send: no recorded turn of that voice open or
  ended within initiative.quiet_seconds, not still in the turn of its last nudge (taken as long as its median recorded
  turn), and its hourly budget not spent (the Nudger's own limits and the owner's recorded level, plane/initiative.py;
  F12 and what was on the pane's screen are not known). Each nudge is published as initiative.nudge;
- false wakes: the share of the nudges after which, in the recording, that voice did and proposed nothing and the owner
  neither acted nor wrote within outcomes.window_seconds (signals._false_wakes), and per observed day. On a busy day
  the owner is nearly always writing, so this is a lower bound;
- handled without a voice (signals._handled); model runs the mind asked for (queued, never run);
- as recorded, not this code's doing: model turns per useful outcome (voice replies and background calls that answered,
  over acts that ended well and were not corrected).
Not replayable: metric and latest-only jobs keep no past `latest` reading, so what only those show (a process list's
labels, storage-space streams) is missing. Scores of two versions of the code compare; they are not the live day's."""
import json
import sqlite3
import statistics
import time

import lucytop.knowledge.outcomes as lucy_outcomes
import lucytop.storage.db as lucy_db
import lucytop.knowledge.replay as replay
import lucytop.plane.initiative as lucy_initiative
import lucytop.plane.store as lucy_store

MADE = ("mind.", "idea.", "initiative.", "dream.")
MADE_TOPICS = ("stream.librarian", "journal.librarian", "memory.novel", "memory.auto")
# table -> the SQL time of a row (seconds); journal and events are inserted by hand (their ids move)
TABLES = {"history": "at", "changes": "at", "metrics": "(minute+1)*60", "memories": "created", "memory_links": "at",
          "lineage": "at", "outcomes": "at", "actions": "created", "episodes": "started"}


def made_by_mind(topic):
    return str(topic).startswith(MADE) or topic in MADE_TOPICS


class RealDay(replay.Replay):
    def __init__(self, source, clock, embedder, step=60):
        self.src = lucy_db.connect(source, "state", "ro")
        self.t0, self.t1 = self.src.execute("SELECT MIN(at), MAX(at) FROM events").fetchone()
        if self.t0 is None:
            raise ValueError("the recording holds no events")
        clock.set(self.t0)
        lt = time.localtime(self.t0)
        super().__init__({"day": [lt.tm_year, lt.tm_mon, lt.tm_mday]}, clock, embedder)
        lucy_outcomes.ensure(self.state)
        with self.state:   # the owner's own Initiative levels
            self.state.executemany("INSERT OR REPLACE INTO meta VALUES(?,?)", self.src.execute(
                "SELECT key, value FROM meta WHERE substr(key,1,?)=?", (len(lucy_initiative._META_LEVEL), lucy_initiative._META_LEVEL)).fetchall())
        self.step, self.host, self.ids, self.fed = step, lucy_store.local_host(), {}, 0

    def close(self):
        super().close()
        self.src.close()

    def copy(self, table, when, lo, hi):
        """The recording's rows of table in (lo, hi], oldest first, by the columns both schemas have."""
        have = {r[1] for r in self.state.execute(f'PRAGMA table_info("{table}")')}
        cols = [r[1] for r in self.src.execute(f'PRAGMA table_info("{table}")') if r[1] in have]
        if not cols:
            return
        rows = self.src.execute(f'SELECT {", ".join(cols)} FROM "{table}" WHERE {when}>? AND {when}<=? ORDER BY {when}, rowid',
                                (lo, hi)).fetchall()
        host = cols.index("host") if "host" in cols else None
        if host is not None:
            rows = [(*r[:host], self.host, *r[host+1:]) for r in rows]
        self.state.executemany(f'INSERT OR IGNORE INTO {"record" if table == "episodes" else "main"}."{table}"({", ".join(cols)}) VALUES({",".join("?"*len(cols))})', rows)
        if table == "history":   # a state job's reading is also its latest
            at = {c: i for i, c in enumerate(cols)}
            self.state.executemany(
                "INSERT OR REPLACE INTO latest(host, job, collected_at, expires_at, rows, extra, error, source) VALUES(?,?,?,?,?,?,'','')",
                [(self.host, r[at["job"]], r[at["at"]], r[at["at"]]+3600, r[at["rows"]], r[at["extra"]]) for r in rows])

    def feed(self, lo, hi):
        """Everything recorded in (lo, hi] into the scratch store, as if just written."""
        with self.state:
            for table, when in TABLES.items():
                self.copy(table, when, lo, hi)
            for jid, *row in self.src.execute("SELECT id, at, source, kind, episode, text, refs FROM journal WHERE at>? AND at<=? "
                                              "AND source!='librarian' ORDER BY id", (lo, hi)).fetchall():
                self.ids[jid] = self.state.execute("INSERT INTO record.journal(at, host, source, kind, episode, text, refs) "
                                                   "VALUES(?,?,?,?,?,?,?)", (row[0], self.host, *row[1:])).lastrowid
            for at, topic, source, payload in self.src.execute(
                    "SELECT at, topic, source, payload FROM events WHERE at>? AND at<=? ORDER BY id", (lo, hi)).fetchall():
                if made_by_mind(topic):
                    continue
                self.state.execute("INSERT INTO events(at, topic, source, payload) VALUES(?,?,?,?)",
                                   (at, topic, source, self.moved(topic, payload)))
                self.fed += 1

    def moved(self, topic, payload):
        """An event's payload with the journal row it names under its new id."""
        key = "id" if topic.startswith("journal.") else "journal"
        try:
            got = json.loads(payload or "null")
        except ValueError:
            return payload
        if isinstance(got, dict) and got.get(key) in self.ids:
            return json.dumps({**got, key: self.ids[got[key]]}, ensure_ascii=False)
        return payload

    def settle(self):
        super().settle()
        self.lib._norms(self.kdb, lambda: False)   # a new norm window once a UTC day, as dreaming does

    def run(self):
        self.feed(float("-inf"), self.t0-1e-6)
        self.clock.set(self.t0)
        self.settle()
        minutes = sorted({int(at//self.step) for (at,) in self.src.execute("SELECT at FROM events")})
        last = self.t0-1e-6
        for m in minutes:
            end = min((m+1)*self.step, self.t1)
            self.feed(last, end)
            self.clock.set(end)
            self.settle()
            last = end

    def nudges(self, wakes):
        """[(at, voice, topic)] the Nudger would send for these wakes (module doc)."""
        quiet, most, sent, free = lucy_initiative.quiet_seconds(), lucy_initiative.limit("nudges_per_hour"), [], {}
        took = {v: statistics.median([b-a for a, b in self.src.execute(
            "SELECT started, ended FROM episodes WHERE substr(id,1,?)=? AND ended IS NOT NULL", (len(f"lucy-claude|{k}|"), f"lucy-claude|{k}|"))]
            or [0]) for v, k in lucy_initiative.VOICES.items()}
        for w in wakes:
            for voice in w["voices"]:
                key = f"lucy-claude|{lucy_initiative.VOICES[voice]}|"
                turn = self.src.execute("SELECT 1 FROM episodes WHERE substr(id,1,?)=? AND started<=? AND (ended IS NULL OR ended>?) LIMIT 1",
                                        (len(key), key, w["at"], w["at"]-quiet)).fetchone()
                if not turn and w["at"] >= free.get(voice, 0) and sum(v == voice and at > w["at"]-3600 for at, v, _ in sent) < most:
                    sent.append((w["at"], voice, w["topic"]))
                    free[voice] = w["at"]+took[voice]+quiet
        return sent

    def score(self):
        import lucytop.core.config as lucy_config
        import lucytop.knowledge.signals as lucy_signals
        win = float(lucy_config.get("outcomes.window_seconds"))
        wakes = self.wakes(self.events())
        for at, voice, topic in self.nudges(wakes):
            self.clock.set(at)
            lucy_store.publish(self.state, "initiative.nudge", voice, {"voice": voice.capitalize(), "event": topic, "why": ""})
        end = self.t1+win+1
        share, nudges = lucy_signals._false_wakes(self.state, self.t0, end)
        handled, surprises = lucy_signals._handled(self.state, self.t0, end)
        hours = len({int(at//3600) for (at,) in self.src.execute("SELECT at FROM events")})
        have = {r[0] for r in self.src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        one = lambda sql: self.src.execute(sql, (self.t0, self.t1)).fetchone()[0]
        live = dict(zip(("false_nudge_share", "nudges"), lucy_signals._false_wakes(self.src, self.t0, end)))
        turns = one("SELECT COUNT(*) FROM journal WHERE source='lucy-claude' AND kind='reply' AND at>=? AND at<=?")
        calls = one("SELECT COUNT(*) FROM llm_calls WHERE outcome='ok' AND at>=? AND at<=?")
        useful = one("SELECT COUNT(*) FROM outcomes WHERE ok=1 AND COALESCE(label, '') NOT IN ('corrected', 'rejected', 'wrong') "
                     "AND at>=? AND at<=?") if "outcomes" in have else 0
        false = round((share or 0)*nudges)
        return {"events": self.fed, "hours_observed": hours, "wakes": len(wakes), "nudges": nudges, "false_nudges": false,
                "false_wakes_per_day": round(false/(hours/24), 3), "surprises": surprises, "handled_without_voice": handled,
                "model_runs_asked": len(self._runs()),
                "wake_streams": sorted({w["stream"] or w["topic"] for w in wakes}),
                "recorded": {**live, "voice_turns": turns, "background_calls": calls, "useful_outcomes": useful,
                             "turns_per_outcome": round((turns+calls)/useful, 2) if useful else None}}
