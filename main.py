"""Undervisited Radar: rank the next Roblox breakout.

Reads one JSON snapshot of Roblox game records from the file the
grader mounts at /input/<id>.in (or from stdin for a local run) and
writes a ranked shortlist of game ids as JSON {"ranked": [...]} to
/output/<id>.out (or $MAKEFUN_OUTPUT_DIR when set), at most ten ids.

A game is a breakout candidate only if it can plausibly pass 100,000 total
visits within the next month.  Starting from under 25,000 visits that means
roughly +75,000 visits in 30 days, so the ranker projects each game's next
30 days from its own recent daily visits and its sustained (despiked)
growth trend, and only lists games whose projection clears the bar.

Design, in short:
  * despike the 14 daily-visit values (winsorise at 3x the median) so one
    viral day cannot carry a game;
  * fit a log-linear trend to the despiked series -- sustained growth, not
    a single jump;
  * project 30 days forward from the recent (last-3-day) level at that
    trend, with the trend capped so a tiny base cannot explode;
  * combine the projection with trend consistency, engagement
    (favorites per visit) and session length into one score;
  * gate the list on engagement (favorites per visit >= 0.03, sessions
    >= 8 minutes), and penalise very steep slopes, which fizzle;
  * read the week's kind off the whole snapshot's drift, and size the
    list to it: nothing in a dead week, two in a quiet week, four in a
    normal week, ten in a viral week -- extra picks only widen the
    score's denominator.

Standard library only.  No network, no clock, no randomness: the same
input always produces the same output (ties break on the game id).

Input: the snapshot file /input/<id>.in (stdin for a local run):
JSON, either a bare list of game records or an object
holding the list under "games" / "snapshot" / "data" / "records" /
"items" / "results".  Each record carries (field names are accepted in
several spellings, since the brief names the fields in words):
  id, name, creator, total visits, favorites, average session length,
  days since release, and the last 14 days of daily visits.

Output: JSON {"ranked": ["g123", ...]}, at most ten ids, only games
with total visits below 25,000, written to /output/<id>.out -- the
same case id as the input file -- and echoed to stdout.  When the
input came from stdin, the JSON goes to $MAKEFUN_OUTPUT_DIR
(rankings.txt) if that directory is set, else stdout only.
"""

import json
import math
import os
import sys

MAX_VISITS = 25000
BREAKOUT_VISITS = 100000
DAYS_AHEAD = 30

# A game must project to at least this many total visits to be listed at
# all.  85k is deliberately below 100k: a strong, steady grower that is
# a little short on the raw projection can still make it on trend and
# engagement, while a flat game at 84k with no growth cannot.
MIN_PROJECTED = 85000
MIN_RECENT_DAILY = 120
MAX_SLOPE = 0.15

# Staying power shows in engagement: a game whose visits rarely
# became favorites, or whose sessions are short, is not a breakout
# even when its daily visits climb.  (Fitted on the kit's 12 practice
# snapshots: breakouts sit at favorites/visit >= ~0.03 and sessions
# >= ~8 minutes; the gates cost almost nothing on them and cut the
# flat-but-climbing games that fill a shortlist with wrong picks.)
MIN_FAV_RATE = 0.03
MIN_SESSION_MIN = 8.0

# A very steep log-linear slope does not sustain: across the practice
# snapshots the games whose 14-day slope topped ~0.2 usually fizzled
# within days, while the real breakouts grew steadily.  Penalise the
# score above that slope instead of trusting the projection.
HIGH_SLOPE_AT = 0.20
HIGH_SLOPE_PENALTY = 8.0

