"""Deterministic, causal location/scale models for the frozen experiment."""
import calendar
from collections import defaultdict
import math
import random
from datetime import date
from hashlib import sha256
from statistics import fmean

from ingest import HOUR, stable_json

HORIZON = 24
WARMUP = 168
MAX_ROWS = 160_000
TRAIN_PASSES = 4


def through(day):
    return calendar.timegm(date.fromisoformat(day).timetuple()) + 24 * HOUR


def clip(value, low, high):
    return max(low, min(high, value))


def prepare(rows):
    """Index by venue-close clock. Missing hours reset feature eligibility."""
    windows = {}
    log_close, cumulative_return2 = [0.], [0.]
    cumulative_price, cumulative_volume = [0.], [0.]
    consecutive = 0
    for i, row in enumerate(rows):
        close = math.log(row.close)
        previous = log_close[-1] if i else close
        contiguous = i > 0 and row.clock - rows[i - 1].clock == HOUR
        consecutive = consecutive + 1 if contiguous else 0
        log_close.append(close)
        cumulative_return2.append(cumulative_return2[-1] + (close - previous) ** 2)
        cumulative_price.append(cumulative_price[-1] + close)
        log_volume = math.log1p(row.volume)
        cumulative_volume.append(cumulative_volume[-1] + log_volume)
        if consecutive < WARMUP:
            continue
        tail = i + 1
        step = close - log_close[tail - 1]
        daily = close - log_close[tail - 24]
        weekly = close - log_close[tail - 168]
        v = math.sqrt(max((cumulative_return2[tail] - cumulative_return2[tail - 24]) / 24,
                          1e-10))
        average = (cumulative_price[tail] - cumulative_price[tail - 24]) / 24
        volume_surge = log_volume - (cumulative_volume[tail] - cumulative_volume[tail - 24]) / 24
        regime = 0 if v < .003 else (1 if v < .008 else 2)
        windows[row.clock] = (
            regime, clip(daily * 30, -3, 3), clip(weekly * 10, -3, 3),
            clip(step / v, -3, 3), clip((close - average) / (v * 4), -3, 3),
            clip(volume_surge, -3, 3), clip(v * 100, 0, 3),
        )
    return windows


def basis(window, hypothesis):
    _, daily, weekly, spike, distance, flow, vol = window
    if hypothesis == "continuation":
        return (1., daily, weekly, daily * flow, weekly * vol, flow)
    return (1., -spike, -distance, -spike * flow, -distance * vol, daily)


def group_samples(bars, windows, cutoff):
    groups = defaultdict(list)
    consumed = sha256()
    latest = 0
    for pair, asset in sorted(bars.items()):
        for i in range(WARMUP, len(asset) - HORIZON, 6):
            begin, end = asset[i], asset[i + HORIZON]
            if end.clock > cutoff:
                break
            window = windows[pair].get(begin.clock)
            if not window or end.clock - begin.clock != HORIZON * HOUR:
                continue
            group = (pair, date.fromordinal((begin.clock - 1) // 86400 + 719163).isoformat()[:7])
            label = clip(math.log(end.close / begin.close), -.25, .25)
            groups[group].append((begin.clock, window, label))
            consumed.update(stable_json([pair, begin.clock, end.clock, window, label]).encode())
            latest = max(latest, end.clock)
    if not 500 <= sum(map(len, groups.values())) <= MAX_ROWS:
        raise ValueError("training rows outside bounded sample range")
    return groups, consumed.hexdigest(), latest


def fit(groups, hypothesis, seed, identity, latest):
    rng = random.Random(seed)
    rows = []
    for _, samples in sorted(groups.items()):
        outcomes = [row[2] for row in samples]
        if hypothesis == "placebo":
            rng.shuffle(outcomes)
        for row, label in zip(samples, outcomes):
            regime = row[1][0]
            rows.append((regime, basis(row[1], hypothesis), label))
    weights = [[rng.uniform(-.004, .004) for _ in range(6)] for _ in range(3)]
    initial = [row.copy() for row in weights]
    counts = [0, 0, 0]
    losses = []
    for epoch in range(TRAIN_PASSES):
        rng.shuffle(rows)
        residuals = [[], [], []]
        for regime, features, outcome in rows:
            current = weights[regime]
            pred = sum(weight * x for weight, x in zip(current, features))
            error = pred - outcome
            rate = .018 / math.sqrt(1 + counts[regime] / 450)
            for j, value in enumerate(features):
                current[j] -= rate * (clip(error, -.12, .12) * value + .012 * current[j])
            counts[regime] += 1
            residuals[regime].append(error ** 2)
        losses.append(fmean(error for group in residuals for error in group))
    scale = [[], [], []]
    for regime, features, outcome in rows:
        loc = sum(weight * x for weight, x in zip(weights[regime], features))
        scale[regime].append((outcome - loc) ** 2)
    overall = math.sqrt(fmean(value for bucket in scale for value in bucket))
    return {
        "hypothesis": hypothesis, "seed": seed, "identity": identity, "latest_label_clock": latest,
        "weights": weights, "initial_weights": initial, "updates_per_regime": counts,
        "epoch_mse": losses, "sample_count": len(rows),
        "sigma": [max(.001, math.sqrt((sum(bucket) + 15 * overall ** 2) / (len(bucket) + 15)))
                  for bucket in scale],
    }


def predict(model, window):
    regime = window[0]
    location = sum(weight * x for weight, x in
                   zip(model["weights"][regime], basis(window, model["hypothesis"])))
    return location, model["sigma"][regime]


def target_for(method, model, window, index, costs):
    if method == "hold":
        return 9_000
    if method == "matched":
        return model["matched_bps"]
    if method == "scheduled":
        return 6_000 if (index // 72) % 3 != 2 else 0
    if window is None:
        return 0
    if method == "trend":
        return 7500 if window[2] > 0 and window[1] > 0 else 1500
    if method == "mean":
        return 7500 if window[4] < -0.55 else 1500
    loc, sigma = predict(model, window)
    friction = 2 * (costs["fee"] + costs["spread"] + costs["impact"] / 2) / 10_000
    confidence = (loc - friction) / sigma
    return int(9_000 * clip((confidence - .1) / .25, 0., 1.))
