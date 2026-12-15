"""The machine-only test day (doc 51 §6 "It gets smarter on its own"; machine_day.yaml): events only, no chat. Lane 1A's
replay (harness.Replay: a scratch data folder, a fake clock, the librarian in process with the fake embedder, the mind
loop's cycle run synchronously) fed collector readings instead of lines: metric streams through the collector's own
Rollup, state jobs through lucy_store.write (history, changes, state.changed), the episodes' surprises on top, the
acts that answered them (an approved tool Decision and the voice's act line), and the owner's Decisions. Each step,
the librarian's norms step (a new norm window once a UTC day) and the mind loop run as they would.

Scored, never asserted (score()):
- wakes: every bus event an idle voice's Nudger would act on (initiative.Nudger.wanted at a level above 0), whatever
  the wake rule becomes; a wake inside a real episode's window belongs to it, any other is a false wake;
- missed wakes: real episodes expecting a wake with none in their window;
- habits firing correctly: episodes expecting a habit with a chain run (tasks chain:*) or a habit event and no wake;
- forecast hits: trend episodes with a forecast event (score.forecast.topics) about the volume filling up (its
  payload's full) naming the stream at least score.forecast.lead_minutes before the threshold was crossed, with the
  lead time; one wake between that forecast and the crossing belongs to it, a second is false;
- handled without a voice: the share of real surprises with an act in their window and no wake;
- perceived (per episode, a diagnostic): surprise events (score.surprise_topics) in its window;
- llm_calls: model calls over the whole day (doc 51: must not rise)."""
import fnmatch
import hashlib
import json
import math
import re
import time
from pathlib import Path

import lucytop.plane.actions as lucy_actions
import lucytop.plane.collector as lucy_collector
import lucytop.plane.initiative as lucy_initiative
import lucytop.plane.store as lucy_store
import lucytop.ui.services as lucy_services

from tests.knowledge.replay import harness

DAY = Path(__file__).with_name("machine_day.yaml")
VOICES = harness.VOICES


def launchctl(argv):
    """The day's machine's launchd (ui/services.py _run's stand-in): every agent the day names runs; a kickstart is
    done. The real launchctl never changes a service in a test."""
    import types
    return types.SimpleNamespace(returncode=0, stdout="\tstate = running\n\tpid = 2210\n", stderr="", timed_out=False)


def load(path=DAY):
    return harness.load(path)


def _unit(*key):
    """A fixed pseudo-random number in [0, 1) for key: the jitter, the noise pick (deterministic across runs)."""
    return int(hashlib.sha256(json.dumps(key).encode()).hexdigest()[:8], 16)/2**32


def _poisson(u, mean):
    """The Poisson(mean) count at quantile u (deterministic for a fixed u)."""
    k, p = 0, math.exp(-mean)
    total = p
    while total < u and k < 10*mean+10:
        k += 1
        p *= mean/k
        total += p
    return k


