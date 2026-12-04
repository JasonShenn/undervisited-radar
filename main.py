#!/usr/bin/env python3
"""Undervisited Radar: rank the next Roblox breakout.

Reads the snapshot mounted at /input/<id>.in and writes
{"ranked": [...]} to /output/<id>.out.

Method (fitted on the 12 public practice snapshots, then checked on
fresh simulated weeks drawn from the same mechanisms):

1. Week strength.  Three platform signals are combined into one
   number W: the drift of total daily visits (second week / first
   week), the last-3-days / first-3-days ratio, and the log-linear
   slope of the platform's daily totals.  On the practice set the
   three no-breakout weeks all score W <= 0.11 while every week with
   breakouts scores W >= 0.51, so W < 0.25 means "nothing will break
   out" and the answer is the empty list.  A weak week
   (0.25 <= W < 0.40) raises the inclusion bar by 15%.

2. One-day spikes.  A game whose peak day is at least 4x the mean of
   the (up to) three nonzero days before it is a spike, not growth:
   if the peak is followed by lower days, later visits are projected
   as a geometric decay from the last value; if the spike is the last
   day and the game is at least a week old, later visits are
   projected from the pre-spike level.  This is the single most
   important filter: flat games with a 10-40x day that fades within
   days look like explosive growers to a naive slope fit, but they
   almost never break out.

3. Growth projection.  For the remaining games the log-linear slope
   of daily visits over all nonzero days is capped at 0.10/day
   (negative slopes are halved, so fading games decay slowly rather
   than collapsing), and the next 30 days are projected as daily
   visits growing at that rate for up to 20 days and then flat.
   The base level is the mean of the last 3 days.  A game released
   fewer than 3 days ago has no usable slope, so it is projected flat
   from its last day (it can only pass the bar on an extreme level).

4. Staying power.  The projected gain is scaled by the game's
   favorites share and its average session length, both clipped to
   +-20%: breakout games in the practice set favourite at ~7% of
   visits with ~16-minute sessions, against ~4.5% / ~13 minutes for
   the rest of the eligible field.

5. Ranking.  Games are ranked by predicted total visits (snapshot
   visits + projected 30-day gain), ties broken by id, and every game
   predicted at or above 100,000 total visits is listed, at most 10.
   Only games under 25,000 visits are eligible.

Deterministic, standard library only, O(n log n); a 340-game
snapshot runs in well under a second.
"""

import json
import math
import os

INPUT_DIR = "/input"
OUTPUT_DIR = "/output"

ELIGIBLE_VISITS = 25000
BREAKOUT_VISITS = 100000
MAX_PICKS = 10

# Week-strength gate: below this, answer [] (see module docstring).
GATE_W = 0.25
# Weak-week zone: raise the bar by this factor.
WEAK_W = 0.40
WEAK_TAU_MULT = 1.15
# Inclusion bar: predicted total visits.
TAU = 100000.0

# Growth projection.
SLOPE_CAP = 0.10
GROWTH_HORIZON_DAYS = 20
FORECAST_DAYS = 30

# Spike filter: peak vs mean of the preceding nonzero days.
SPIKE_RATIO = 4.0
SPIKE_MIN_PEAK = 300

# Staying-power scaling (clipped to +-20% each).
FAVORITE_BASE = 0.05
SESSION_BASE = 13.0


def _clamp(x, lo, hi):
    return lo if x < lo else hi if x > hi else x


def _log_slope(days):
    """Log-linear slope of daily visits over the nonzero days."""
    idx = [i for i, v in enumerate(days) if v > 0]
    if len(idx) < 2:
        return 0.0
    xs = idx
    ys = [math.log(days[i] + 1) for i in idx]
    mx = sum(xs) / len(xs)
    my = sum(ys) / len(ys)
    den = sum((x - mx) ** 2 for x in xs)
    if den == 0:
        return 0.0
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den


