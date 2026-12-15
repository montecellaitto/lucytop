"""Surprise-gated perception (doc 51 mechanism 1, principles 1 and 8, §6 step 3; doc 47 §5.3 and §5.10): what is new
reaches attention and may wake a voice; what keeps happening fades. Pure arithmetic, no model, no I/O of its own.

Each stream of what happens on the machine has a running prediction from its own past: an exponentially weighted mean
and variance (rate `mind.surprise_rate`). The streams, discovered as they come (nothing is named in code):
- `changes:<job>`: the rows one collector reading changed (bus state.changed.<job>, a reading that changed nothing
  counts 0), seeded by the job's norm (knowledge/norms.py `per_reading`);
- `metric:<job>:<label>`: a metric's per-minute average (the collector's rollup), seeded by its norm's mean and p10-p90;
- `rate:<topic>`: events of a bus topic per RATE_SECONDS (not the mind's own topics nor what a voice publishes);
- `lines:<speaker>`: stream lines (the chat) per RATE_SECONDS; these reach attention only, never wake anyone.

Surprise is the departure from the prediction in the stream's own standard deviations,
z = |x - mean| / sqrt(var + floor^2 * max(|mean|, 1)) (`mind.surprise_floor`: a Poisson-like floor, so a stream that
never moved is not infinitely surprised by one row), so the threshold is measured from this owner's data. A stream
scores nothing until WARMUP readings (a norm prior counts as warm). The update is clipped at `mind.surprise_raise`
deviations, so one spike does not wreck the prediction.

Habituation: each stream keeps one habituated pattern (direction, reference departure, expected level h). A departure
of the same pattern (same direction, at most HABIT_SPAN times the reference) is felt as max(0, z - h), and h rises by
`mind.habituation_rate` of the gap: a repeated surprise fades. h fades back with half-life `mind.habituation_minutes`.
A change of pattern (the other direction, or a departure more than HABIT_SPAN times the reference) dishabituates: the
old level is dropped and the new departure is felt in full.

Forecasts (doc 51 mechanism 13), on the same prediction, not a second system:
- rhythm: the prediction for a reading is the stream's mean plus its hour-of-week offset (168 buckets, each an
  exponentially weighted mean, rate `mind.rhythm_rate`, of that hour's mean departure from the stream's mean, folded
  in when the hour ends and used once RHYTHM_MIN past visits made it), so a weekly cycle is expected, not surprising,
  while this hour's own anomaly is never learnt away as rhythm;
- trend: an exponentially weighted slope per second (rate `mind.trend_rate`) and its spread. A consistent trend (the
  slope at least one of its own sd) that at its pace crosses the surprise bound (prediction ± surprise_raise sd)
  within `mind.forecast_hours` is a forecast surprise before the event: felt surprise_raise · horizon / lead (at most
  FORECAST_MAX times), habituated like any other (its own pattern), raised and woken like any other, carrying its lead
  time ("disk at this trend crosses its bound in ~3 h"). One forecast is pending per stream until it is hit (the stream
  crosses the bound before the horizon ends: a hit with its lead time) or missed; outcomes() hands them out.

What it decides (the caller, the mind loop, acts on it): felt >= `mind.surprise_attend` reaches attention (an
activation boost, sigma = felt / raise as the gain's breakthrough, tasks.surprise_gain); felt >= `mind.surprise_raise`
on a machine stream is worth raising (an idea, and the bus mind.surprise with wake true, which Initiative's nudger
takes as its machine event). The tasks' novelty gate measures "outside the norm" on the same scale (outside())."""
import math
import time
from array import array
from collections import OrderedDict
from typing import NamedTuple

import lucytop.core.config as lucy_config