class MachineDay(harness.Replay):
    def __init__(self, data, clock, embedder):
        super().__init__(data, clock, embedder)
        self.host = lucy_store.local_host()
        self.rollup = lucy_collector.Rollup()
        self.nudged = False   # the wakes published as initiative.nudge (_smarter, once)
        self.learned = {}     # episode id -> its jobs' predicts edges as each occurrence ends (mechanism 2, _learned)
        self.t0, self.t1 = self.at(data["start"]), self.at(data["end"])
        self.step = int(data.get("every_minutes") or 60)*60
        self.streams = {s["job"]: s for s in data["streams"]}
        self.episodes = []
        for e in data.get("episodes") or ():
            e = dict(e)
            if e.get("trend"):
                s = self.streams[e["job"]]
                e["at"] = self.crossing(s)
                e["label"] = s["label"]
            else:
                e["jobs"] = e["job"] if isinstance(e.get("job"), list) else [e["job"]] if e.get("job") else []
                e["at"] = self.at(e["at"])
                e["until"] = self.at(e["until"]) if e.get("until") else e["at"]
                act = e.get("act")
                if act:   # an act that answered it well ends the episode at its next reading
                    e["act_at"] = e["at"]+int(act.get("minutes") or 10)*60
                    if act.get("ok", True):
                        e["until"] = min(e["until"], e["act_at"]+300)
            self.episodes.append(e)
        self.owner = [dict(o, at=self.at(o["at"])) for o in data.get("owner") or ()]

    def at(self, when):
        return harness.stamp(self.day0, when)

    def crossing(self, s):
        """When a trend stream's value (without jitter) reaches its threshold."""
        tr = s["trend"]
        return self.t0+(float(tr["threshold"])-float(s["base"]))/float(tr["per_day"])*86400

    # -- readings -------------------------------------------------------------------------------------------------------
    def metric(self, s, t, label=""):
        """A stream's level at t (base, weekday rhythm, trend, an episode's load on it, jitter fixed per row and
        minute)."""
        lt = time.localtime(t)
        v = float(s["base"])+sum(float((e.get("load") or {}).get(s["job"]) or 0) for e in self.episodes
                                  if e.get("load") and e["at"] <= t < e["until"])
        r = s.get("rhythm")
        if r and lt.tm_wday in r.get("weekdays", range(7)) and lt.tm_hour in r["hours"]:
            v += float(r["peak"])
        if s.get("trend"):
            v += float(s["trend"]["per_day"])*(t-self.t0)/86400
        return v+float(s.get("jitter") or 0)*(2*_unit(s["job"], label, int(t))-1)

    def programs(self, s, t):
        """A process list's rows as workloads writes them ("Program <pid>": path): `count` long-running ones, and
        per minute a Poisson number (mean churn, drawn by a fixed hash) of short-lived ones living life_minutes."""
        p, m = s["programs"], int(t//60)
        rows = {f"Program {100+i}": f"/usr/libexec/agent{i}" for i in range(int(p["count"]))}
        for k in range(m-int(p["life_minutes"])+1, m+1):
            for j in range(_poisson(_unit(s["job"], "churn", k), float(p["churn"]))):
                rows[f"Program {50000+k % 10000*10+j}"] = "/usr/bin/helper"
        return rows

    def rows(self, s, t):
        rows = {label: self.fill(s, label, value, t) for label, value in s.get("rows") or ()}
        if s.get("programs"):
            rows.update(self.programs(s, t))
        noise = s.get("noise")
        if noise:
            k = int((t-self.t0)//(int(noise.get("every_minutes") or 60)*60))
            label = noise["labels"][k % len(noise["labels"])]
            rows[label] = noise["values"][int(_unit(s["job"], k)*len(noise["values"]))]
        for e in self.episodes:
            if s["job"] in e.get("jobs", ()) and e["at"] <= t < e["until"]:
                pick = lambda got: got.get(s["job"]) or () if isinstance(got, dict) else got or ()   # per job, or all
                for label in pick(e.get("drop")):
                    rows.pop(label, None)
                rows.update({label: value for label, value in pick(e.get("add"))})
        if s.get("programs") and "Processes" in rows:
            rows["Processes"] = str(sum(1 for k in rows if k.startswith("Program ")))
        return [[re.sub(r"#\d+$", "", label), value] for label, value in rows.items()]   # a repeated label as written

    def fill(self, s, label, value, t):
        """A row's value; {level} is the stream's level at t (a number), {percent} df's whole-number capacity of it
        (rounded up, a number), and {used}, {free}, {size}, {system} its GiB (size_gib, system_gib) in a text."""
        if "base" not in s or not isinstance(value, str) or "{" not in value:
            return value
        if value == "{level}":   # a gauge of its own (a core): its own jitter
            return round(self.metric(s, t, label), 2)
        level = self.metric(s, t)   # one level the row's values derive from (volumes of one container: one free space)
        if value == "{percent}":
            return float(math.ceil(level))
        size, system = float(s.get("size_gib") or 0), float(s.get("system_gib") or 0)
        return value.format(level=level, used=size*level/100-system, free=size*(1-level/100), size=size, system=system)

    def read(self, job, t):
        """One reading of a stream at t, written as the collector writes it: a metric job its latest (and, rolled,
        the per-minute rollup into metrics), a state job its reading (history, changes, state.changed)."""
        s = self.streams[job]
        self.clock.set(t)
        rows, every = self.rows(s, t), float(s.get("every_seconds") or self.step)
        if s["kind"] == "metric":
            lucy_store.write(self.state, self.host, job, rows, every, kind="metric")
            if s.get("rolled"):
                self.rollup.add(job, rows, t)
                self.rollup.flush(self.state, self.host, t+61)
        else:
            lucy_store.write(self.state, self.host, job, rows, every, kind="state")

    # -- acts and the owner ---------------------------------------------------------------------------------------------
    def act(self, e, t):
        import lucytop.knowledge.monologue as lucy_monologue
        a, db = e["act"], self.state
        self.clock.set(t)
        if a["tool"] == "service_control":   # filed as ui/services.py propose files a voice's request on your own agent:
            s = self.args(a)                   # kind service, the request itself, from the voice's journal source
            aid = lucy_actions.propose(db, "service", f"{s['action']} {s['label']} ({s['domain']})", "spends",
                                       lucy_services.SOURCES["lucy"], {**s, "expected": "running"})
        elif a.get("decision"):   # the voice's tool call waits on the owner, who approves it; then it runs
            aid = lucy_actions.propose(db, a["decision"], f"{a['tool']}: {a['what']}", "safe", a["voice"],
                                       {"tool": a["tool"], "args": self.args(a)})
        if a.get("decision") or a["tool"] == "service_control":
            lucy_actions.approve(db, aid, "control")
            if lucy_actions.start(db, aid):
                lucy_actions.finish(db, aid, bool(a.get("ok", True)))
        lucy_monologue.act(a["voice"], a["tool"], a["what"], a.get("ok", True), db=db, now=t)

    @staticmethod
    def args(a):
        """The act's arguments as a real tool Decision carries them (a mapping): service_control's own parameters from
        "<action> <label>" (one of your own agents: gui/<uid>), else {"what": the act's text}."""
        if a["tool"] == "service_control":
            action, _, label = str(a["what"]).partition(" ")
            return {"label": label, "domain": lucy_services.user_domain(), "action": action}
        return {"what": a["what"]}

    def decide(self, o):
        self.clock.set(o["at"])
        for a in lucy_actions.listing(self.state, ("proposed",), o["kind"]):
            try:
                lucy_actions.decide(self.state, a.id, o["verb"], "control")
            except ValueError:
                pass

    def settle(self):
        super().settle()
        self.chains()
        if self.server is not None:   # the librarian's dreaming norms step (a new window once a UTC day)
            self.lib._norms(self.kdb, lambda: False)
            outcomes = getattr(self.lib, "outcomes", None)   # doc 51 mechanism 11, when present
            if outcomes is not None:
                outcomes(self.kdb)

    def _open_episodes(self, events, wakes, win):
        """The per-kind wake gate's evidence (DP ruling (b)): the longest open episode per day (kind, start, end, what
        closed it: normal, learned or unknown) and every raise an open episode held back (Loop.held): inside a scripted
        episode's window with no wake of its own (with how a voice could still know: another kind's wake in the window,
        a later raise of its kind before the episode ended), or outside every episode (a departure nobody scripted)."""
        fmt = lambda t: time.strftime("%a %H:%M", time.localtime(t)) if t else None
        raised = [(ev["at"], (ev["payload"] or {}).get("kind")) for ev in events
                  if ev["topic"] == "mind.surprise" and (ev["payload"] or {}).get("episode")]
        ends = [(ev["at"], (ev["payload"] or {})) for ev in events if ev["topic"] == "mind.episode"]
        spans = []
        for at, kind in raised:
            end = next(((t, p) for t, p in ends if p.get("kind") == kind and t > at), None)
            spans.append((kind, at, end[0] if end else None, (end[1].get("by") if end else "still open")))
        longest = {}
        for kind, lo, hi, by in spans:
            day = time.strftime("%a", time.localtime(lo))
            length = (hi or self.t1)-lo
            if length > longest.get(day, (None, -1))[1]:
                longest[day] = ({"kind": kind, "start": fmt(lo), "end": fmt(hi), "closed_by": by, "hours": round(length/3600, 2)}, length)
        held = list(getattr(self.loop, "held", ()))
        inside, outside = [], {}
        for e in self.episodes:
            if e.get("trend"):
                continue
            lo, hi = e["at"], e["at"]+win
            got = [h for h in held if lo <= h[0] <= hi and str(h[1]).split(":")[1].split(" ")[0] in (e.get("jobs") or ())]
            if not got or any(lo <= w["at"] <= hi for w in wakes if w["topic"] == "mind.surprise" and
                              any(ev["at"] == w["at"] and (ev["payload"] or {}).get("kind") == got[0][1] for ev in events)):
                continue
            kind = got[0][1]
            later = [ev["at"] for ev in events if ev["topic"] == "mind.surprise" and (ev["payload"] or {}).get("kind") == kind
                     and hi < ev["at"] <= e.get("until", hi)]
            inside.append({"episode": e["id"], "class": e["class"], "kind": kind, "held_at": fmt(got[0][0]),
                           "other_kind_wake": any(lo <= w["at"] <= hi for w in wakes), "later_raise": fmt(later[0]) if later else None})
        for at, kind, stream, dep in held:
            if not any(e["at"] <= at <= e["at"]+win for e in self.episodes if not e.get("trend")):
                outside.setdefault((kind, fmt(at - at % 3600)), dep)
        return {"longest": {d: v for d, (v, _) in longest.items()}, "held_in_episodes": inside,
                "held_elsewhere": [{"kind": k, "hour": h, "departure": d} for (k, h), d in sorted(outside.items())][:40]}

    def _learned(self, at):
        """Doc 51 mechanism 2's evidence: as each repeated episode (an id with a letter, P1a..) ends, the open predicts
        edges into or out of its jobs' nodes: [src, dst, weight now, recall push (recall_gain · spread_factor · weight),
        push at least mind.spread_min]. The mind db lives in the run's scratch folder; this keeps it in the score."""
        import lucytop.core.config as lucy_config
        import lucytop.knowledge.mind as lucy_mind
        mind = getattr(self.loop, "mind", None)
        if mind is None:
            return
        gain = float(lucy_config.get("mind.recall_gain"))*float(lucy_config.get("mind.spread_factor"))
        least = float(lucy_config.get("mind.spread_min"))
        for e in self.episodes:
            if e.get("until") != at or e["id"] in self.learned or not re.fullmatch(r"[A-Z]\d+[a-z]", e["id"]):
                continue
            nodes = [lucy_mind.mask(f"job:{j}") for j in e.get("jobs") or ()]
            marks = ",".join("?"*len(nodes))
            rows = mind.db.execute(f"SELECT src, dst, weight, seen FROM edges WHERE kind='predicts' AND valid_to IS NULL AND "
                                   f"(src IN ({marks}) OR dst IN ({marks})) ORDER BY weight DESC LIMIT 12",
                                   (*nodes, *nodes)).fetchall()
            self.learned[e["id"]] = [[src, dst, round(w := lucy_mind.edge_decay(wt, seen, at), 4), round(gain*w, 4),
                                      gain*w >= least] for src, dst, wt, seen in rows]

    def chains(self):
        """The task runner's part (it is not running here): each queued chain run (an approved habit's, mechanism 12)
        runs once, as the runner would, its steps answered by the day's machine (a tool's dispatch: done; a service
        restart: machine.launchctl), so its outcome is recorded as in production."""
        import lucytop.llm.chains as lucy_chains
        import lucytop.llm.tools as lucy_tools
        for rid, name in self.state.execute("SELECT id, name FROM tasks WHERE state='queued' AND name LIKE 'chain:%'").fetchall():
            real = lucy_tools.dispatch
            lucy_tools.dispatch = lambda tool, args, role=None: f"OK: {tool} done"
            try:
                lucy_chains.run(lucy_chains.approved(self.state, name.removeprefix("chain:")), {}, rid, db=self.state)
            except Exception:
                pass
            finally:
                lucy_tools.dispatch = real
            with self.state:
                self.state.execute("UPDATE tasks SET state='done' WHERE id=?", (rid,))

    # -- the day --------------------------------------------------------------------------------------------------------
    def timeline(self):
        """[(at, order, what, arg)] of everything the day does, in time order."""
        out = []
        t = self.t0
        while t <= self.t1:
            out += [(t, 1, "read", job) for job in self.streams]
            t += self.step
        for e in self.episodes:
            if e.get("trend"):
                continue
            out += [(at, 1, "read", job) for at in (e["at"], e["until"]) if (at-self.t0) % self.step for job in e["jobs"]]
            if e.get("act_at"):
                out.append((e["act_at"], 0, "act", e))
        out += [(o["at"], 0, "decide", o) for o in self.owner]
        return sorted(out, key=lambda r: (r[0], r[1], r[2], str(r[3])[:40]))

    def run(self):
        last = None
        for at, _, what, arg in self.timeline():
            if last is not None and at != last:
                self.clock.set(last)
                self.settle()
            if what == "read":
                self.read(arg, at)
                self._learned(at)
            elif what == "act":
                self.act(arg, at)
            else:
                self.decide(arg)
            last = at
        self.clock.set(last)
        self.settle()

    # -- the score ------------------------------------------------------------------------------------------------------
    def events(self):
        rows = self.state.execute("SELECT id, at, topic, source, payload FROM events ORDER BY id").fetchall()
        return [{"id": r[0], "at": r[1], "topic": r[2], "source": r[3], "payload": json.loads(r[4] or "null")} for r in rows]

    def wakes(self, events):
        nudgers = [lucy_initiative.Nudger(v) for v in VOICES if lucy_initiative.level(v, self.state) > 0]
        out = []
        for e in events:
            who = [n.voice for n in nudgers if n.wanted(e)]
            if who:
                out.append({"at": e["at"], "topic": e["topic"], "voices": who,
                            "stream": str((e.get("payload") or {}).get("stream") or "")})
        return out

    def _has_outcomes(self):
        return bool(self.state.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='outcomes'").fetchone())

    def _outcomes(self):
        """{kind: n, labelled: n, with readings: n} of the outcomes the day recorded (mechanism 11), when present."""
        try:
            rows = self.state.execute("SELECT kind, label, jobs FROM outcomes").fetchall()
        except Exception:
            return None
        out = {}
        for kind, label, jobs in rows:
            out[kind] = out.get(kind, 0)+1
            out["labelled"] = out.get("labelled", 0)+bool(label)
            out["with readings"] = out.get("with readings", 0)+(jobs not in (None, "[]"))
        return out

    def _smarter(self, start, wakes):
        """Doc 51 mechanism 14's read-only signals over the scored days as {name: [value, n]} and per day {name:
        [[day, value, n]]}, when present. Initiative is not running here: each wake it would have acted on is first
        published as its initiative.nudge (once), as Initiative publishes it, so the signals read what production has."""
        import lucytop.knowledge.signals as lucy_signals
        growth = getattr(lucy_signals, "_GROWTH", None)
        if growth is None:
            return None
        if not self.nudged:
            self.nudged = True
            for w in sorted(wakes, key=lambda x: x["at"]):
                self.clock.set(w["at"])
                for voice in w["voices"]:
                    lucy_store.publish(self.state, "initiative.nudge", voice, {"voice": voice.capitalize(),
                                                                                "event": w["topic"], "why": ""})
            self.clock.set(self.t1+self.step)
        end = self.t1+self.step
        days = [(d, min(d+86400, end)) for d in range(int(self.t0), int(end), 86400)]
        return {"all": {n: list(fn(self.state, start, end)) for n, fn in growth.items()},
                "days": {n: [[time.strftime("%a", time.localtime(lo)), *fn(self.state, lo, hi)] for lo, hi in days]
                         for n, fn in growth.items()}}

    def score(self):
        sc = self.data.get("score") or {}
        start, win = self.at(sc.get("from")) or self.t0, int(sc.get("window_minutes") or 60)*60
        events = self.events()
        wakes = [w for w in self.wakes(events) if w["at"] >= start]
        fc = sc.get("forecast") or {}
        f_topics, lead = fc.get("topics") or [], float(fc.get("lead_minutes") or 60)*60
        h_topics, s_topics = sc.get("habit_topics") or [], sc.get("surprise_topics") or []
        match = lambda topic, pats: any(fnmatch.fnmatchcase(topic, str(p)) for p in pats)
        chains = self.state.execute("SELECT name, created FROM tasks WHERE name LIKE 'chain:%'").fetchall()
        voiced = set(VOICES)
        acts = self.state.execute("SELECT source, decided_at FROM actions WHERE state IN ('done','running') AND decided_at IS NOT NULL").fetchall()
        rows, false, used, trended = [], [], set(), []
        for e in self.episodes:
            lo, hi = e["at"], e["at"]+win
            row = {"id": e["id"], "class": e["class"], "expect": e["expect"], "what": e["what"],
                   "at": time.strftime("%a %H:%M", time.localtime(e["at"]))}
            if e["at"] < start:
                rows.append({**row, "scored": False})
                continue
            if e.get("trend"):
                need = (e["job"], e.get("label") or "")
                hits = [ev for ev in events if match(ev["topic"], f_topics) and ev["at"] <= e["at"]-lead and
                        (ev["payload"] or {}).get("full") and any(n and n in json.dumps(ev["payload"]) for n in need)]
                row.update(forecast=bool(hits), lead_minutes=round((e["at"]-hits[0]["at"])/60) if hits else None)
                trended.append((row, hits[0]["at"] if hits else None, e["at"]))
                rows.append(row)
                continue
            w = [x for x in wakes if lo <= x["at"] <= hi]
            if e["class"] == "real":
                used |= {id(x) for x in w}
            habit = [c for c in chains if lo <= (c[1] or 0) <= hi] + \
                [ev for ev in events if lo <= ev["at"] <= hi and match(ev["topic"], h_topics)]
            unvoiced = habit or [a for a in acts if lo <= (a[1] or 0) <= hi and str(a[0]).partition(":")[0] not in voiced]
            row.update(perceived=sum(1 for ev in events if lo <= ev["at"] <= hi and match(ev["topic"], s_topics)),
                       wakes=len(w), wake_topics=sorted({x["topic"] for x in w}), habit=bool(habit),
                       habit_ok=bool(self.state.execute(   # the habit's run went well (its outcome, mechanism 11)
                           "SELECT 1 FROM outcomes WHERE kind='chain' AND ok=1 AND at>=? AND at<=? LIMIT 1", (lo, hi)).fetchone())
                       if habit and self._has_outcomes() else False,
                       handled_without_voice=bool(unvoiced) and not w)
            rows.append(row)
        for row, lo, hi in trended:   # after the episodes': one wake of its own between forecast and crossing
            w = [x for x in wakes if lo is not None and lo <= x["at"] <= hi and id(x) not in used][:1]
            used |= {id(x) for x in w}
            row["wakes"] = len(w)
        for x in wakes:
            if id(x) not in used:
                cause = next((e["id"] for e in self.episodes if e["class"] == "noise" and not e.get("trend") and
                              e["at"] <= x["at"] <= e["at"]+win), "background")
                false.append({**x, "cause": cause, "at": time.strftime("%a %H:%M", time.localtime(x["at"]))})
        real = [r for r in rows if r.get("scored", True) and r["class"] == "real" and r["expect"] in ("wake", "habit")]
        want = [r for r in real if r["expect"] == "wake"]
        habits = [r for r in real if r["expect"] == "habit"]
        trends = [r for r in rows if r.get("scored", True) and r["expect"] == "forecast"]
        calls = self._llm_calls()
        return {
            "false_wakes": len(false),
            # caught (DP): a voice woke, or an approved habit ran on it and its outcome was good (a failed habit run is a
            # miss unless a voice woke); the voice-only count kept beside it
            "missed_wakes": sum(1 for r in want if not (r["wakes"] or r["habit_ok"])), "wakes_expected": len(want),
            "caught_by_voice": sum(1 for r in want if r["wakes"]),
            "caught_by_habit": sum(1 for r in want if r["habit_ok"] and not r["wakes"]),
            "missed_voice_only": sum(1 for r in want if not r["wakes"]),
            "habits_correct": sum(1 for r in habits if r["habit_ok"] and not r["wakes"]), "habits_expected": len(habits),
            "wake_streams": dict(sorted(__import__("collections").Counter(
                x["stream"].split(":")[0] or x["topic"] for x in wakes).items())),
            "gone_wakes": [[time.strftime("%a %H:%M", time.localtime(x["at"])), x["stream"]] for x in wakes
                           if x["stream"].startswith("gone:")],
            "forecast_hits": sum(1 for r in trends if r["forecast"]), "forecasts_expected": len(trends),
            "forecast_lead_minutes": [r["lead_minutes"] for r in trends if r["forecast"]],
            "handled_without_voice": round(sum(r["handled_without_voice"] for r in real)/len(real), 3) if real else None,
            "surprises": len(real), "wakes": len(wakes), "llm_calls": calls,
            "smarter": self._smarter(start, self.wakes(events)),
            "learned": self.learned,
            "episodes_open": self._open_episodes(events, wakes, win),
            "episodes": rows, "false": false,
            "seen": {"topics": dict(sorted(__import__("collections").Counter(
                         e["topic"].rsplit(".", 1)[0] if e["topic"].startswith("state.changed.") else e["topic"]
                         for e in events if e["at"] >= start).items())),
                     "norms": self.kdb.execute("SELECT COUNT(*) FROM docs WHERE kind='norm'").fetchone()[0],
                     "changes": self.state.execute("SELECT COUNT(*) FROM changes").fetchone()[0],
                     "metrics": self.state.execute("SELECT COUNT(*) FROM metrics").fetchone()[0],
                     "outcomes": self._outcomes()},
        }


def text(report):
    out = [f"machine day: false wakes {report['false_wakes']}; missed wakes {report['missed_wakes']}/{report['wakes_expected']}; "
           f"habits {report['habits_correct']}/{report['habits_expected']}; forecasts {report['forecast_hits']}/"
           f"{report['forecasts_expected']} (lead {report['forecast_lead_minutes']} min); handled without a voice "
           f"{report['handled_without_voice']} of {report['surprises']} surprises; wakes {report['wakes']}; "
           f"llm_calls {report['llm_calls']}"]
    for r in report["episodes"]:
        extra = {k: r[k] for k in ("perceived", "wakes", "wake_topics", "habit", "handled_without_voice", "forecast", "lead_minutes",
                                   "scored") if k in r}
        out.append(f"  {r['id']:3} {r['at']} {r['class']:5} {r['expect']:8} {extra}  {r['what'][:60]}")
    out.append(f"  getting smarter (value, n): {report.get('smarter')}")
    out.append(f"  seen: {report['seen']}")
    for f in report["false"]:
        out.append(f"  false wake {f['at']} {f['topic']} {f['voices']} ({f['cause']})")
    return "\n".join(out)
