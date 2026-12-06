# Undervisited Radar: Rank the Next Roblox Breakout

[![make.fun · u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4?utm_source=github&utm_medium=readme&utm_campaign=u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![rank](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/menonpizzino538-cloud/makefun-u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/rank.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![reward](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/menonpizzino538-cloud/makefun-u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/reward.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4?utm_source=github&utm_medium=readme&utm_campaign=u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)

A program that ranks the Roblox games most likely to pass 100,000 total visits within 30 days, from a snapshot of games under 25,000 visits. Entered in the make.fun bounty [u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4) ($500, 15 places).

## Run

```bash
python3 main.py
```

The program reads the snapshot from `/input/<id>.in` and writes `{"ranked": [...]}` to `/output/<id>.out` — at most 10 game ids, likeliest first, or an empty list when nothing looks like a breakout. Standard library only (`json`, `math`, `os`, `sys`), no network, and running it twice on the same snapshot writes byte-identical output.

## Method

- **Despike:** each game's daily visits are winsorised at 3× their median, so one spike day cannot carry a game.
- **Trend:** a log-linear least-squares fit on the despiked daily visits, projected 30 days ahead at the fitted rate (capped at +15% a day).
- **Gates:** only games projecting to ≥ 85,000 total visits with a recent daily level ≥ 120, favorites per visit ≥ 0.03 and an average session ≥ 8 minutes are listed; a game whose biggest raw day is over half its 14-day total is rejected as spike-carried.
- **Week kind:** the median trend and last-week/first-week ratio across the whole snapshot classify the week as dead, quiet, normal or viral, and the list is sized to it (0, 2, 4 or 10 picks) — a week where nothing breaks out gets an empty list.
- **Score:** projection past 100k (log scale), trend, second-week growth, steadiness, favorites and session length, with a penalty for collapsing games and for implausibly steep climbs.

## Limits

The hidden snapshots are simulated by make.fun, not recorded from Roblox, and a few games stay flat in the snapshot and only start rising inside the 30 days after it — nothing in the data can catch those. The weakest practice margins are p03 (0.4693) and p07 (0.5080) against the 0.4 bar, and five of the fifteen hidden breakout tests are graded at a 0.6 bar, so the hidden score will be lower than the dev 13/13. The settings were chosen as a plateau, not a knife-edge fit: the projection and ratio terms are log-capped, so no single signal can dominate the ranking.

## Local verification

Against the kit's 13 public examples with its own checker, this version passes 13/13 at the 0.4 bar (ex1 1.0000, p01 1.0000, p02 0.6131, p03 0.4693, p04 0.5087, p05 0.6367, p06 0.7041, p07 0.5080, p08 0.7273, p09 0.8416, p10–p12 1.0000 with empty lists). Two full runs write byte-identical output, and a run with stdin closed exits 0 in about 0.06 s per case (cap 2 s).