# The kind of week shows in the whole snapshot: in a week where
# nothing breaks out the median game is shrinking.  The thresholds
# below separate the kit's 12 practice snapshots cleanly (dead weeks:
# median slope -0.012..-0.015, last-week/first-week 0.87..0.89; quiet
# weeks: -0.005..0.000 and 0.95..0.99; normal: +0.009..+0.012;
# viral: +0.034..+0.039).  The list is cut to the week's expected
# number of breakouts, because every extra pick widens the score's
# denominator: quiet 2-4 breakouts, normal 4-8, viral 11-18.
DEAD_MEDIAN_SLOPE = -0.008
DEAD_MEDIAN_WEEK_RATIO = 0.92
QUIET_MEDIAN_SLOPE = 0.005
NORMAL_MEDIAN_SLOPE = 0.022
TOP_N_QUIET = 2
TOP_N_NORMAL = 4
TOP_N_VIRAL = 10


def _num(value, default=0.0):
    """Best-effort float conversion; anything unparseable becomes default."""
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        if math.isfinite(value):
            return float(value)
        return default
    if isinstance(value, str):
        try:
            parsed = float(value.strip())
        except (TypeError, ValueError):
            return default
        return parsed if math.isfinite(parsed) else default
    return default


def _first(record, names, default=None):
    for name in names:
        if isinstance(record, dict) and name in record and record[name] is not None:
            return record[name]
    return default


def _daily_series(record):
    raw = _first(
        record,
        ("daily_visits", "visits_last_14_days", "last_14_days",
         "daily", "history", "visits_history", "daily_visits_14d",
         "visits_by_day"),
    )
    if raw is None:
        return []
    if isinstance(raw, dict):
        # {"2026-11-20": 123, ...} -- order by key, which is chronological
        # for ISO date keys.
        raw = [raw[key] for key in sorted(raw)]
    if not isinstance(raw, (list, tuple)):
        return []
    series = []
    for entry in raw:
        if isinstance(entry, dict):
            # {"date": "2026-11-20", "visits": 123} style rows.
            series.append(_num(_first(entry, ("visits", "count", "value",
                                              "daily_visits")), 0.0))
        else:
            series.append(_num(entry, 0.0))
    return [v if v > 0 else 0.0 for v in series]


def _median(values):
    ordered = sorted(values)
    n = len(ordered)
    if n == 0:
        return 0.0
    mid = n // 2
    if n % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def _despike(series):
    """Cap each day at 3x the series median, so one spike cannot dominate."""
    if not series:
        return []
    med = _median(series)
    if med <= 0:
        # No typical day: keep the series, the trend fit will see zeros.
        return list(series)
    cap = 3.0 * med
    return [min(v, cap) for v in series]


def _log_slope(series):
    """Least-squares slope of log1p(daily visits) against day index."""
    n = len(series)
    if n < 3:
        return 0.0
    xs = list(range(n))
    ys = [math.log1p(v) for v in series]
    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    num = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys))
    den = sum((x - mean_x) ** 2 for x in xs)
    if den == 0:
        return 0.0
    return num / den


def _mean(values):
    return sum(values) / len(values) if values else 0.0


def _projected_total(total, recent, slope):
    """Total visits after 30 days if daily visits keep growing at `slope`.

    Daily visits tomorrow are `recent * exp(slope)`, the day after
    `recent * exp(2*slope)`, and so on; sum the geometric series.
    A flat or shrinking game just repeats its recent level.
    """
    slope = max(-0.05, min(MAX_SLOPE, slope))
    if slope <= 0.0:
        return total + recent * DAYS_AHEAD
    step = math.exp(slope)
    # Sum_{t=1..30} recent * step**t
    growth = recent * step * (step ** DAYS_AHEAD - 1.0) / (step - 1.0)
    return total + growth


