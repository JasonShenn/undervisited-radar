# Undervisited Radar

Rank the next Roblox breakout: given a snapshot of games, list the
under-25,000-visit games expected to pass 100,000 visits within the
30 days after the snapshot, likeliest first.

## Usage

The program reads one snapshot from `/input/<id>.in` and writes
`{"ranked": [...]}` to `/output/<id>.out`. It needs nothing but the
Python 3.13 standard library, takes no arguments, and runs in well
under a second on a 240-340 game snapshot.

```sh
python3 main.py
```

## Method

The forecaster works in four steps (see the module docstring in
`main.py` for the full description):

1. **Week-strength gate.** The whole platform's daily visits are
   summed and a log-linear slope is fitted. Rescaled to 0-1, that is
   the week's strength W; below 0.25 the answer is the empty list.
   In a week where nothing breaks out the platform is flat or
   drifting down, and any pick in such a week scores zero, so it is
   better to stay empty than to guess.
2. **Clean-growth projection.** For each eligible game a weighted
   log-linear fit (recent days weighted more) is made to its 14 daily
   visits. The fit is trusted only when the slope is at least
   0.07/day **and** the fit's R-squared is at least 0.75: a steep
   fitted slope on a noisy, spiky series is usually an artefact, not
   growth, while a clean exponential is the real signal. The slope,
   capped at 0.25/day, is extrapolated for 30 days -- growth for at
   most 20 days, flat after that -- from the recent level (mean of
   the last three positive days), plus the game's current visits.
3. **Spikes and new launches.** A day at least four times the mean of
   the three days before it, followed by a fast fall back, is a
   launch spike that fades within days: its projection is cut to a
   quarter. Games with fewer than five days of history cannot support
   a slope fit, so they form a separate tier scored with a fixed
   launch slope of 0.10/day, admitted only when their recent level
   sits between 500 and 2500 visits a day. New launches are a lottery
   -- most fizzle -- so they always rank behind the clean growers,
   ordered by how close their level is to 600 visits a day, the band
   where new games most often broke out in the practice set.
4. **Retention adjustment and selection.** The favourite share
   (favorites / visits) and the average session length are noisy
   staying-power signals; each moves the projection by at most 20%.
   Games whose adjusted 30-day total reaches 100,000 are picked,
   clean growers first by projected total, then new launches, with
   the game id breaking any tie so the order is deterministic. The
   list is capped at as many picks as there are clean growers (at
   least two, at most ten): the count of clean growers tracks how
   many breakouts the week holds, so a quiet week is not flooded
   with lottery tickets and a viral week still fills its ten slots.

There is no randomness and no dependence on the clock or the
environment, so two runs write byte-identical output.

## Practice-set scores

Checked locally on the kit's 13 public examples (the brief's example
plus the 12 practice snapshots), scoring with the formula in the
competition rules. The pass bar is 1.0 on the example and 0.4 on each
practice case.

| case | score | case | score |
| ---- | ----- | ---- | ----- |
| ex1  | 1.0000 | p07 | 0.7314 |
| p01  | 0.6131 | p08 | 0.8007 |
| p02  | 1.0000 | p09 | 0.7530 |
| p03  | 0.7654 | p10 | 1.0000 |
| p04  | 0.5500 | p11 | 1.0000 |
| p05  | 0.4935 | p12 | 1.0000 |
| p06  | 0.4846 | | |

Total **10.1917 / 13**, mean **0.784**. Every case clears its bar;
the three breakout-free weeks are all answered with the empty list,
and the example is exactly `{"ranked": ["g114"]}`.

What the forecaster still misses, by design: games that are flat at
the snapshot and only start rising inside the 30 days after it --
nothing in the snapshot shows that -- and a few new launches whose
first days give no usable signal either way.

## License

MIT. See `LICENSE`.
