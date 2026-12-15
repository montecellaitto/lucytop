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

What it decides (the caller, the mind loop, acts on it): felt >= `mind.surprise_attend` reaches attention (an
activation boost, sigma = felt / raise as the gain's breakthrough, tasks.surprise_gain); felt >= `mind.surprise_raise`
on a machine stream is worth raising (an idea, and the bus mind.surprise with wake true, which Initiative's nudger
takes as its machine event). The tasks' novelty gate measures "outside the norm" on the same scale (outside())."""
import math
from collections import OrderedDict
from typing import NamedTuple

import lucytop.core.config as lucy_config

Z90 = 1.2815515655446004   # a normal's p90 in standard deviations: the p10-p90 band is mean ± Z90·sd
WARMUP = 5                 # readings before a stream's prediction is trusted (a norm prior counts as warm)
MAX_STREAMS = 4096         # streams kept, least recently seen dropped first
RATE_SECONDS = 60          # one bin of an event-rate stream
RATE_GAP_BINS = 10         # empty bins filled after a quiet gap, at most
HABIT_SPAN = 2.0           # a departure up to this many times the habituated one is the same pattern
PINS = ("surprise_rate", "surprise_floor", "surprise_attend", "surprise_raise", "habituation_rate", "habituation_minutes")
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

    @property
    def attended(self):
        return self.felt >= setting("surprise_attend")

    @property
    def raised(self):
        return self.wakes and self.felt >= setting("surprise_raise")


class _Stream:
    __slots__ = ("mean", "var", "n", "habit", "wakes")

    def __init__(self, mean=0.0, var=0.0, n=0, wakes=True):
        self.mean, self.var, self.n, self.habit, self.wakes = float(mean), max(0.0, float(var)), int(n), None, wakes


class Perception:
    """Every stream's prediction and habituation (see the module doc); one per mind loop, on its thread."""

    def __init__(self):
        self.streams = OrderedDict()
        self.bin, self.counts = None, {}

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
        rate, floor, raise_ = setting("surprise_rate"), setting("surprise_floor"), setting("surprise_raise")
        if s.n < WARMUP:   # warming: learn fast (a running mean at first), score nothing
            a = max(rate, 1.0/(s.n+1))
            d = x-s.mean
            s.mean += a*d
            s.var = (1-a)*(s.var+a*d*d)
            s.n += 1
            return None
        sd = math.sqrt(s.var+floor*floor*max(abs(s.mean), 1.0))
        dev = x-s.mean
        z = abs(dev)/sd
        felt = self._habituate(s, z, 1 if dev > 0 else -1, at) if z >= setting("surprise_attend") else z
        out = Surprise(key, x, s.mean, round(z, 4), round(felt, 4), s.wakes)
        d = max(-raise_*sd, min(raise_*sd, dev))   # clipped: a spike nudges the prediction, never wrecks it
        s.mean += rate*d
        s.var = (1-rate)*(s.var+rate*d*d)
        s.n += 1
        return out

    @staticmethod
    def _habituate(s, z, sign, at):
        """The felt surprise of departure z (direction sign) on stream s; updates its habituated pattern."""
        h, ref = 0.0, z
        if s.habit is not None:
            hsign, href, hlevel, hat = s.habit
            if hsign == sign and z <= HABIT_SPAN*href:   # the same pattern again: expected, faded by time
                half = max(1e-9, setting("habituation_minutes")*60)
                h, ref = hlevel*0.5**(max(0.0, float(at)-hat)/half), max(href, z)
            # else: a change of pattern dishabituates (the old level is dropped)
        felt = max(0.0, z-h)
        s.habit = (sign, ref, h+setting("habituation_rate")*(z-h), float(at))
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
