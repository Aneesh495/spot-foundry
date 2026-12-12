use crate::ledger::{ceil_div, fee, notional, Amount, Ledger, Side, BPS, QTY, RATE};
use crate::market::{MarketEvent, MarketState, Rules, HOLD_INVENTORY, TRACE_HEADER};
use std::io::{self, Write};

const PROTECTION: Amount = 500;

#[derive(Clone, Copy)]
struct Order {
    id: u64,
    side: Side,
    quantity: Amount,
    limit: Amount,
    ready_at: i64,
}

struct Record {
    action: &'static str,
    id: u64,
    side: &'static str,
    quantity: Amount,
    price: Amount,
    fee: Amount,
    capacity: Amount,
    reason: &'static str,
}

impl Record {
    fn observation(action: &'static str, reason: &'static str) -> Self {
        Self {
            action,
            id: 0,
            side: "",
            quantity: 0,
            price: 0,
            fee: 0,
            capacity: 0,
            reason,
        }
    }

    fn order(action: &'static str, order: Order, reason: &'static str) -> Self {
        Self {
            action,
            id: order.id,
            side: order.side.code(),
            quantity: order.quantity,
            price: order.limit,
            fee: 0,
            capacity: 0,
            reason,
        }
    }
}

fn failure(message: &'static str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, message)
}

pub struct Engine<'a, T> {
    rules: &'a Rules,
    writer: T,
    ledger: Ledger,
    last: Option<MarketEvent>,
    mark: (Amount, Amount),
    peak: Amount,
    halted: bool,
    pending: Option<Order>,
    next_id: u64,
}

impl<'a, T: Write> Engine<'a, T> {
    pub fn new(rules: &'a Rules, mut writer: T) -> io::Result<Self> {
        writeln!(writer, "{TRACE_HEADER}")?;
        Ok(Self {
            rules,
            writer,
            ledger: Ledger::with_cash(rules.initial),
            last: None,
            mark: (0, RATE),
            peak: rules.initial,
            halted: false,
            pending: None,
            next_id: 1,
        })
    }

    fn write(&mut self, event: MarketEvent, record: Record) -> io::Result<()> {
        let [q, qr, b, br, vq, vb, fq, cq] = self.ledger.snapshot();
        let (reference, rate) = self.mark;
        let equity = self.ledger.valuation(reference) * rate / RATE;
        writeln!(
            self.writer,
            "{},{},{},{},{},{},{},{},{q},{qr},{b},{br},{vq},{vb},{fq},{cq},{reference},{rate},{equity},{},{}",
            event.clock, event.sequence, record.action, record.id, record.side, record.quantity,
            record.price, record.fee, record.capacity, record.reason,
        )
    }

    fn cancel(&mut self, event: MarketEvent, reason: &'static str) -> io::Result<()> {
        if let Some(order) = self.pending.take() {
            self.ledger.release(order.side).map_err(failure)?;
            self.write(event, Record::order("cancel", order, reason))?;
        }
        Ok(())
    }

    fn buy_fits(&self, price: Amount, quantity: Amount) -> bool {
        let gross = notional(Side::Buy, price, quantity);
        let fee = fee(gross, self.rules.fee);
        let mark = self.mark.0;
        let new_position = (self.ledger.position() + quantity) * mark / QTY;
        let remaining_quote =
            self.ledger.available(Side::Buy) + self.ledger.reserved(Side::Buy) - gross - fee;
        gross + fee <= self.ledger.reserved(Side::Buy)
            && new_position * BPS <= (remaining_quote + new_position) * self.rules.exposure
    }

    fn buy_quantity(&self, price: Amount, quantity: Amount) -> Amount {
        let mut low = 0;
        let mut high = quantity / self.rules.lot;
        while low < high {
            let mid = (low + high + 1) / 2;
            if self.buy_fits(price, mid * self.rules.lot) {
                low = mid;
            } else {
                high = mid - 1;
            }
        }
        low * self.rules.lot
    }

    fn execute(&mut self, event: MarketEvent) -> io::Result<()> {
        let Some(order) = self.pending else {
            return Ok(());
        };
        if event.clock < order.ready_at {
            return Ok(());
        }
        let mut remaining = order.quantity;
        let mut available = 0;
        for (second, reason) in [(false, "top"), (true, "second")] {
            let (price, capacity) = self.rules.level(&event, order.side, second);
            available += capacity;
            let protected = match order.side {
                Side::Buy => price <= order.limit,
                Side::Sell => price >= order.limit,
            };
            if !protected || price <= 0 || remaining == 0 {
                continue;
            }
            let mut quantity = remaining.min(capacity);
            if order.side == Side::Buy {
                quantity = self.buy_quantity(price, quantity);
            }
            let gross = notional(order.side, price, quantity);
            let charged = fee(gross, self.rules.fee);
            if gross <= charged
                || (remaining == order.quantity
                    && gross < self.rules.minimum
                    && capacity >= remaining)
            {
                continue;
            }
            self.ledger
                .settle(order.side, quantity, gross, charged)
                .map_err(failure)?;
            remaining -= quantity;
            self.write(
                event,
                Record {
                    action: "fill",
                    id: order.id,
                    side: order.side.code(),
                    quantity,
                    price,
                    fee: charged,
                    capacity,
                    reason,
                },
            )?;
        }
        self.pending = None;
        self.ledger.release(order.side).map_err(failure)?;
        let mut record = Record::order(
            "close",
            order,
            match remaining {
                0 => "filled",
                _ if remaining < order.quantity => "partial_ioc",
                _ if available == 0 => "no_liquidity",
                _ => "price_or_risk",
            },
        );
        record.quantity = remaining;
        record.capacity = available;
        self.write(event, record)
    }

