#!/usr/bin/env python3
"""Undervisited Radar: rank the Roblox games most likely to break out.

Reads one snapshot of Roblox game records from /input/<id>.in and writes
a ranked shortlist of at most 10 game ids as {"ranked": [...]} to
/output/<id>.out. Standard library only, no network, deterministic:
two runs on the same snapshot write identical bytes.

Method, in brief: winsorise each game's daily visits to remove single-day
spikes, fit a log-linear trend, project 30 days ahead, keep only games
whose projection reaches 85,000 total visits with a healthy recent daily
level and real engagement, then rank by a score that rewards steady
growth and penalises spike-carried or collapsing games. The number of
picks adapts to the kind of week the whole snapshot looks like.
"""

import json
import math
import os
import sys


def median(values):
    ordered = sorted(values)
    n = len(ordered)
    if n == 0:
        return 0.0
    mid = n // 2
    if n % 2:
        return float(ordered[mid])
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def despike(days):
    """Cap each daily count at 3x the median, so one spike day cannot
    carry a game's trend."""
    med = median(days)
    cap = 3.0 * med if med > 0 else float(max(days)) if days else 0.0
    return [min(float(d), cap) for d in days]


def log_trend(days):
    """Least-squares slope and intercept of log1p(daily) against day
    index. Returns (slope, intercept)."""
    n = len(days)
    if n < 2:
        return 0.0, math.log1p(days[0]) if days else 0.0
    xs = list(range(n))
    ys = [math.log1p(d) for d in days]
    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    num = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys))
    den = sum((x - mean_x) ** 2 for x in xs)
    slope = num / den if den else 0.0
    return slope, mean_y - slope * mean_x


def project_total(game, clean, slope):
    """Project total visits 30 days out: recent level (mean of the last
    3 despiked days) grown at the fitted daily rate, capped at +15% a
    day, summed over 30 days and added to current total visits."""
    recent = sum(clean[-3:]) / len(clean[-3:]) if clean else 0.0
    rate = math.exp(slope) if slope > 0 else 1.0
    if rate > 1.15:
        rate = 1.15
    extra = 0.0
    level = recent
    for _ in range(30):
        level *= rate
        extra += level
    return game["visits"] + extra, recent


def week_kind(games):
    """Classify the snapshot's week from the median log-slope and the
    median last-week / first-week daily ratio across all games.
    Returns the number of picks to make: 0 dead, 2 quiet, 4 normal,
    10 viral."""
    slopes = []
    ratios = []
    for game in games:
        days = game["daily"]
        if len(days) < 4:
            continue
        slope, _ = log_trend(despike(days))
        slopes.append(slope)
        half = len(days) // 2
        first = sum(days[:half]) or 1.0
        last = sum(days[half:])
        ratios.append(last / first)
    if not slopes:
        return 4
    med_slope = median(slopes)
    med_ratio = median(ratios)
    if med_slope < -0.008 and med_ratio < 0.95:
        return 0
    if med_slope < 0.005:
        return 2
    if med_slope < 0.02:
        return 4
    return 10


def score_game(game, clean, slope, projected):
    """Score one eligible game. Rewards a projection past 100k, a
    rising trend, a rising second week, steadiness, favorites and long
    sessions; penalises collapse and implausibly steep climbs."""
    visits = game["visits"]
    fav_rate = game["favorites"] / visits if visits > 0 else 0.0
    session = game["avg_session_min"]
    half = len(clean) // 2
    first = sum(clean[:half]) or 1.0
    last = sum(clean[half:])
    ratio = last / first
    mean = sum(clean) / len(clean) if clean else 0.0
    var = sum((d - mean) ** 2 for d in clean) / len(clean) if clean else 0.0
    steadiness = 1.0 / (1.0 + math.sqrt(var) / (mean + 1.0))
    age = game["days_since_release"]

    score = 0.0
    # Projection past 100k, on a log scale so a huge projection cannot
    # swamp every other signal: at most +3, at least -2.
    proj_term = math.log(max(projected, 1.0) / 100000.0)
    score += 2.0 * max(-1.0, min(proj_term, 1.5))
    # Trend, with the positive part capped: a slope above 0.25/day is
    # usually an artefact of a launch with leading zero days, not real
    # sustained growth, so it is penalised instead of rewarded.
    score += min(slope, 0.25) * 5.0
    # Second-week / first-week ratio, also log-capped: a launch with a
    # zero first week would otherwise score in the thousands.
    ratio_term = math.log(max(ratio, 0.01))
    score += 1.5 * max(-1.0, min(ratio_term, 1.5))
    score += steadiness * 1.0
    score += fav_rate * 10.0
    score += min(session, 30.0) / 30.0
    score += min(age, 60) / 60.0 * 0.2
    if slope < 0:
        score += slope * 4.0
    if slope > 0.25:
        score -= 12.0 * (slope - 0.25)
    return score


def rank_games(games):
    limit = week_kind(games)
    if limit == 0:
        return []
    scored = []
    for game in games:
        if game["visits"] >= 25000:
            continue
        days = game["daily"]
        if not days:
            continue
        raw_total = sum(days)
        if raw_total > 0 and max(days) > 0.5 * raw_total:
            continue  # carried by a single spike day
        clean = despike(days)
        slope, _ = log_trend(clean)
        projected, recent = project_total(game, clean, slope)
        if projected < 85000.0:
            continue
        if recent < 120.0:
            continue
        visits = game["visits"]
        fav_rate = game["favorites"] / visits if visits > 0 else 0.0
        if fav_rate < 0.03:
            continue
        if game["avg_session_min"] < 8.0:
            continue
        scored.append((score_game(game, clean, slope, projected),
                       game["id"]))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [game_id for _, game_id in scored[:limit]]


def read_game(raw):
    days = raw.get("daily_visits") or raw.get("daily") or []
    days = [float(d) for d in days]
    return {
        "id": str(raw.get("id", "")),
        "visits": int(raw.get("visits", 0) or 0),
        "favorites": int(raw.get("favorites", 0) or 0),
        "avg_session_min": float(raw.get("avg_session_min",
                                         raw.get("avg_session_minutes", 0))
                                 or 0),
        "days_since_release": int(raw.get("days_since_release", 1) or 1),
        "daily": days,
    }


def find_input():
    """Locate the snapshot: argv[1], else the first .in file under
    /input, else None (caller falls back to stdin)."""
    if len(sys.argv) > 1:
        return sys.argv[1]
    in_dir = "/input"
    if os.path.isdir(in_dir):
        for name in sorted(os.listdir(in_dir)):
            if name.endswith(".in"):
                return os.path.join(in_dir, name)
    return None


def main():
    path = find_input()
    if path:
        with open(path, "r", encoding="utf-8") as handle:
            snapshot = json.load(handle)
        case_id = os.path.splitext(os.path.basename(path))[0]
        out_dir = "/output"
    else:
        snapshot = json.load(sys.stdin)
        case_id = None
        out_dir = None
    games = [read_game(raw) for raw in snapshot.get("games", [])]
    answer = {"ranked": rank_games(games)}
    text = json.dumps(answer, separators=(",", ":"))
    if out_dir is not None:
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, case_id + ".out"), "w",
                  encoding="utf-8") as handle:
            handle.write(text + "\n")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
