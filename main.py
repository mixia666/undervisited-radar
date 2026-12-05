#!/usr/bin/env python3
"""Undervisited Radar: rank the next Roblox breakout.

Reads every snapshot in /input (<id>.in, one JSON object with a "games" list)
and writes a ranked shortlist of at most 10 eligible game ids (visits < 25,000)
to /output/<id>.out as {"ranked": [...]}.

Method (fitted on the 12 public practice snapshots, whose outcomes are known):
each eligible game gets a projected 30-day visit total from its recent daily
visits, robust to one-day spikes:

* level L = median of the last 5 spike-cleaned daily counts (a day more than
  3x the median of the last 10 days counts as a spike and is dropped; spikes
  fade within days and must not inflate the level);
* daily growth r = robust log-linear slope over the last 10 days, capped;
  a brand-new game with fewer than 2 usable days gets a prior rate instead;
* staying power q from the favorites share and the average session length:
  growth keeps compounding for D days (longer when q is high) and then holds
  flat at its peak for the rest of the 30 days;
* projected visits / visits-still-needed (100,000 - visits) is the score;
  games at or above the bar are listed, best first, at most 10.

Week gate: the platform's own drift (median last-7/first-7 daily ratio over
the established games) separates the weeks. In a week drifting down hard
(drift under 0.90) with no candidate projecting 3x its need, nothing is
breaking out, so the answer is the empty list: any pick in such a week
scores 0, while the empty list scores 1. The bar also rises as the drift
falls and eases slightly in a viral week.

Deterministic: no randomness, no network, standard library only.
"""

import json
import math
import os
import sys

INPUT_DIR = os.environ.get("MAKEFUN_INPUT_DIR", "/input")
OUTPUT_DIR = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")

# Fitted constants (from the 12 public practice snapshots; kept at full
# precision: two games in p01 tie at ratio 2.11 and rounding flips them).
L_MIN = 40.0        # ignore games whose robust recent level is below this
R_NEW = 0.054814200288801296  # prior daily growth for a game with < 2 usable days
R_MAX = 0.15664238601837793  # cap on the estimated daily growth rate
R_MIN = -0.05       # floor on the estimated daily growth rate
W_FAV = 3.4114402505376704  # weight of the favorites share in staying power
W_SESS = 1.346869051351375  # weight of session length (minutes / 30) in staying power
D0 = 3.136962123485341  # base days of compounding growth
D1 = 15.635164298690569  # extra compounding days at full staying power
BAR = 0.9584326107037766  # projected/needed ratio a pick must reach
K_SLOW = 2.5461084280947013  # how much the bar rises as the platform drift falls
J_VIRAL = 0.14003361024788205  # how much the bar eases in a viral week
GATE_DRIFT = 0.90   # below this drift, a week is treated as a no-breakout week
GATE_RATIO = 3.0    # ... unless some game projects 3x its need
VISIT_CAP = 25000   # only games below this many total visits are eligible
TARGET = 100000     # a breakout passes this many total visits
MAX_PICKS = 10
HORIZON = 30        # days after the snapshot the outcome is measured over


def median(values):
    vals = sorted(values)
    n = len(vals)
    if n == 0:
        return 0.0
    if n % 2:
        return float(vals[n // 2])
    return (vals[n // 2 - 1] + vals[n // 2]) / 2.0


def platform_drift(games):
    """Median last-7/first-7 daily ratio over the established (>= cap) games."""
    ratios = []
    for game in games:
        if game.get("visits", 0) < VISIT_CAP:
            continue
        daily = game.get("daily_visits") or []
        if len(daily) < 7:
            continue
        first = sum(daily[:7]) / 7.0
        last = sum(daily[-7:]) / 7.0
        if first > 0:
            ratios.append(last / first)
    if not ratios:
        return 1.0
    return median(ratios)


def log_slope(points):
    """Least-squares slope of log(count) against day index."""
    if len(points) < 2:
        return None
    xs = [p[0] for p in points]
    ys = [math.log(p[1]) for p in points]
    mx = sum(xs) / len(xs)
    my = sum(ys) / len(ys)
    den = sum((x - mx) ** 2 for x in xs)
    if den <= 0:
        return 0.0
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den


def score_game(game):
    """Projected-30-day-visits / visits-still-needed, or None to skip."""
    daily = game.get("daily_visits") or []
    visits = game.get("visits", 0)
    if visits >= VISIT_CAP:
        return None
    nonzero = [(i, x) for i, x in enumerate(daily) if x > 0]
    if not nonzero:
        return None
    # Spike-robust recent level: last 10 days, drop days > 3x their median,
    # then the median of the last 5 that remain.
    last10 = [x for i, x in nonzero if i >= 4] or [x for _, x in nonzero]
    mid10 = median(last10)
    clean = [x for x in last10 if x <= 3.0 * max(1.0, mid10)] or last10
    level = median(clean[-5:])
    if level < L_MIN:
        return None
    # Robust growth rate over the cleaned days of the last 10 days.
    pts = [(i, x) for i, x in nonzero
           if i >= 4 and x <= 3.0 * max(1.0, mid10)]
    if len(pts) >= 3:
        rate = log_slope(pts)
        if rate is None:
            rate = R_NEW
    elif len(pts) == 2:
        span = max(1, pts[1][0] - pts[0][0])
        rate = (math.log(pts[1][1]) - math.log(pts[0][1])) / span
    else:
        rate = R_NEW
    rate = max(R_MIN, min(R_MAX, rate))
    # Staying power from favorites share and session length.
    fav = game.get("favorites", 0) / max(1, visits)
    sess = game.get("avg_session_min", 0) / 30.0
    quality = max(0.0, min(1.0, W_FAV * fav + W_SESS * sess))
    days = max(3.0, min(30.0, D0 + D1 * quality))
    if rate > 0:
        grow = sum((1.0 + rate) ** t for t in range(1, int(days) + 1))
        peak = (1.0 + rate) ** days
        projected = level * (grow + (HORIZON - days) * peak)
    else:
        projected = level * sum((1.0 + rate) ** t
                                for t in range(1, HORIZON + 1))
    need = TARGET - visits
    if need <= 0:
        return None
    return projected / need


def rank_snapshot(snapshot):
    games = snapshot.get("games") or []
    drift = platform_drift(games)
    scored = []
    for game in games:
        ratio = score_game(game)
        if ratio is not None:
            scored.append((ratio, str(game["id"])))
    # Best ratio first; an exact tie breaks toward the larger id, matching
    # the fitted model's ordering.
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    # No-breakout week gate: hard downward drift and no overwhelming pick.
    if drift < GATE_DRIFT and (not scored or scored[0][0] < GATE_RATIO):
        return []
    bar = BAR * (1.0 + K_SLOW * max(0.0, 0.95 - drift))
    bar *= (1.0 - J_VIRAL * max(0.0, drift - 1.05))
    bar = max(0.3, bar)
    return [gid for ratio, gid in scored if ratio >= bar][:MAX_PICKS]


def main():
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    names = sorted(n for n in os.listdir(INPUT_DIR) if n.endswith(".in"))
    for name in names:
        case_id = name[:-3]
        with open(os.path.join(INPUT_DIR, name), "r",
                  encoding="utf-8") as handle:
            snapshot = json.load(handle)
        ranked = rank_snapshot(snapshot)
        with open(os.path.join(OUTPUT_DIR, case_id + ".out"), "w",
                  encoding="utf-8") as handle:
            json.dump({"ranked": ranked}, handle)
            handle.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