def _week_strength(games):
    """Combined platform-growth signal W (see module docstring)."""
    if not games:
        return 0.0
    n = len(games[0]["daily_visits"])
    if n < 2:
        return 0.0
    totals = [0] * n
    for g in games:
        d = g["daily_visits"]
        for i in range(min(n, len(d))):
            totals[i] += d[i]
    half = n // 2
    first = sum(totals[:half])
    second = sum(totals[half:])
    drift = (second / first) if first > 0 else 1.0
    head = sum(totals[:3])
    tail = sum(totals[-3:])
    last_first = (tail / head) if head > 0 else 1.0
    ys = [math.log(t + 1) for t in totals]
    mx = (n - 1) / 2.0
    my = sum(ys) / n
    den = sum((x - mx) ** 2 for x in range(n))
    slope = 0.0
    if den:
        slope = sum((x - mx) * (y - my) for x, y in enumerate(ys)) / den
    return (drift - 1.0) + (last_first - 1.0) + 10.0 * slope


def _predicted_total(game):
    """Predicted visits 30 days after the snapshot."""
    daily = game["daily_visits"]
    n = len(daily)
    visits = game["visits"]
    if n == 0:
        return float(visits)
    nonzero = [i for i, v in enumerate(daily) if v > 0]
    last3 = sum(daily[-3:]) / float(min(3, n))

    # One-day spike: peak far above the days right before it.
    peak = max(daily)
    pk = daily.index(peak)
    prev = [daily[i] for i in nonzero if i < pk][-3:]
    if len(prev) >= 2 and peak >= SPIKE_MIN_PEAK:
        pre_mean = sum(prev) / len(prev)
        if pre_mean > 0 and peak >= SPIKE_RATIO * pre_mean:
            if pk <= n - 2 and daily[-1] < peak:
                # Fading spike: geometric decay from the last value.
                r = (max(daily[-1], 1) / peak) ** (1.0 / max(1, n - 1 - pk))
                r = _clamp(r, 0.05, 0.9)
                gain = daily[-1] * (1.0 - r ** FORECAST_DAYS) / (1.0 - r)
                return visits + gain
            if pk == n - 1 and game.get("days_since_release", 0) >= 7:
                # Spike on the last day: project from the pre-spike level.
                return visits + pre_mean * FORECAST_DAYS * 1.2

    # Brand-new game: too little history for a slope; project flat.
    if len(nonzero) <= 2:
        return visits + daily[-1] * float(FORECAST_DAYS)

    # Sustained growth: capped log-linear slope, growth for at most
    # GROWTH_HORIZON_DAYS days, then flat at the reached level.
    slope = _log_slope(daily)
    slope = min(slope, SLOPE_CAP)
    if slope < 0:
        slope *= 0.5
    mult = 0.0
    for t in range(1, FORECAST_DAYS + 1):
        mult += math.exp(slope * min(t, GROWTH_HORIZON_DAYS))
    gain = last3 * mult

    # Staying power: favorites share and session length.
    fav = game.get("favorites", 0) / float(max(1, visits))
    gain *= 1.0 + 0.2 * _clamp((fav - FAVORITE_BASE) / FAVORITE_BASE, -1.0, 1.0)
    sess = float(game.get("avg_session_min", SESSION_BASE))
    gain *= 1.0 + 0.2 * _clamp((sess - SESSION_BASE) / 10.0, -1.0, 1.0)
    return visits + gain


def rank_snapshot(snapshot):
    """Return the ranked list of game ids for one snapshot dict."""
    games = snapshot.get("games", []) if isinstance(snapshot, dict) else []
    if not games:
        return []
    strength = _week_strength(games)
    if strength < GATE_W:
        return []
    tau = TAU
    if strength < WEAK_W:
        tau *= WEAK_TAU_MULT
    scored = []
    for game in games:
        try:
            visits = game["visits"]
        except (KeyError, TypeError):
            continue
        if not isinstance(visits, (int, float)) or visits >= ELIGIBLE_VISITS:
            continue
        scored.append((_predicted_total(game), str(game["id"])))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [gid for total, gid in scored if total >= tau][:MAX_PICKS]


def main():
    try:
        names = sorted(fn for fn in os.listdir(INPUT_DIR) if fn.endswith(".in"))
    except OSError:
        return
    if not names:
        return
    in_name = names[0]
    in_path = os.path.join(INPUT_DIR, in_name)
    case_id = in_name[:-3]  # strip ".in"
    try:
        with open(in_path, "r", encoding="utf-8") as fh:
            snapshot = json.load(fh)
    except (OSError, ValueError):
        return
    ranked = rank_snapshot(snapshot)
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    out_path = os.path.join(OUTPUT_DIR, case_id + ".out")
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(json.dumps({"ranked": ranked}))


if __name__ == "__main__":
    main()
