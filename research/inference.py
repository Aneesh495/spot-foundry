"""Date-aligned portfolio inference and paired block bootstrap."""
import math
import random
from statistics import fmean, stdev



def portfolio_returns(assets, initial):
    if not math.isfinite(initial) or initial <= 0:
        raise ValueError("initial equity must be finite and positive")
    series = []
    for item in assets:
        daily = {}
        for clock, equity, _, _ in item["daily"]:
            day = (clock - 1) // 86400
            if day in daily:
                raise ValueError("duplicate portfolio equity day")
            daily[day] = equity
        series.append(daily)
    days = sorted(set().union(*(asset.keys() for asset in series)))
    if not days or any(set(days) != asset.keys() for asset in series):
        raise ValueError("portfolio series do not share a complete group index")
    prior = initial * len(series)
    returns = []
    for day in days:
        value = sum(asset[day] for asset in series)
        returns.append(value / prior - 1)
        prior = value
    return days, returns


def deviation(samples):
    return stdev(samples) if len(samples) > 1 else 0.


def sharpe(samples):
    sd = deviation(samples)
    return math.sqrt(365) * fmean(samples) / sd if sd else 0.


def inferences(samples, passive, indices):
    count = len(indices)
    sx = sy = sx2 = sy2 = 0.
    log_net = 0.
    for index in indices:
        x, y = samples[index], passive[index]
        sx += x
        sy += y
        sx2 += x * x
        sy2 += y * y
        log_net += math.log1p(x)
    sd_x = math.sqrt(max(0., (sx2 - sx * sx / count) / (count - 1)))
    sd_y = math.sqrt(max(0., (sy2 - sy * sy / count) / (count - 1)))
    difference = (sx / sd_x if sd_x else 0.) - (sy / sd_y if sd_y else 0.)
    return math.expm1(log_net), math.sqrt(365) * difference / count


def bootstrap(samples, passive, config, multiplicity):
    n = len(samples)
    if n != len(passive) or n < config["block_days"] * 4:
        raise ValueError("not enough grouped data for the declared bootstrap")
    rng = random.Random(config["seed"])
    width = config["block_days"]
    draws = []
    for _ in range(config["draws"]):
        indices = []
        while len(indices) < n:
            first = rng.randrange(n)
            indices.extend(range(first, first + min(width, n - len(indices))))
        draws.append(inferences(samples, passive, [i % n for i in indices]))
    rank = math.floor((len(draws) - 1) * config["alpha"] / (2 * multiplicity))
    ordered = [sorted(column) for column in zip(*draws)]
    net, excess = inferences(samples, passive, range(n))
    return {
        "net": net, "net_lower": ordered[0][rank], "sharpe": sharpe(samples),
        "passive_sharpe": sharpe(passive), "excess_sharpe": excess,
        "excess_lower": ordered[1][rank], "realized_daily_vol": deviation(samples),
        "passive_daily_vol": deviation(passive), "days": n,
        "adjusted_tail_probability": config["alpha"] / (2 * multiplicity),
        "positive_criteria": min(net, excess, ordered[0][rank], ordered[1][rank]) > 0,
    }
