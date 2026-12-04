#!/usr/bin/env python3
"""Undervisited Radar: rank the next Roblox breakout.

Reads one snapshot (JSON) from /input/<id>.in and writes
{"ranked": [...]} to /output/<id>.out: the eligible games (total visits
under 25,000) the program expects to pass 100,000 visits within the 30
days after the snapshot, likeliest first, at most 10.

Method, in four steps:

1. Week-strength gate.  The whole platform's daily visits are summed
   day by day and a log-linear slope is fitted to the 14 totals.  That
   slope, rescaled to 0..1, is the week's strength W.  In a week where
   nothing breaks out the platform is flat or drifting down, so when
   W is below 0.25 the answer is the empty list: better empty than
   wrong, because any pick in a breakout-free week scores zero.

2. Clean-growth projection.  For every eligible game, a weighted
   log-linear fit (recent days weighted more) is made to its 14 daily
   visits.  The fit is only trusted when it actually explains the
   series: the slope must be at least 0.07/day and the fit's R-squared
   at least 0.75.  A high fitted slope on a noisy, spiky series is
   usually an artefact, not growth; a clean exponential is the real
   signal.  The fitted slope, capped at 0.25/day, is then extrapolated
   for 30 days -- growth for at most 20 days, flat after that -- from
   the recent level (mean of the last three positive days), and added
   to the game's current visits.

3. Single-day spikes and new launches.  A day at least four times the
   mean of the three days before it, followed by a fast fall back, is
   a launch spike that fades within days, not a breakout: the
   projection is cut to a quarter.  Games with fewer than five days
   of history cannot support a slope fit at all, so they are scored
   as a separate tier: a fixed launch slope of 0.10/day from their
   recent level, admitted only when that level sits between 500 and
   2500 visits a day.  New launches are a lottery -- most fizzle --
   so they always rank behind the clean growers, ordered by how close
   their level is to 600 visits a day, the band where new games most
   often broke out in the practice set.

4. Retention adjustment and selection.  The favourite share
   (favorites / visits) and the average session length are noisy
   staying-power signals: each moves the projection by at most 20%
   up or down.  Games whose adjusted 30-day total reaches 100,000
   are picked, clean growers first by projected total, then new
   launches, with the game id breaking any tie so the order is
   deterministic.  The list is capped at as many picks as there are
   clean growers (at least two, at most ten): the count of clean
   growers tracks how many breakouts the week holds, so a quiet week
   is not flooded with lottery tickets and a viral week still fills
   its ten slots.

Only the Python standard library is used.  There is no randomness,
no wall-clock or environment dependence, so two runs write identical
bytes.  A snapshot of 240-340 games runs in well under a second.
"""

import json
import math
import os

# --- tunables (fitted on the twelve public practice snapshots) ---

WEEK_DIVISOR = 0.03     # platform log-slope is divided by this to get W
WEEK_GATE = 0.25        # W below this -> empty list
RECENCY_STEP = 0.15     # extra weight per day in the log fit
SLOPE_MIN = 0.07        # a trusted grower needs at least this log-slope
SLOPE_CAP = 0.25        # fitted slope is capped here
R2_MIN = 0.75           # a trusted fit needs at least this R-squared
EST_MIN_DAYS = 5        # games with fewer positive days are "new launches"
EST_LEVEL_MIN = 200.0   # a trusted grower needs at least this recent level
NEW_SLOPE = 0.10        # assumed launch slope for new games
NEW_LEVEL_MIN = 500.0   # new launches below this level rarely break out
NEW_LEVEL_MAX = 2500.0  # ... and above it they are fading launch spikes
NEW_SWEET_SPOT = 600.0  # new-launch level where breakouts clustered
GROWTH_DAYS = 20        # growth lasts at most this many days, then flat
HORIZON_DAYS = 30       # projection horizon
THRESHOLD = 100000.0    # predicted 30-day total visits needed to pick
SPIKE_MULT = 4.0        # a day this many x the previous 3-day mean is a spike
SPIKE_DECAY = 0.6       # ... if the next three days average below this x it
SPIKE_FACTOR = 0.25     # projection multiplier for a fading spike
FAV_BASE = 0.05         # favourite-share baseline
FAV_SCALE = 0.05        # favourite-share range mapped to +-FAV_AMP
FAV_AMP = 0.20          # max retention adjustment from favourites
SESS_BASE = 14.0        # session-length baseline in minutes
SESS_SCALE = 6.0        # session-length range mapped to +-SESS_AMP
SESS_AMP = 0.20         # max retention adjustment from session length
ELIGIBLE_VISITS = 25000


def _clamp(x, lo, hi):
    return lo if x < lo else hi if x > hi else x


def _weighted_log_fit(values, recency_step):
    """Weighted log-linear fit over the positive entries of `values`.

    Returns (slope, r_squared, n_positive) or None when fewer than two
    entries are positive.  Weights grow with recency so the recent
    shape of the series counts more than the old shape.
    """
    xs, ys, ws = [], [], []
    for i, v in enumerate(values):
        if v > 0:
            xs.append(i)
            ys.append(math.log(v))
            ws.append(1.0 + recency_step * i)
    n = len(xs)
    if n < 2:
        return None
    sw = sum(ws)
    sx = sum(w * x for w, x in zip(ws, xs))
    sy = sum(w * y for w, y in zip(ws, ys))
    sxx = sum(w * x * x for w, x in zip(ws, xs))
    sxy = sum(w * x * y for w, x, y in zip(ws, xs, ys))
    den = sw * sxx - sx * sx
    if den == 0:
        return 0.0, 0.0, n
    slope = (sw * sxy - sx * sy) / den
    intercept = (sy - slope * sx) / sw
    ybar = sy / sw
    ss_tot = sum(w * (y - ybar) ** 2 for w, y in zip(ws, ys))
    ss_res = sum(
        w * (y - (intercept + slope * x)) ** 2 for w, x, y in zip(ws, xs, ys)
    )
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0
    return slope, r2, n