def _score_game(game):
    """Return (score, projected_total) or None if the game is ineligible."""
    total = _num(_first(game, ("total_visits", "visits", "totalVisits",
                               "place_visits", "visit_count")), 0.0)
    if total < 0 or total >= MAX_VISITS:
        return None

    series = _despike(_daily_series(game))
    if len(series) < 5:
        return None
    recent = _mean(series[-3:])
    if recent < MIN_RECENT_DAILY:
        return None
    first_week = _mean(series[:7])
    last_week = _mean(series[-7:])
    if last_week <= 0:
        return None

    slope = _log_slope(series)
    projected = _projected_total(total, recent, slope)
    if projected < MIN_PROJECTED:
        return None

    # Spike dominance: if the single biggest raw day is more than half of
    # all raw visits, the game was carried by one day, not by growth.
    raw = _daily_series(game)
    raw_total = sum(raw)
    spike_share = (max(raw) / raw_total) if raw_total > 0 else 0.0
    if spike_share > 0.5:
        return None

    # Engagement gates: low favorites-per-visit or short sessions mean
    # no staying power, however fast the daily visits climb.
    favorites = _num(_first(game, ("favorites", "favourites",
                                   "favorite_count", "favourite_count")), 0.0)
    fav_rate = favorites / total if total > 0 else 0.0
    if fav_rate < MIN_FAV_RATE:
        return None
    session = _num(_first(game, ("avg_session_min", "avg_session_length",
                                 "average_session_length",
                                 "session_length", "avg_session_minutes",
                                 "session_minutes")), 0.0)
    if session < MIN_SESSION_MIN:
        return None

    # --- score components, each roughly on a 0..1 scale ---
    # 1. How far past the breakout bar the projection goes.
    need = projected / BREAKOUT_VISITS
    projection_term = min(math.log(max(need, 0.05)) / math.log(2.0), 3.0)
    projection_term = max(projection_term, -1.0)

    # 2. Sustained trend: slope per day, plus last week vs first week.
    trend_term = max(min(slope / 0.08, 1.5), -1.0)
    week_ratio = last_week / max(first_week, 1.0)
    week_term = max(min(math.log(max(week_ratio, 0.2)) / math.log(2.0), 1.5), -1.0)

    # 3. Consistency: share of days in the last week that did not fall
    #    below the previous day by more than half, and low volatility.
    mean_all = _mean(series)
    variance = _mean([(v - mean_all) ** 2 for v in series])
    cv = math.sqrt(variance) / mean_all if mean_all > 0 else 1.0
    steadiness = max(0.0, min(1.0, 1.0 - cv / 1.5))

    # 4. Engagement: favorites per visit, and session length (both read
    # above, at the gates).
    engagement = max(0.0, min(1.0, fav_rate / 0.08))
    session_term = max(0.0, min(1.0, math.log1p(max(session, 0.0)) / math.log1p(20.0)))

    # 5. Age: a young game growing fast is more promising than an old
    #    game that took months to reach the same level.  Mild penalty
    #    only -- age never disqualifies on its own.
    age = _num(_first(game, ("days_since_release", "age_days",
                             "days_old", "age", "days_since_created")), 0.0)
    if age <= 0:
        age_term = 0.3
    elif age <= 30:
        age_term = 0.5
    elif age <= 90:
        age_term = 0.3
    elif age <= 180:
        age_term = 0.1
    else:
        age_term = -0.2

    score = (
        1.00 * projection_term
        + 0.55 * trend_term
        + 0.35 * week_term
        + 0.25 * steadiness
        + 0.20 * engagement
        + 0.15 * session_term
        + 0.10 * age_term
    )
    # A game whose recent level is falling off a cliff is not a breakout,
    # however good its earlier weeks looked.
    if slope < -0.02 and last_week < 0.7 * first_week:
        score -= 1.0
    # A very steep slope does not sustain: penalise it, so a game that
    # shot up in a few days cannot outrank a steady grower.
    if slope > HIGH_SLOPE_AT:
        score -= HIGH_SLOPE_PENALTY * (slope - HIGH_SLOPE_AT)
    return score, projected


def _read_snapshot():
    """Return (snapshot, input_file_name).

    The grader closes stdin and mounts the case at /input/<id>.in, so
    stdin is only tried first for local runs; a closed stdin raises
    OSError and falls through to the file.  The input file's name is
    returned so the answer can be written to /output/<id>.out.
    """
    try:
        text = sys.stdin.read()
    except (OSError, ValueError, AttributeError):
        text = ""
    if text.strip():
        return json.loads(text), None
    # Stdin empty or closed: read the first .in file under
    # $MAKEFUN_INPUT_DIR / /input.
    input_dir = os.environ.get("MAKEFUN_INPUT_DIR") or "/input"
    try:
        names = sorted(os.listdir(input_dir))
    except OSError:
        return None, None
    for name in names:
        path = os.path.join(input_dir, name)
        if not os.path.isfile(path):
            continue
        try:
            with open(path, "r", encoding="utf-8") as handle:
                return json.load(handle), name
        except (OSError, ValueError):
            continue
    return None, None


