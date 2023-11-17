use crate::ledger::{ceil_div, Amount, Side, BPS};
use std::str::FromStr;

pub const HOUR: i64 = 3600;
pub const INPUT_HEADER: &str =
    "clock,sequence,reference,volume,quote_rate,bid,ask,top,second,active,target";
pub const TRACE_HEADER: &str = "clock,sequence,action,id,side,quantity,price,fee,available_quote,reserved_quote,available_base,reserved_base,venue_quote,venue_base,fee_quote,capital_quote,reference,quote_rate,equity,capacity,reason";

#[derive(Clone, Copy, Eq, PartialEq)]
pub enum Mode {
    Conservative,
    Depth,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum MarketState {
    Stale,
    Trading,
    Delisted,
}

pub const HOLD_INVENTORY: Amount = -1;

pub struct Rules {
    pub mode: Mode,
    pub initial: Amount,
    pub tick: Amount,
    pub lot: Amount,
    pub minimum: Amount,
    pub fee: Amount,
    pub spread: Amount,
    pub impact: Amount,
    pub participation: Amount,
    pub latency: i64,
    pub exposure: Amount,
    pub drawdown: Amount,
    pub turnover: Amount,
}

fn bounded(value: &str, low: Amount, high: Amount) -> Result<Amount, &'static str> {
    let integer = value.parse().map_err(|_| "invalid numerical field")?;
    if integer < low || integer > high {
        return Err("numerical field outside documented bounds");
    }
    Ok(integer)
}

impl Rules {
    pub fn parse(values: &[String]) -> Result<Self, &'static str> {
        if values.len() != 13 {
            return Err("expected mode, initial, tick, lot, minimum, fee, spread, impact, participation, latency, exposure, drawdown, turnover");
        }
        Ok(Self {
            mode: match values[0].as_str() {
                "conservative" => Mode::Conservative,
                "depth" => Mode::Depth,
                _ => return Err("invalid execution mode"),
            },
            initial: bounded(&values[1], 1, 1_000_000_000_000_000)?,
            tick: bounded(&values[2], 1, 1_000_000)?,
            lot: bounded(&values[3], 1, 100_000_000)?,
            minimum: bounded(&values[4], 1, 1_000_000_000_000)?,
            fee: bounded(&values[5], 0, 500)?,
            spread: bounded(&values[6], 1, 500)?,
            impact: bounded(&values[7], 0, 500)?,
            participation: bounded(&values[8], 1, 500)?,
            latency: bounded(&values[9], 1, 12)? as i64,
            exposure: bounded(&values[10], 1, BPS)?,
            drawdown: bounded(&values[11], 1, BPS)?,
            turnover: bounded(&values[12], 1, BPS)?,
        })
    }

    pub fn round(&self, price: Amount, side: Side) -> Amount {
        self.tick
            * match side {
                Side::Buy => ceil_div(price, self.tick),
                Side::Sell => price / self.tick,
            }
    }

    pub fn level(&self, event: &MarketEvent, side: Side, second: bool) -> (Amount, Amount) {
        match self.mode {
            Mode::Depth => {
                let best = match side {
                    Side::Buy => event.ask,
                    Side::Sell => event.bid,
                };
                let distance = if second { self.tick * 3 } else { 0 };
                let price = match side {
                    Side::Buy => best + distance,
                    Side::Sell => best - distance,
                };
                let size = if second { event.second } else { event.top };
                (price, size / self.lot * self.lot)
            }
            Mode::Conservative => {
                let impact = if second { self.impact } else { 0 };
                let adjustment = ceil_div(event.reference * (self.spread + impact), BPS);
                let adjusted = match side {
                    Side::Buy => event.reference + adjustment,
                    Side::Sell => event.reference - adjustment,
                };
                let total_lots = event.volume * self.participation / BPS / self.lot;
                let first = total_lots / 2;
                let lots = if second { total_lots - first } else { first };
                (self.round(adjusted, side), lots * self.lot)
            }
        }
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct MarketEvent {
    pub clock: i64,
    pub sequence: i64,
    pub reference: Amount,
    pub volume: Amount,
    pub quote_rate: Amount,
    pub bid: Amount,
    pub ask: Amount,
    pub top: Amount,
    pub second: Amount,
    pub state: MarketState,
    pub target: Amount,
}

impl FromStr for MarketEvent {
    type Err = &'static str;

    fn from_str(raw: &str) -> Result<Self, Self::Err> {
        let fields: Vec<_> = raw.split(',').collect();
        if fields.len() != 11 {
            return Err("expected eleven comma-separated fields");
        }
        let event = Self {
            clock: bounded(fields[0], HOUR.into(), 4_102_444_800)? as i64,
            sequence: bounded(fields[1], 0, 1_140_000)? as i64,
            reference: bounded(fields[2], 0, 1_000_000_000_000)?,
            volume: bounded(fields[3], 0, 1_000_000_000_000_000_000)?,
            quote_rate: bounded(fields[4], 100_000, 2_000_000)?,
            bid: bounded(fields[5], 0, 1_000_000_000_000)?,
            ask: bounded(fields[6], 0, 1_000_000_000_000)?,
            top: bounded(fields[7], 0, 1_000_000_000_000_000_000)?,
            second: bounded(fields[8], 0, 1_000_000_000_000_000_000)?,
            state: match fields[9] {
                "0" => MarketState::Stale,
                "1" => MarketState::Trading,
                "2" => MarketState::Delisted,
                _ => return Err("unsupported market state"),
            },
            target: bounded(fields[10], HOLD_INVENTORY, BPS)?,
        };
        if event.clock != (event.sequence + 1) * HOUR {
            return Err("clock does not agree with sequence");
        }
        Ok(event)
    }
}

impl MarketEvent {
    pub fn validate_mode(self, rules: &Rules) -> Result<(), &'static str> {
        if self.state == MarketState::Delisted {
            if self.reference == 0
                && self.volume == 0
                && self.bid == 0
                && self.ask == 0
                && self.top == 0
                && self.second == 0
                && self.target == 0
            {
                return Ok(());
            }
            return Err("delisting marker must have no price, liquidity or target");
        }
        if self.reference == 0 {
            return Err("nonterminal market event has no reference");
        }
        match rules.mode {
            Mode::Conservative
                if self.bid == 0 && self.ask == 0 && self.top == 0 && self.second == 0 =>
            {
                Ok(())
            }
            Mode::Depth
                if self.bid > rules.tick * 3
                    && self.bid < self.reference
                    && self.reference < self.ask
                    && self.bid % rules.tick == 0
                    && self.ask % rules.tick == 0 =>
            {
                Ok(())
            }
            _ => Err("liquidity fields do not agree with execution mode"),
        }
    }
}
