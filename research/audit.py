"""Independent reconciliation of unit accounting and market invariants."""
from collections import defaultdict
import csv
import gzip
import io
from itertools import groupby

from campaign import read_json
from ingest import HOUR, digest
from replay import BPS, INPUT_FIELDS, OBSERVED_FIELDS, QTY, RATE, call_engine, decode_trace, require, summarize


def ceiling(dividend, divisor):
    return -(-dividend // divisor)


def read_bounded_gzip(path, limit=64_000_000):
    with gzip.open(path, "rb") as stream:
        payload = stream.read(limit + 1)
    require(len(payload) <= limit, "decompressed evidence exceeds limit")
    return payload


def price_and_room(rule, market, side, level):
    direction = 1 if side == "buy" else -1
    tick, lot = rule["tick"], rule["lot"]
    if rule["mode"] == "observed":
        touch = "ask" if direction == 1 else "bid"
        field = touch + "_next" if level else touch
        size = market[field + "_size"]
        return market[field], size * rule["participation"] // (BPS * lot) * lot
    if rule["mode"] == "depth":
        return (market["ask" if direction == 1 else "bid"] + direction * tick * 3 * level,
                market["second" if level else "top"] // lot * lot)
    basis = rule["spread"] + rule["impact"] * level
    penalized = market["reference"] + direction * ceiling(market["reference"] * basis, BPS)
    limit = (ceiling(penalized, tick) if direction == 1 else penalized // tick) * tick
    lots = (market["volume"] * rule["participation"]) // (BPS * lot)
    return limit, (lots - lots // 2 if level else lots // 2) * lot


def audit_trace(inputs, trace, rule):
    book = {"capital": -rule["initial"], "cash": rule["initial"], "fee": 0,
            "venue_cash": 0, "position": 0, "venue_position": 0, "cq": 0, "cb": 0}
    active_order = None
    reader = csv.DictReader(io.StringIO(inputs.decode("ascii")))
    observed = rule["mode"] == "observed"
    interval = 1 if observed else HOUR
    require(reader.fieldnames == (OBSERVED_FIELDS if observed else INPUT_FIELDS), "bad input fields")
    journal = iter(groupby(decode_trace(trace), key=lambda row: row[0]))
    current_quote = 0, RATE
    marks = fills = 0
    previous = None
    order_serial = 0
    prior_equity = peak = rule["initial"]
    halted = False
    terminal = False
    for clock, sources in groupby(reader, key=lambda event: event["clock"]):
        market, extra = None, 0
        for event in sources:
            parsed = {name: int(value) for name, value in event.items()}
            if market is None:
                market = parsed
            else:
                require(market == parsed, "conflicting same-clock inputs")
                extra += 1
        clock = int(clock)
        seq = market["sequence"]
        number, rows = next(journal, (None, ()))
        require(number == clock and clock == (seq + 1) * interval, "trace chronology disagrees with inputs")
        gap = previous is not None and clock - previous != interval
        require(previous is None or clock > previous, "out-of-order inputs")
        previous = clock
        require(not terminal, "event after terminal delisting")
        terminal = market["active"] == 2
        trade_allowed = market["active"] == 1 and not gap
        if terminal:
            require(current_quote[0] > 0 and not any(market[key] for key in
                    ("reference", "volume", "target", *reader.fieldnames[5:9],
                     *reader.fieldnames[11:])),
                    "terminal marker has no preceding reference or carries a quote")
            current_quote = 0, current_quote[1]
        elif market["active"] == 1:
            current_quote = market["reference"], market["quote_rate"]
        mark_reason = ("delisted" if terminal else "sequence_gap" if gap
                       else "observed" if trade_allowed else "stale")
        reference, fx = current_quote
        prior_equity = (book["cash"] + book["cq"] +
                        (book["position"] + book["cb"]) * reference // QTY) * fx // RATE
        peak = max(peak, prior_equity)
        count = defaultdict(int)
        fill_levels = []
        for row in rows:
            _, sequence, action, oid, side, quantity, price, fee, *_, ref, rate, equity, cap, reason = row
            require(sequence == seq, "trace sequence mismatch")
            require((ref, rate) == current_quote, "mark used stale or unavailable reference")
            require(not count["mark"] or action == "duplicate" or
                    (action == "cancel" and reason == "end_of_input"), "work after valuation")
            if action in ("fill", "submit", "close"):
                require(trade_allowed, "execution during a quote outage or sequence gap")
            if action == "submit":
                require(active_order is None and oid == order_serial + 1 and
                        0 < quantity and quantity % rule["lot"] == 0 and price % rule["tick"] == 0,
                        "invalid order reservation")
                protection_mark = reference * (10_500 if side == "buy" else 9_500)
                expected_limit = (ceiling(protection_mark, BPS * rule["tick"]) if side == "buy"
                                  else protection_mark // (BPS * rule["tick"])) * rule["tick"]
                require(price == expected_limit, "price protection mismatch")
                quote_equity = (book["cash"] + book["cq"]
                                + (book["position"] + book["cb"]) * reference // QTY)
                require(halted or market["target"] >= 0, "unexpected order under inventory hold")
                adjusted_target = 0 if halted else min(market["target"], rule["exposure"])
                desired = quote_equity * adjusted_target * QTY // (reference * BPS)
                turnover = quote_equity * rule["turnover"] * QTY // (reference * BPS)
                delta = desired - book["position"]
                require(side == ("buy" if delta > 0 else "sell") and quantity <= abs(delta)
                        and quantity <= turnover, "target direction or turnover violation")
                available = book["cash"] if side == "buy" else book["position"]
                affordable = (max(0, available - 8) * BPS * QTY // (price * (BPS + rule["fee"]))
                              if side == "buy" else available)
                require(quantity == min(abs(delta), turnover, affordable) // rule["lot"] * rule["lot"],
                        "order amount cannot be reconstructed")
                minimum = (ceiling(reference * quantity, QTY) if side == "buy"
                           else reference * quantity // QTY)
                require(minimum >= rule["minimum"], "order below minimum notional")
                order_serial = oid
                active_order = {"id": oid, "side": side, "size": quantity, "left": quantity,
                                "limit": price, "submitted": clock}
                if side == "buy":
                    gross = ceiling(price * quantity, QTY)
                    value = gross + ceiling(gross * rule["fee"], BPS) + 4
                    book["cash"], book["cq"] = book["cash"] - value, value
                else:
                    book["position"], book["cb"] = book["position"] - quantity, quantity
            elif action == "fill":
                require(active_order and oid == active_order["id"] and side == active_order["side"],
                        "fill has no matching reservation")
                require(clock - active_order["submitted"] >= rule["latency"] * interval,
                        "unrealizable fill latency")
                require(reason in ("top", "second"), "unknown liquidity tier")
                level = int(reason == "second")
                require(not fill_levels or fill_levels[-1] < level, "liquidity tier reused or reordered")
                fill_levels.append(level)
                expected_price, room = price_and_room(rule, market, side, level)
                require(quantity > 0 and quantity % rule["lot"] == 0
                        and quantity <= min(room, active_order["left"]) and cap == room,
                        "fill exceeded independently priced capacity")
                require(price == expected_price and
                        (price <= active_order["limit"] if side == "buy" else price >= active_order["limit"]),
                        "fill execution price is unrealizable")
                gross = ceiling(price * quantity, QTY) if side == "buy" else price * quantity // QTY
                require(fee == ceiling(gross * rule["fee"], BPS) and gross > fee, "fill fee mismatch")
                book["fee"] += fee
                if side == "buy":
                    book["cq"] -= gross + fee
                    book["venue_cash"] += gross
                    book["position"] += quantity
                    book["venue_position"] -= quantity
                    base_mark = (book["position"] + book["cb"]) * reference // QTY
                    require(base_mark * BPS <= (book["cash"] + book["cq"] + base_mark) * rule["exposure"],
                            "buy exceeded exposure limit")
                else:
                    book["cb"] -= quantity
                    book["venue_position"] += quantity
                    book["cash"] += gross - fee
                    book["venue_cash"] -= gross
                active_order["left"] -= quantity
                fills += 1
            elif action in ("cancel", "close"):
                require(active_order and oid == active_order["id"] and side == active_order["side"]
                        and price == active_order["limit"], "order terminal state lacks a reservation")
                if action == "close":
                    require(quantity == active_order["left"] and
                            clock - active_order["submitted"] >= rule["latency"] * interval,
                            "closed before latency or incorrect remainder")
                    room = sum(price_and_room(rule, market, side, level)[1] for level in (0, 1))
                    require(cap == room, "close liquidity capacity differs")
                    expected_reason = ("filled" if not quantity else
                                       "partial_ioc" if quantity < active_order["size"] else
                                       "no_liquidity" if not room else "price_or_risk")
                    require(reason == expected_reason, "close reason differs")
                else:
                    require(quantity == active_order["size"], "canceled order quantity differs")
                    require(reason in ("end_of_input", "drawdown")
                            or reason == mark_reason and not trade_allowed,
                            "cancellation reason incompatible with input")
                active_order = None
                book["cash"] += book["cq"]
                book["position"] += book["cb"]
                book["cq"] = book["cb"] = 0
            elif action == "halt":
                require(reason == "drawdown" and not halted and
                        prior_equity * BPS <= peak * (BPS - rule["drawdown"]),
                        "drawdown trigger differs")
                halted = True
            elif action == "mark":
                require(reason == mark_reason, "mark status disagrees with clock")
                marks += 1
            else:
                require(action == "duplicate" and reason == "ignored", "unknown trace action")
            snapshot = (book["cash"], book["cq"], book["position"], book["cb"], book["venue_cash"],
                        book["venue_position"], book["fee"], book["capital"])
            require(row[8:16] == snapshot and min(snapshot[:4]) >= 0, "journal balance mismatch")
            require(sum(snapshot[i] for i in (0, 1, 4, 6, 7)) == 0 and
                    sum(snapshot[i] for i in (2, 3, 5)) == 0, "unbalanced spot currencies")
            expected_equity = (snapshot[0] + snapshot[1] + (snapshot[2] + snapshot[3]) *
                               reference // QTY) * fx // RATE
            require(equity == expected_equity, "mark-to-market equity mismatch")
            prior_equity = equity
            if action in ("cancel", "mark", "fill"):
                peak = max(peak, equity)
            count[action] += 1
        require(count["mark"] == 1 and count["duplicate"] == extra, "missing or extra clock observations")
    require(next(journal, None) is None and active_order is None, "unreconciled terminal order or trace")
    return {"marks": marks, "fills": fills}


def check_run(directory, binary, spec, expected_input=None):
    record = read_json(directory / "run.json")
    require(all(record[field] == value for field, value in spec.items()), "run protocol identity mismatch")
    require(read_json(directory / "process.json")["exit"] == 0, "recorded replay failed")
    inputs = read_bounded_gzip(directory / "input.csv.gz")
    trace = read_bounded_gzip(directory / "trace.csv.gz")
    require(record["input_sha256"] == digest(inputs) and record["trace_sha256"] == digest(trace),
            "trace or input identity mismatch")
    if expected_input is not None:
        require(inputs == expected_input, "input differs from trusted source")
    stats = audit_trace(inputs, trace, spec["rules"])
    regenerated = call_engine(binary, spec["rules"], inputs)
    require(regenerated.returncode == 0, "bounded replay failed")
    require(regenerated.stdout == trace, "bounded replay output mismatch")
    result = summarize(trace, spec["rules"]["initial"], "hourly" in record["result"])
    require(result == record["result"], "reported results differ from verified trace")
    require(result["counts"]["mark"] == stats["marks"] and
            result["counts"].get("fill", 0) == stats["fills"], "independent counters differ")
    return result
