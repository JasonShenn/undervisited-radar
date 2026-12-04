# Undervisited Radar

Rank the next Roblox breakout: read one snapshot of game records from
`/input/<id>.in` and write the games under 25,000 total visits most
likely to pass 100,000 visits within the following 30 days, likeliest
first, to `/output/<id>.out` as `{"ranked": [...]}` (at most 10 ids).

## Usage

```sh
python3 main.py        # Python 3.13, standard library only, no dependencies
```

The program finds the single `*.in` file in `/input`, derives the case
id from its name, and writes `/output/<id>.out`. It reads no stdin and
prints no answer to stdout. Runtime is ~50 ms per snapshot
(2-second cap), deterministic (no randomness; ties broken by id).

## Method

1. **Week strength.** Three platform signals combine into one number
   W: total-visits drift (second week / first week), the last-3-days /
   first-3-days ratio, and the log-linear slope of the platform's
   daily totals. On the practice set the three no-breakout weeks all
   score W ≤ 0.11 while every week with breakouts scores W ≥ 0.51,
   so W < 0.25 means "nothing will break out" and the answer is the
   empty list — a single wrong pick in such a week scores 0, so
   abstaining is worth more than guessing. A weak week
   (0.25 ≤ W < 0.40) raises the inclusion bar by 15%.
2. **One-day spikes.** A game whose peak day is ≥ 4× the mean of the
   three nonzero days before it is a spike, not growth. If the peak
   is followed by lower days, later visits are projected as a
   geometric decay from the last value; if the spike is the last day
   and the game is at least a week old, later visits are projected
   from the pre-spike level. Flat games with a 10–40× day that fades
   within days look explosive to a naive slope fit but almost never
   break out; this filter is the single biggest win.
3. **Growth projection.** Otherwise the log-linear slope of daily
   visits over all nonzero days is capped at 0.10/day (negative
   slopes halved), and the next 30 days are projected as daily visits
   growing at that rate for up to 20 days, then flat. The base level
   is the mean of the last 3 days. A game with ≤ 2 nonzero days has
   no usable slope and is projected flat from its last day.
4. **Staying power.** The projected gain is scaled by favorites
   share and average session length (each clipped to ±20%):
   breakout games favourite at ~7% of visits with ~16-minute
   sessions, against ~4.5% / ~13 minutes for the rest of the field.
5. **Ranking.** Games rank by predicted total visits (snapshot visits
   + projected 30-day gain), ties by id; every game predicted at or
   above 100,000 total visits is listed, at most 10.

## Practice-set scores

Checked with the kit's own checker (`examples/reference/checker/pack/main.ts`).
Practice pass bar is 0.4 per case (1.0 for ex1); all 13 cases pass.

| case | score | picks | breakouts |
|------|-------|-------|-----------|
| ex1  | 1.000 | g114 | 1 |
| p01  | 0.469 | 3 | 2 |
| p02  | 0.613 | 2 | 2 |
| p03  | 0.637 | 4 | 3 |
| p04  | 0.509 | 4 | 5 |
| p05  | 0.586 | 4 | 4 |
| p06  | 0.629 | 8 | 7 |
| p07  | 0.581 | 7 | 15 |
| p08  | 0.934 | 10 | 14 |
| p09  | 0.451 | 10 | 16 |
| p10  | 1.000 | 0 (empty) | 0 |
| p11  | 1.000 | 0 (empty) | 0 |
| p12  | 1.000 | 0 (empty) | 0 |

Total 9.41 / 13 (mean 0.72). The remaining misses are mostly games
that are flat at the snapshot and only start rising inside the 30
days after it, which nothing in the snapshot can show.

The model was also checked against 12 freshly simulated weeks drawn
from the same inferred mechanisms (growth-rate distribution, spike
decay, favorites/session signals, platform drift by week type):
mean 0.74, all three no-breakout weeks correctly empty.

## Files

- `main.py` — the entrypoint (Python 3.13, standard library only)
- `LICENSE` — MIT
