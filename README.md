# Undervisited Radar: Rank the Next Roblox Breakout

[![make.fun](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![rank](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/menonpizzino538-cloud/makefun-u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/rank.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![reward](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/menonpizzino538-cloud/makefun-u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/reward.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)

An offline program that reads one JSON snapshot of Roblox game records
from `/input/<id>.in` and writes a ranked shortlist of game ids as JSON
to `/output/<id>.out` — the new titles under 25,000 total visits most
likely to pass 100,000 visits within the following month.

Contest: [Undervisited Radar: Rank the Next Roblox Breakout](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4) — $500 in USDC, 15 places paid.

## Run it

```sh
python3 main.py < snapshot.json
```

Reads the snapshot from `/input/<id>.in` in the grader (stdin for a
local run) and writes `{"ranked": ["g123", ...]}` — game ids, best
first, at most ten — to `/output/<id>.out`. If no game in the snapshot
looks like a genuine breakout, the program writes fewer ids — or an
empty list — instead of padding the list with weak picks.

## How it ranks

1. **Eligibility:** only games below 25,000 total visits.
2. **Despiking:** each game's 14 daily-visit values are winsorised at
   3× their median, so a single viral day cannot carry a game.
3. **Sustained trend:** a log-linear trend is fitted to the despiked
   series; a one-day jump with no follow-through scores poorly.
4. **30-day projection:** recent (last-3-day) daily visits are grown
   forward 30 days at the fitted trend (capped at 15%/day) and added to
   current total visits. A game must project to at least 85,000 visits
   to be listed at all — reaching 100,000 from under 25,000 needs about
   +75,000 visits in a month.
5. **Score:** projection past the 100k bar, trend strength, last week
   vs first week, steadiness (low volatility), favorites per visit,
   session length, and a mild age term. A game whose recent week is
   collapsing is penalised, and a very steep slope (over 0.20/day) is
   penalised too — across the practice snapshots those games usually
   fizzle within days, while real breakouts grow steadily.
6. **Engagement gates:** a game is listed only if favorites per visit
   is at least 0.03 and average session at least 8 minutes — staying
   power shows in those two numbers, and they cut the flat-but-climbing
   games that fill a shortlist with wrong picks.
7. **Week kind and list length:** the week's kind is read off the whole
   snapshot's drift (median log-slope across all games, plus the median
   last-week/first-week ratio). A dead week lists nothing — any pick
   scores 0 there; a quiet week lists its best 2, a normal week its
   best 4, a viral week the full 10. Every extra pick widens the
   score's denominator, so short lists win on quiet weeks.

## Input

JSON — the snapshot file `/input/<id>.in` in the grader, or stdin for
a local run: either a bare list of game records, or an object holding
the list under `games` / `snapshot` / `data` / `records` / `items` /
`results`. Each record carries its id, name, creator, total visits,
favorites, average session length, days since release, and the last
14 days of daily visits (field names are accepted in several common
spellings). If stdin is empty or closed, the program reads the first
`.in` file under `$MAKEFUN_INPUT_DIR` (the grader's `/input`).

## Output

JSON `{"ranked": ["g123", ...]}`, at most ten ids, written to
`/output/<id>.out` — the same case id as the input file — and echoed
to stdout (stdout itself is not read by the grader).

## Notes

- Standard library only (`json`, `math`, `os`, `sys`). No network,
  no clock, no randomness — the same input always gives the same
  output (ties break on game id).
- Runs as `python3 -P -s main.py` in the grader's sandbox.
- See [NOTES.md](NOTES.md) for the contest details, the method, and
  the local verification results.