Z90 = 1.2815515655446004   # a normal's p90 in standard deviations: the p10-p90 band is mean ± Z90·sd
WARMUP = 5                 # readings before a stream's prediction is trusted (a norm prior counts as warm)
MAX_STREAMS = 4096         # streams kept, least recently seen dropped first
RATE_SECONDS = 60          # one bin of an event-rate stream
RATE_GAP_BINS = 10         # empty bins filled after a quiet gap, at most
HABIT_SPAN = 2.0           # a departure up to this many times the habituated one is the same pattern
WEEK_BUCKETS = 168         # hours of a week: one rhythm offset each
RHYTHM_MIN = 2             # readings an hour-of-week bucket needs before its offset counts
FORECAST_MAX = 4.0         # a forecast is felt at most this many times surprise_raise (a crossing very soon)
PINS = ("surprise_rate", "surprise_floor", "surprise_attend", "surprise_raise", "habituation_rate", "habituation_minutes",
        "rhythm_rate", "trend_rate", "forecast_hours")
# Topics the mind or a voice makes itself: never an event-rate stream (no loop from its own output). Stream lines are
# counted as lines:<speaker>, collector readings as changes:<job>.
OWN_TOPICS = ("mind.", "idea.", "initiative.", "librarian.", "dream.", "bus.", "selfmod.", "signals.", "chat.",
              "stream.", "journal.", "state.changed.")
OWN_SOURCES = ("lucy", "luke", "lucy-claude", "librarian", "ideas", "initiative", "mind")


def setting(name):
    return float(lucy_config.get("mind."+name))


def band(p10, p90):
    """(centre, sd) of a norm's p10-p90 band."""
    return (float(p10)+float(p90))/2, max(0.0, float(p90)-float(p10))/(2*Z90)


def outside(x, p10, p90, k=None):
    """True when x departs from the band's centre by more than k (default mind.surprise_attend) sd of the band: at
    k = Z90, exactly outside p10-p90 (the novelty gate's surprise, plan 46 T10a, on the measured scale)."""
    k = setting("surprise_attend") if k is None else float(k)
    mid, half = (float(p10)+float(p90))/2, abs(float(p90)-float(p10))/2
    return abs(float(x)-mid)*Z90 > k*half if half else float(x) != mid


def hour_of_week(at):
    """0..167: the local hour of the week of wall time at (Monday 00h is 0)."""
    t = time.localtime(float(at))
    return t.tm_wday*24+t.tm_hour


def kind(stream, value, expected, lead=None):
    """The kind of a surprise (doc 51 mechanism 12: what a habit answers): its stream, the direction of the departure,
    and whether it is a forecast, e.g. "changes:processes up"."""
    try:
        up = float(value) >= float(expected)
    except (TypeError, ValueError):
        up = True
    return f"{stream} {'up' if up else 'down'}{' forecast' if lead is not None else ''}"


def sigma(felt):
    """A felt surprise as 0..1 (felt / mind.surprise_raise, capped): the attention gain's breakthrough."""
    return min(1.0, max(0.0, float(felt)/max(1e-9, setting("surprise_raise"))))


class Surprise(NamedTuple):
    stream: str
    value: float
    expected: float
    z: float        # the departure in the stream's own sd
    felt: float     # after habituation
    wakes: bool     # a machine stream (may wake a voice), not a chat rate
    lead: float = None   # a forecast: seconds until the trend crosses the surprise bound (else None: a departure now)
    bound: float = None  # a forecast's bound

    @property
    def attended(self):
        return self.felt >= setting("surprise_attend")

    @property
    def raised(self):
        return self.wakes and self.felt >= setting("surprise_raise")


class _Stream:
    __slots__ = ("mean", "var", "n", "habit", "wakes", "off", "offn", "stage", "last", "slope", "svar", "sn", "fhabit",
                 "pending")

    def __init__(self, mean=0.0, var=0.0, n=0, wakes=True):
        self.mean, self.var, self.n, self.habit, self.wakes = float(mean), max(0.0, float(var)), int(n), None, wakes
        self.off, self.offn = None, None   # the rhythm: hour-of-week offsets and their visits (made on first use)
        self.stage = None   # this hour's departures (absolute hour, bucket, sum, count), folded in when the hour ends
        self.last, self.slope, self.svar, self.sn = None, 0.0, 0.0, 0   # the trend: last (x, at), slope/s, its spread
        self.fhabit, self.pending = None, None   # a forecast's habituation; the pending forecast (bound, sign, made, deadline)

    def offset(self, bucket):
        return self.off[bucket] if self.offn is not None and self.offn[bucket] >= RHYTHM_MIN else 0.0