    fn submit(&mut self, event: MarketEvent) -> io::Result<()> {
        if self.pending.is_some() {
            return Ok(());
        }
        if event.target == HOLD_INVENTORY && !self.halted {
            return Ok(());
        }
        let reference = self.mark.0;
        let equity = self.ledger.valuation(reference);
        let target = if self.halted {
            0
        } else {
            event.target.min(self.rules.exposure)
        };
        let position = self.ledger.position();
        let desired = equity * target * QTY / (BPS * reference);
        let side = if desired > position {
            Side::Buy
        } else {
            Side::Sell
        };
        let max_turnover = equity * self.rules.turnover * QTY / (BPS * reference);
        let raw = (desired - position).abs().min(max_turnover);
        let limit = self.rules.round(
            match side {
                Side::Buy => ceil_div(reference * (BPS + PROTECTION), BPS),
                Side::Sell => reference * (BPS - PROTECTION) / BPS,
            },
            side,
        );
        let affordable = match side {
            Side::Buy if self.ledger.available(side) > 8 => {
                (self.ledger.available(side) - 8) * BPS * QTY / (limit * (BPS + self.rules.fee))
            }
            Side::Buy => 0,
            Side::Sell => self.ledger.available(side),
        };
        let quantity = raw.min(affordable) / self.rules.lot * self.rules.lot;
        if quantity == 0 || notional(side, reference, quantity) < self.rules.minimum {
            return Ok(());
        }
        let reserve = match side {
            Side::Buy => {
                let gross = notional(side, limit, quantity);
                gross + fee(gross, self.rules.fee) + 4
            }
            Side::Sell => quantity,
        };
        self.ledger.reserve(side, reserve).map_err(failure)?;
        let order = Order {
            id: self.next_id,
            side,
            quantity,
            limit,
            ready_at: event.clock + self.rules.latency * self.rules.interval(),
        };
        self.next_id += 1;
        self.pending = Some(order);
        self.write(
            event,
            Record::order(
                "submit",
                order,
                if self.halted { "risk_exit" } else { "target" },
            ),
        )
    }

    fn refresh_risk(&mut self, event: MarketEvent) -> io::Result<()> {
        let equity = self.ledger.valuation(self.mark.0) * self.mark.1 / RATE;
        self.peak = self.peak.max(equity);
        if !self.halted && equity * BPS <= self.peak * (BPS - self.rules.drawdown) {
            self.halted = true;
            self.cancel(event, "drawdown")?;
            self.write(event, Record::observation("halt", "drawdown"))?;
        }
        Ok(())
    }

    pub fn on_event(&mut self, event: MarketEvent) -> io::Result<()> {
        event.validate_mode(self.rules).map_err(failure)?;
        let gap = if let Some(previous) = self.last {
            if event == previous {
                return self.write(event, Record::observation("duplicate", "ignored"));
            }
            if previous.state == MarketState::Delisted {
                return Err(failure("event after terminal delisting"));
            }
            if event.clock <= previous.clock {
                return Err(failure(
                    "conflicting duplicate or out-of-order market event",
                ));
            }
            event.clock - previous.clock != self.rules.interval()
        } else {
            false
        };
        self.last = Some(event);
        if event.state == MarketState::Delisted {
            if self.mark.0 == 0 {
                return Err(failure("terminal delisting has no preceding reference"));
            }
            self.mark.0 = 0;
            self.cancel(event, "delisted")?;
            return self.write(event, Record::observation("mark", "delisted"));
        }
        if event.state == MarketState::Trading {
            self.mark = (event.reference, event.quote_rate);
        }
        if gap || event.state == MarketState::Stale {
            let reason = if gap { "sequence_gap" } else { "stale" };
            self.cancel(event, reason)?;
            self.refresh_risk(event)?;
            return self.write(event, Record::observation("mark", reason));
        }
        self.refresh_risk(event)?;
        self.execute(event)?;
        self.refresh_risk(event)?;
        self.submit(event)?;
        self.write(event, Record::observation("mark", "observed"))
    }

    pub fn finish(mut self) -> io::Result<()> {
        let event = self
            .last
            .ok_or_else(|| failure("stream contains no market events"))?;
        self.cancel(event, "end_of_input")?;
        self.writer.flush()
    }
}