def _week_strength(games):
    """Platform strength W in [0, 1] from the log-slope of the whole
    platform's daily visits."""
    n_days = 0
    for g in games:
        n_days = max(n_days, len(g.get("daily_visits") or []))
    if n_days == 0:
        return 0.0
    totals = [0.0] * n_days
    for g in games:
        for i, v in enumerate(g.get("daily_visits") or []):
            totals[i] += v
    fit = _weighted_log_fit(totals, 0.0)
    if fit is None:
        return 0.0
    return _clamp(fit[0] / WEEK_DIVISOR, 0.0, 1.0)


def _is_fading_spike(daily):
    """True when some day is at least SPIKE_MULT times the mean of the
    three days before it and the days after it fall back fast."""
    for i in range(3, len(daily)):
        prev = sum(daily[i - 3:i]) / 3.0
        if prev > 0 and daily[i] >= SPIKE_MULT * prev:
            after = daily[i + 1:i + 4]
            if not after:
                return True
            if sum(after) / len(after) < SPIKE_DECAY * daily[i]:
                return True
    return False


def _projection_factor(slope):
    """Sum of exp(slope * t) for t = 1..HORIZON_DAYS, with growth
    capped at GROWTH_DAYS and the level flat afterwards."""
    total = 0.0
    for t in range(1, HORIZON_DAYS + 1):
        total += math.exp(slope * min(t, GROWTH_DAYS))
    return total


def _retention_factor(game):
    """Staying-power adjustment, each part at most +-20%."""
    visits = max(game.get("visits") or 0, 1)
    fav_share = (game.get("favorites") or 0) / visits
    fav_adj = 1.0 + _clamp(
        (fav_share - FAV_BASE) / FAV_SCALE, -1.0, 1.0
    ) * FAV_AMP
    sess_adj = 1.0 + _clamp(
        ((game.get("avg_session_min") or 0.0) - SESS_BASE) / SESS_SCALE,
        -1.0,
        1.0,
    ) * SESS_AMP
    return fav_adj * sess_adj


def rank_games(games):
    """Return the ranked list of game ids, at most ten."""
    if _week_strength(games) < WEEK_GATE:
        return []

    growers = []   # (predicted total, game id): trusted clean growers
    launches = []  # (predicted total, game id, level): new launches
    for game in games:
        if (game.get("visits") or 0) >= ELIGIBLE_VISITS:
            continue
        daily = game.get("daily_visits") or []
        positive = [v for v in daily if v > 0]
        n_pos = len(positive)
        if n_pos == 0:
            continue
        level = sum(positive[-3:]) / len(positive[-3:])
        retention = _retention_factor(game)
        if _is_fading_spike(daily):
            retention *= SPIKE_FACTOR

        if n_pos >= EST_MIN_DAYS:
            fit = _weighted_log_fit(daily, RECENCY_STEP)
            if fit is None:
                continue
            slope, r2, _ = fit
            if slope < SLOPE_MIN or r2 < R2_MIN or level < EST_LEVEL_MIN:
                continue
            slope = min(slope, SLOPE_CAP)
            total = (game.get("visits") or 0) + level * _projection_factor(
                slope
            ) * retention
            if total >= THRESHOLD:
                growers.append((total, game["id"]))
        else:
            if level < NEW_LEVEL_MIN or level > NEW_LEVEL_MAX:
                continue
            total = (game.get("visits") or 0) + level * _projection_factor(
                NEW_SLOPE
            ) * retention
            if total >= THRESHOLD:
                launches.append((total, game["id"], level))

    growers.sort(key=lambda r: (-r[0], r[1]))
    launches.sort(
        key=lambda r: (abs(math.log(r[2] / NEW_SWEET_SPOT)), -r[0], r[1])
    )
    ordered = [gid for _, gid in growers] + [gid for _, gid, _ in launches]
    # The number of clean growers tracks how many breakouts the week
    # holds: cap the list there (at least two picks, at most ten) so
    # quiet weeks are not flooded with lottery tickets.
    cap = min(10, max(2, len(growers)))
    return ordered[:cap]


def main():
    in_dir = "/input"
    out_dir = "/output"
    names = sorted(
        name for name in os.listdir(in_dir) if name.endswith(".in")
    )
    if not names:
        return
    case_id = names[0][:-3]
    with open(os.path.join(in_dir, names[0]), "r", encoding="utf-8") as fh:
        snapshot = json.load(fh)
    ranked = rank_games(snapshot.get("games") or [])
    os.makedirs(out_dir, exist_ok=True)
    with open(
        os.path.join(out_dir, case_id + ".out"), "w", encoding="utf-8"
    ) as fh:
        fh.write(json.dumps({"ranked": ranked}, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    main()
