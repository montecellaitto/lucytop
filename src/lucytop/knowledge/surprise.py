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
  FORECAST_MAX times), habituated like any other (its own pattern), raised for attention only (doc 51: a trend forecast never wakes; only the
  full-disk forecast does), carrying its lead
  time ("disk at this trend crosses its bound in ~3 h"). One forecast is pending per stream until it is hit (the stream
  crosses the bound before the horizon ends: a hit with its lead time) or missed; outcomes() hands them out.

What it decides (the caller, the mind loop, acts on it): felt >= `mind.surprise_attend` reaches attention (an
activation boost, sigma = felt / raise as the gain's breakthrough, tasks.surprise_gain); felt >= `mind.surprise_raise`
on a machine stream is worth raising (an idea, and the bus mind.surprise with wake true, which Initiative's nudger
takes as its machine event). The tasks' novelty gate measures "outside the norm" on the same scale (outside())."""
import math
import re
import time
from array import array
from collections import OrderedDict, deque
from typing import NamedTuple

import lucytop.core.config as lucy_config
import lucytop.storage.message as lucy_message

Z90 = 1.2815515655446004   # a normal's p90 in standard deviations: the p10-p90 band is mean ± Z90·sd
WARMUP = 5                 # readings before a stream's prediction is trusted (a norm prior counts as warm)
MAX_STREAMS = 4096         # streams kept, least recently seen dropped first
RATE_SECONDS = 60          # one bin of an event-rate stream
RATE_GAP_BINS = 10         # empty bins filled after a quiet gap, at most
HABIT_SPAN = 2.0           # a departure up to this many times the habituated one is the same pattern
WEEK_BUCKETS = 168         # hours of a week: one rhythm offset each
RHYTHM_MIN = 2             # readings an hour-of-week bucket needs before its offset counts
Z_MAX = 100.0              # a rare-event stream that never moved, moving: as surprising as this (never infinite)
FULL_WINDOW = 24           # hourly means a full forecast's trend is fitted over: a day, so the daily cycle of use averages out
FULL_POINTS = 6            # the fewest hourly means it is fitted from: df's whole-number percent steps one point in hours,
                           # so fewer give a slope of 0 or a step's (a guess); six hours of a filling volume show steps
LEVEL_SECONDS = 3600       # a level stream's surprise_rate is per this much time (the rhythm's bucket), not per reading
MAX_SPACES = 64            # storage-space streams kept across a restart (mind meta), the newest
FORECAST_MAX = 4.0         # a forecast is felt at most this many times surprise_raise (a crossing very soon)
PINS = ("surprise_rate", "surprise_floor", "surprise_attend", "surprise_raise", "habituation_rate", "habituation_minutes",
        "rhythm_rate", "trend_rate", "forecast_hours")
# Topics the mind or a voice makes itself: never an event-rate stream (no loop from its own output). Stream lines are
# counted as lines:<speaker>, collector readings as changes:<job>.
OWN_TOPICS = ("mind.", "idea.", "initiative.", "librarian.", "dream.", "bus.", "selfmod.", "signals.", "chat.",
              "stream.", "journal.", "state.changed.", *lucy_message.QUIET)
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


def storage(label, value):
    """A storage-space reading and its real limit, found in a row: (free amount, 0) when a " · " field of its value
    reads "<number> free" (a volume's free space, the finer signal), else (percent, 100) when its label says used and
    its value is a percent (0-100); None for any other row."""
    text = str(value)
    for field in text.split(" · "):
        got = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*free\b.*", field)
        if got:
            return float(got[1]), 0.0
    try:
        x = float(text)
    except ValueError:
        return None
    return (x, 100.0) if "used" in re.findall(r"[a-z]+", str(label).lower()) and 0 <= x <= 100 else None


def kind(stream, value, expected, lead=None, full=False, bound=None):
    """The kind of a surprise (doc 51 mechanism 12: what a habit answers): its stream, the direction of the departure
    (a full forecast's: toward its limit, bound), and whether it is a forecast (or a full forecast, against the real
    limit), e.g. "changes:processes up"."""
    try:
        up = float(bound) > float(value) if full and bound is not None else float(value) >= float(expected)
    except (TypeError, ValueError):
        up = True
    if stream.startswith("metric:"):   # a job's gauges move together (a CPU's cores): one kind for the job
        stream = ":".join(stream.split(":")[:2])
    return f"{stream} {'up' if up else 'down'}{' full' if full else ' forecast' if lead is not None else ''}"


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
    full: bool = False   # a forecast against a storage-space stream's real limit (mind.full_days): it wakes

    @property
    def attended(self):
        return self.felt >= setting("surprise_attend")

    @property
    def raised(self):
        return self.wakes and self.felt >= setting("surprise_raise")


class _Stream:
    __slots__ = ("mean", "var", "n", "habit", "wakes", "off", "offn", "offv", "stage", "last", "slope", "svar", "sn",
                 "fhabit", "pending", "norm", "rare", "rhythmic", "limit", "fpend", "hours", "dvar")

    def __init__(self, mean=0.0, var=0.0, n=0, wakes=True):
        self.mean, self.var, self.n, self.habit, self.wakes = float(mean), max(0.0, float(var)), int(n), None, wakes
        self.off, self.offn, self.offv = None, None, None   # the rhythm: per bucket (hour of week, then hour of day) the
        # mean departure, its visits and its spread (made on first use)
        self.norm, self.rare = None, False   # the norm's band (centre, sd) when known; a rare-event count (gone:<job>)
        self.rhythmic = True   # a level with a daily and weekly rhythm (a metric); a count of events has none
        self.limit, self.fpend = None, None   # a storage-space stream's real limit; its pending full forecast (sign, made, deadline)
        self.hours = None   # its hourly means [[hour, sum, count]], the last FULL_WINDOW (made on first use)
        self.dvar = 0.0     # a level's spread from one reading to the next (the recent level's prediction, _recent)
        self.stage = None   # this hour's departures (absolute hour, bucket, sum, count), folded in when the hour ends
        self.last, self.slope, self.svar, self.sn = None, 0.0, 0.0, 0   # the trend: last (x, at), slope/s, its spread
        self.fhabit, self.pending = None, None   # a forecast's habituation; the pending forecast (bound, sign, made, deadline)

    def rhythm(self, bucket):
        """(offset, variance) the rhythm expects at an hour-of-week bucket. Each level (hour of week; hour of day, which
        sees every day so learns 7x faster) gives its mean departure shrunk by its visits n/(n+1) and its spread plus
        the unshrunk part's uncertainty off^2/(n+1); the hour-of-week level is weighted by its visits (full from
        RHYTHM_MIN), the hour-of-day level has the rest. A young rhythm expects its peak loosely, never not at all."""
        if self.off is None:
            return 0.0, 0.0
        def level(b):
            n = self.offn[b]
            return (self.off[b]*n/(n+1), self.offv[b]+self.off[b]**2/(n+1)) if n > 0 else (0.0, 0.0)
        (ow, uw), (od, ud) = level(bucket), level(WEEK_BUCKETS+bucket % 24)
        w = min(1.0, self.offn[bucket]/RHYTHM_MIN)
        return w*ow+(1-w)*od, w*uw+(1-w)*ud


class Perception:
    """Every stream's prediction and habituation (see the module doc); one per mind loop, on its thread."""

    def __init__(self):
        self.streams = OrderedDict()
        self.bin, self.counts = None, {}
        self.made, self.hits = [], []   # forecasts made and their outcomes since the last outcomes()

    def outcomes(self):
        """([(stream, made at, lead seconds, bound, full)] forecasts made, [(stream, made at, hit at)] hits) since the last
        call (the mind loop publishes them: mind.forecast, mind.forecast_hit; signals.forecast_hits reads those)."""
        made, hits, self.made, self.hits = self.made, self.hits, [], []
        return made, hits

    def known(self, key):
        return key in self.streams

    def dishabituate(self, key):
        """Drop a stream's habituated pattern: its next departure is felt in full (gone:<job>: each thing that went is its
        own episode, so another label going is never expected from the last one)."""
        if key in self.streams:
            self.streams[key].habit = None

    def norm(self, key, mid, sd):
        """The stream's norm band (centre, sd; knowledge/norms.py): fixed for its window, so a slow trend the running
        prediction follows is still forecast against what is normal (mechanism 13)."""
        s = self.streams.get(key)
        if s is not None:
            s.norm = (float(mid), float(sd))

    def level(self, key, x, at, limit):
        """One reading of a storage-space stream (storage()) toward its real limit: only its full forecast (_full),
        a Surprise that wakes, or None."""
        s = self.streams.get(key)
        if s is None:
            s = self._put(key, _Stream(x, 0.0, 0, True))
        else:
            self.streams.move_to_end(key)
        s.limit, hour = float(limit), int(float(at)//3600)
        if s.hours is None:
            s.hours = deque(maxlen=FULL_WINDOW)
        if s.hours and s.hours[-1][0] == hour:
            s.hours[-1][1] += x
            s.hours[-1][2] += 1
        else:
            s.hours.append([hour, float(x), 1])
        return self._full(key, s, float(x), float(at))

    def spaces(self):
        """{key: {hours, pending}} of the storage-space streams, to keep across a restart (the store keeps no history
        of a volatile gauge): at most MAX_SPACES, the newest."""
        out = {k: {"hours": [list(h) for h in s.hours], "pending": s.fpend, "limit": s.limit}
               for k, s in self.streams.items() if s.hours}
        return dict(list(out.items())[-MAX_SPACES:])

    def restore(self, kept):
        """The storage-space streams spaces() kept (a restart): their hourly means and pending forecast, so a full
        forecast neither waits FULL_POINTS hours again nor wakes twice for one pending forecast."""
        for key, got in list((kept or {}).items())[-MAX_SPACES:]:
            try:
                hours = [[int(h), float(t), int(n)] for h, t, n in got["hours"]][-FULL_WINDOW:]
                s = self.streams.get(key) or self._put(key, _Stream(hours[-1][1]/hours[-1][2], 0.0, 0, True))
                s.hours, s.limit = deque(hours, maxlen=FULL_WINDOW), float(got["limit"])
                s.fpend = tuple(float(v) for v in got["pending"]) if got.get("pending") else None
            except (KeyError, TypeError, ValueError, IndexError, ZeroDivisionError):
                continue

    @staticmethod
    def _fit(s):
        """The least-squares line over the stream's hourly means: (slope per second, its standard error, the fitted
        value now), or None under FULL_POINTS."""
        n = len(s.hours or ())
        if n < FULL_POINTS:
            return None
        ts, ys = [h[0]*3600.0 for h in s.hours], [h[1]/h[2] for h in s.hours]
        mt, my = sum(ts)/n, sum(ys)/n
        sxx = sum((t-mt)**2 for t in ts)
        b = sum((t-mt)*(y-my) for t, y in zip(ts, ys))/sxx
        resid = sum((y-my-b*(t-mt))**2 for t, y in zip(ts, ys))
        return b, math.sqrt(resid/(n-2)/sxx), my+b*(ts[-1]-mt)

    def prior(self, key, mean, sd=0.0, wakes=True, rare=False, rhythmic=True):
        """Seed a new stream from a norm: trusted at once (WARMUP readings' worth). A known stream keeps its own."""
        if key not in self.streams:
            s = self._put(key, _Stream(mean, float(sd)**2, WARMUP, wakes))
            s.rare, s.rhythmic = bool(rare), bool(rhythmic)

    def _put(self, key, stream):
        self.streams[key] = stream
        while len(self.streams) > MAX_STREAMS:
            self.streams.popitem(last=False)
        return stream

    def observe(self, key, x, at, wakes=True, rare=False, rhythmic=True):
        """One reading of a stream at wall time at: a Surprise once the stream is warm, else None. The prediction
        learns from it either way. rare: a count of events that should not happen (gone:<job>): no Poisson floor of
        one, only a rise counts. rhythmic False: a count of events (changes, rates, lines) has no rhythm: a burst that
        recurs stays a surprise, met by habituation and, answered well each time, by a habit (doc 51 principle 11)."""
        try:
            x = float(x)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(x):
            return None
        s = self.streams.get(key)
        if s is None:
            s = self._put(key, _Stream(x, 0.0, 0, wakes))
            s.rare, s.rhythmic = bool(rare), bool(rhythmic)
        else:
            self.streams.move_to_end(key)
        at = float(at)
        rate, floor, raise_ = setting("surprise_rate"), setting("surprise_floor"), setting("surprise_raise")
        self._resolve(key, s, x, at)
        bucket = hour_of_week(at)
        off, rvar = s.rhythm(bucket) if s.rhythmic else (0.0, 0.0)
        pred = s.mean+off
        recent = self._recent(s, x, bucket, off, rvar, floor, raise_, rate) if s.rhythmic and not s.rare else None
        if s.n < WARMUP:   # warming: learn fast (a running mean at first), score nothing
            a = max(rate, 1.0/(s.n+1))
            d = x-s.mean
            s.mean += a*d
            s.var = (1-a)*(s.var+a*d*d)
            s.n += 1
            self._learn(s, x, at, bucket, x-s.mean)
            return None
        sd = math.sqrt(s.var+rvar+floor*floor*(abs(pred) if s.rare else max(abs(pred), 1.0)))
        dev = x-pred
        z = (0.0 if dev <= 0 else Z_MAX if sd <= 0 else min(Z_MAX, dev/sd)) if s.rare else abs(dev)/sd
        seen, expected = dev, pred
        if recent is not None and recent[0] > z:   # moving away from the normal faster than it explains: the jump
            z, seen, expected = recent   # from the recent level is the surprise (a peak's sudden step at a cadence of minutes)
        attend = setting("surprise_attend")
        felt = self._habituate(s, "habit", z, 1 if seen > 0 else -1, at) if z >= attend else z
        out = Surprise(key, x, expected, round(z, 4), round(felt, 4), s.wakes)
        d = max(-raise_*sd, min(raise_*sd, dev)) if sd > 0 else dev   # clipped: a spike nudges the prediction, never wrecks it
        if s.rhythmic and s.last is not None:   # a level's normal moves over hours whatever its cadence: surprise_rate
            rate = min(rate, 1-(1-rate)**(max(0.0, at-s.last[1])/LEVEL_SECONDS))   # per hour (a per-minute stream
            # would otherwise absorb a peak within the hour, and its rhythm never learn it)
        s.mean += rate*d
        s.var = (1-rate)*(s.var+rate*d*d)
        s.n += 1
        self._learn(s, x, at, bucket, x-s.mean)   # the rhythm learns the real departure (one hour's mean, folded later)
        if z < attend:   # nothing surprising now: is the trend heading for it?
            out = self._forecast(key, s, x, at, pred, sd) or out
        return out

    def _recent(self, s, x, bucket, off, rvar, floor, raise_, rate):
        """A level's prediction from its recent level (the last reading, moved by the rhythm between): (z, departure,
        prediction) when the reading moves away from the normal (mean + rhythm), else None; learns the spread from one
        reading to the next (dvar, per reading). A return toward the normal is never this surprise."""
        if s.last is None:
            return None
        last, lat = s.last
        lbucket = hour_of_week(lat)
        loff, lrvar = s.rhythm(lbucket) if lbucket != bucket else (off, -rvar)
        pred = last+off-loff
        sd = math.sqrt(max(0.0, s.dvar+rvar+lrvar)+floor*floor*max(abs(pred), 1.0))
        dev = x-pred
        d = max(-raise_*sd, min(raise_*sd, dev))
        s.dvar = (1-rate)*(s.dvar+rate*d*d)
        known = lambda b: s.offn is not None and s.offn[b] >= RHYTHM_MIN   # the rhythm is the normal a jump is judged
        # against once it knows this hour of the week; a younger one only widens the expectation (a weekday's peak
        # learned by the hour of day never makes a weekend burst read as normal, and its end as a fall)
        away = abs(x-s.mean-(off if known(bucket) else 0)) > abs(last-s.mean-(loff if known(lbucket) else 0))
        return (abs(dev)/sd, dev, pred) if away and sd > 0 else None

    def _full(self, key, s, x, at):
        """A storage-space stream's forecast against its real limit, from the least-squares line over its hourly means
        (_fit: whole-number steps still give a slope): a consistent trend (its slope past Z90 standard errors)
        reaching the limit within mind.full_days is a waking Surprise ("full in about N days"), once while it is
        pending; the pending forecast ends hit (the limit reached), missed (past its deadline) or with its trend (the
        fitted slope no longer heading there), and only then may the next one wake."""
        fit = self._fit(s)
        if s.fpend is not None:
            sign, made, deadline = s.fpend
            if sign*(x-s.limit) >= 0:
                s.fpend = None
                self.hits.append((key, made, at))
            elif at > deadline or (fit is not None and fit[0]*sign <= 0):
                s.fpend = None
            return None
        if fit is None:
            return None
        slope, se, now = fit
        sign = 1 if s.limit > now else -1
        if slope*sign <= 0 or abs(slope) <= Z90*se:
            return None
        horizon = setting("full_days")*86400
        lead = (s.limit-now)/slope
        if not 0 < lead <= horizon:
            return None
        s.fpend = (sign, at, at+horizon)
        self.made.append((key, at, round(lead, 1), s.limit, True))
        z = setting("surprise_raise")*min(FORECAST_MAX, horizon/lead)
        return Surprise(key, x, now, round(z, 4), round(z, 4), s.wakes, round(lead, 1), s.limit, True)

    @staticmethod
    def _learn(s, x, at, bucket, departure):
        """The rhythm (this hour-of-week's offset from the mean) and the trend (slope per second) learn the reading."""
        hour = int(at//3600)
        if s.stage is not None and s.stage[0] != hour:   # an hour ended: its mean departure joins its buckets' rhythm
            if s.off is None:
                s.off, s.offn, s.offv = (array("d", [0.0])*(WEEK_BUCKETS+24) for _ in range(3))
            _, b, total, count = s.stage
            for k in (b, WEEK_BUCKETS+b % 24):   # its hour of week and its hour of day
                a = max(setting("rhythm_rate"), 1.0/(s.offn[k]+1))
                d = total/count-s.off[k]
                s.off[k] += a*d
                s.offv[k] = (1-a)*(s.offv[k]+a*d*d)
                s.offn[k] += 1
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
        bounds = [pred+sign*raise_*sd]   # the running prediction's bound, and the norm's (which a slow trend does cross)
        if s.norm is not None:
            bounds.append(s.norm[0]+sign*raise_*s.norm[1])
        ahead = [(b-x)/s.slope for b in bounds if (b-x)/s.slope > 0]
        if not ahead or min(ahead) > horizon:
            return None
        lead = min(ahead)
        bound = x+lead*s.slope
        z = raise_*min(FORECAST_MAX, horizon/lead)
        felt = self._habituate(s, "fhabit", z, sign, at)
        s.pending = (bound, sign, at, at+horizon)
        self.made.append((key, at, round(lead, 1), bound, False))
        return Surprise(key, x, pred, round(z, 4), round(felt, 4), False, round(lead, 1), bound)   # anticipation:
        # published (mind.forecast) and attended, never a wake; the crossing itself, if it surprises, wakes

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
                got = self.observe(key, self.counts.get(key, (0,))[0] if i == 0 else 0, end, wakes, rhythmic=False)
                if got is not None:
                    out.append(got)
        self.bin, self.counts = b, {}
        return out