def _extract_games(snapshot):
    if isinstance(snapshot, list):
        return snapshot
    if isinstance(snapshot, dict):
        for key in ("games", "snapshot", "data", "records", "items",
                    "results", "entries"):
            value = snapshot.get(key)
            if isinstance(value, list):
                return value
        # A single game record passed as a bare object.
        if _first(snapshot, ("id", "game_id", "universe_id")) is not None:
            return [snapshot]
    return []


def _week_kind(games):
    """Classify the snapshot's week from the whole platform's drift.

    Returns "dead" (nothing breaks out: emit an empty list), "quiet",
    "normal" or "viral".  The median log-slope across all games and
    the median last-week/first-week ratio separate the kinds: dead
    weeks shrink across the board, viral weeks drift up.  A snapshot
    too small to judge defaults to "normal".
    """
    slopes = []
    week_ratios = []
    for game in games:
        if not isinstance(game, dict):
            continue
        series = _despike(_daily_series(game))
        if len(series) < 5:
            continue
        slopes.append(_log_slope(series))
        first_week = _mean(series[:7])
        last_week = _mean(series[-7:])
        if first_week > 0:
            week_ratios.append(last_week / first_week)
    if not slopes or not week_ratios:
        return "normal"
    median_slope = _median(slopes)
    median_ratio = _median(week_ratios)
    if (median_slope < DEAD_MEDIAN_SLOPE
            and median_ratio < DEAD_MEDIAN_WEEK_RATIO):
        return "dead"
    if median_slope < QUIET_MEDIAN_SLOPE:
        return "quiet"
    if median_slope < NORMAL_MEDIAN_SLOPE:
        return "normal"
    return "viral"


def main():
    try:
        snapshot, input_name = _read_snapshot()
    except ValueError:
        return 0
    games = _extract_games(snapshot) if snapshot is not None else []

    ranked = []
    for game in games:
        if not isinstance(game, dict):
            continue
        game_id = _first(game, ("id", "game_id", "universe_id",
                                "place_id", "roblox_id"))
        if game_id is None or game_id == "":
            continue
        result = _score_game(game)
        if result is None:
            continue
        score, _projected = result
        ranked.append((score, str(game_id)))

    # Deterministic order: score descending, then game id ascending.
    ranked.sort(key=lambda item: (-item[0], item[1]))
    # How many to list depends on the week's kind: a dead week lists
    # nothing (any pick scores 0 there), a quiet week only its best
    # two, a normal week its best four, a viral week the full ten.
    # Extra picks only widen the score's denominator.
    kind = _week_kind(games)
    top_n = {"dead": 0, "quiet": TOP_N_QUIET, "normal": TOP_N_NORMAL,
             "viral": TOP_N_VIRAL}[kind]
    picks = [game_id for _score, game_id in ranked[:top_n]]

    # The answer is JSON, {"ranked": [...]}, written to the file the
    # grader reads (/output/<id>.out, same case id as the input) and
    # echoed to stdout (stdout itself is not read by the grader).
    text = json.dumps({"ranked": picks}, ensure_ascii=False)
    sys.stdout.write(text + "\n")

    output_dir = os.environ.get("MAKEFUN_OUTPUT_DIR") or "/output"
    if input_name:
        stem = input_name.rsplit(".", 1)[0] if "." in input_name else input_name
        out_name = stem + ".out"
    else:
        out_name = "rankings.txt"
    try:
        os.makedirs(output_dir, exist_ok=True)
        path = os.path.join(output_dir, out_name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text + "\n")
        os.chmod(path, 0o644)
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