class Perception:
    """Every stream's prediction and habituation (see the module doc); one per mind loop, on its thread."""

    def __init__(self):
        self.streams = OrderedDict()
        self.bin, self.counts = None, {}
        self.made, self.hits = [], []   # forecasts made and their outcomes since the last outcomes()

    def outcomes(self):
        """([(stream, made at, lead seconds, bound)] forecasts made, [(stream, made at, hit at)] hits) since the last
        call (the mind loop publishes them: mind.forecast, mind.forecast_hit; signals.forecast_hits reads those)."""
        made, hits, self.made, self.hits = self.made, self.hits, [], []
        return made, hits

    def known(self, key):
        return key in self.streams

    def prior(self, key, mean, sd=0.0, wakes=True):
        """Seed a new stream from a norm: trusted at once (WARMUP readings' worth). A known stream keeps its own."""
        if key not in self.streams:
            self._put(key, _Stream(mean, float(sd)**2, WARMUP, wakes))

    def _put(self, key, stream):
        self.streams[key] = stream
        while len(self.streams) > MAX_STREAMS:
            self.streams.popitem(last=False)
        return stream

    def observe(self, key, x, at, wakes=True):
        """One reading of a stream at wall time at: a Surprise once the stream is warm, else None. The prediction
        learns from it either way."""
        try:
            x = float(x)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(x):
            return None
        s = self.streams.get(key)
        if s is None:
            s = self._put(key, _Stream(x, 0.0, 0, wakes))
        else:
            self.streams.move_to_end(key)
        at = float(at)
        rate, floor, raise_ = setting("surprise_rate"), setting("surprise_floor"), setting("surprise_raise")
        self._resolve(key, s, x, at)
        bucket = hour_of_week(at)
        pred = s.mean+s.offset(bucket)
        if s.n < WARMUP:   # warming: learn fast (a running mean at first), score nothing
            a = max(rate, 1.0/(s.n+1))
            d = x-s.mean
            s.mean += a*d
            s.var = (1-a)*(s.var+a*d*d)
            s.n += 1
            self._learn(s, x, at, bucket, x-s.mean)
            return None
        sd = math.sqrt(s.var+floor*floor*max(abs(pred), 1.0))
        dev = x-pred
        z = abs(dev)/sd
        attend = setting("surprise_attend")
        felt = self._habituate(s, "habit", z, 1 if dev > 0 else -1, at) if z >= attend else z
        out = Surprise(key, x, pred, round(z, 4), round(felt, 4), s.wakes)
        d = max(-raise_*sd, min(raise_*sd, dev))   # clipped: a spike nudges the prediction, never wrecks it
        s.mean += rate*d
        s.var = (1-rate)*(s.var+rate*d*d)
        s.n += 1
        self._learn(s, x, at, bucket, x-s.mean)   # the rhythm learns the real departure (one hour's mean, folded later)
        if z < attend:   # nothing surprising now: is the trend heading for it?
            out = self._forecast(key, s, x, at, pred, sd) or out
        return out

    @staticmethod
    def _learn(s, x, at, bucket, departure):
        """The rhythm (this hour-of-week's offset from the mean) and the trend (slope per second) learn the reading."""
        hour = int(at//3600)
        if s.stage is not None and s.stage[0] != hour:   # an hour ended: its mean departure joins its bucket's rhythm
            if s.off is None:
                s.off, s.offn = array("d", [0.0])*WEEK_BUCKETS, array("d", [0.0])*WEEK_BUCKETS
            _, b, total, count = s.stage
            a = max(setting("rhythm_rate"), 1.0/(s.offn[b]+1))
            s.off[b] += a*(total/count-s.off[b])
            s.offn[b] += 1
            s.stage = None
        s.stage = (hour, bucket, departure, 1) if s.stage is None else (hour, bucket, s.stage[2]+departure, s.stage[3]+1)
        if s.last is not None and at > s.last[1]:
            t = setting("trend_rate")
            v = (x-s.last[0])/(at-s.last[1])
            if s.sn == 0:
                s.slope = v
            else:
                d = v-s.slope
                s.slope += t*d
                s.svar = (1-t)*(s.svar+t*d*d)
            s.sn += 1
        s.last = (x, at)

    def _forecast(self, key, s, x, at, pred, sd):
        """A forecast Surprise when a consistent trend crosses the surprise bound within mind.forecast_hours (and none
        is pending for this stream), else None."""
        if s.pending is not None or s.sn < WARMUP or not s.slope or abs(s.slope) < math.sqrt(s.svar):
            return None
        raise_, horizon = setting("surprise_raise"), setting("forecast_hours")*3600
        sign = 1 if s.slope > 0 else -1
        bound = pred+sign*raise_*sd
        lead = (bound-x)/s.slope
        if not 0 < lead <= horizon:
            return None
        z = raise_*min(FORECAST_MAX, horizon/lead)
        felt = self._habituate(s, "fhabit", z, sign, at)
        s.pending = (bound, sign, at, at+horizon)
        self.made.append((key, at, round(lead, 1), bound))
        return Surprise(key, x, pred, round(z, 4), round(felt, 4), s.wakes, round(lead, 1), bound)

    def _resolve(self, key, s, x, at):
        """The pending forecast's outcome: a hit when the reading crosses its bound before its deadline; past the
        deadline a miss (dropped)."""
        if s.pending is None:
            return
        bound, sign, made, deadline = s.pending
        if at > deadline:
            s.pending = None
        elif sign*(x-bound) >= 0:
            s.pending = None
            self.hits.append((key, made, at))

    @staticmethod
    def _habituate(s, slot, z, sign, at):
        """The felt surprise of departure z (direction sign) on stream s; updates its habituated pattern (slot habit
        for departures now, fhabit for forecasts)."""
        h, ref = 0.0, z
        habit = getattr(s, slot)
        if habit is not None:
            hsign, href, hlevel, hat = habit
            if hsign == sign and z <= HABIT_SPAN*href:   # the same pattern again: expected, faded by time
                half = max(1e-9, setting("habituation_minutes")*60)
                h, ref = hlevel*0.5**(max(0.0, float(at)-hat)/half), max(href, z)
            # else: a change of pattern dishabituates (the old level is dropped)
        felt = max(0.0, z-h)
        setattr(s, slot, (sign, ref, h+setting("habituation_rate")*(z-h), float(at)))
        return felt

    # -- event rates ------------------------------------------------------------------------------------------------
    def event(self, topic, source, at):
        """A bus event counted into its topic's rate (the mind's own topics and voices' acts excluded); returns the
        Surprises of the bins it closed."""
        topic = str(topic or "")
        if not topic or topic.startswith(OWN_TOPICS) or str(source or "").lower() in OWN_SOURCES:
            return self.roll(at)
        return self._count("rate:"+topic, at, True)

    def line(self, speaker, at):
        """A stream line of a speaker (the chat) counted into lines:<speaker>: attention only, never a wake."""
        return self._count(f"lines:{speaker}", at, False)

    def _count(self, key, at, wakes):
        out = self.roll(at)
        self.counts[key] = (self.counts.get(key, (0, wakes))[0]+1, wakes)
        return out

    def roll(self, at):
        """Close the bins before at's: every rate stream seen is observed (0 when it was quiet), at most
        RATE_GAP_BINS empty bins after a gap. Returns the Surprises."""
        try:
            b = int(float(at)//RATE_SECONDS)
        except (TypeError, ValueError, OverflowError):
            return []
        if self.bin is None:
            self.bin = b
        if b <= self.bin:
            return []
        out, keys = [], {k: v[1] for k, v in self.counts.items()}
        keys.update({k: s.wakes for k, s in self.streams.items() if k.startswith(("rate:", "lines:")) and k not in keys})
        for i in range(min(b-self.bin, RATE_GAP_BINS+1)):
            end = (self.bin+i+1)*RATE_SECONDS
            for key, wakes in keys.items():
                got = self.observe(key, self.counts.get(key, (0,))[0] if i == 0 else 0, end, wakes)
                if got is not None:
                    out.append(got)
        self.bin, self.counts = b, {}
        return out
