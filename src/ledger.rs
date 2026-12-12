//! Balanced spot subledger. Each movement has equal debits and credits in its own asset.

pub type Amount = i128;

pub const QTY: Amount = 100_000_000;
pub const BPS: Amount = 10_000;
pub const RATE: Amount = 1_000_000;

#[derive(Clone, Copy, Debug)]
enum Account {
    Available,
    Reserved,
    Venue,
    Fees,
    Capital,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Side {
    Buy,
    Sell,
}

impl Side {
    pub fn code(self) -> &'static str {
        match self {
            Self::Buy => "buy",
            Self::Sell => "sell",
        }
    }
}

pub fn ceil_div(value: Amount, divisor: Amount) -> Amount {
    value.div_euclid(divisor) + Amount::from(value.rem_euclid(divisor) != 0)
}

pub fn notional(side: Side, price: Amount, quantity: Amount) -> Amount {
    match side {
        Side::Buy => ceil_div(price * quantity, QTY),
        Side::Sell => price * quantity / QTY,
    }
}

pub fn fee(gross: Amount, fee_bps: Amount) -> Amount {
    ceil_div(gross * fee_bps, BPS)
}

#[derive(Default)]
pub struct Ledger {
    quote: [Amount; 5],
    base: [Amount; 5],
}

impl Ledger {
    pub fn with_cash(initial: Amount) -> Self {
        let mut book = Self::default();
        Self::transfer(
            &mut book.quote,
            Account::Capital,
            Account::Available,
            initial,
        );
        book
    }

    fn transfer(balances: &mut [Amount; 5], from: Account, to: Account, quantity: Amount) {
        balances[from as usize] -= quantity;
        balances[to as usize] += quantity;
    }

    pub fn available(&self, side: Side) -> Amount {
        match side {
            Side::Buy => self.quote[0],
            Side::Sell => self.base[0],
        }
    }

    pub fn reserved(&self, side: Side) -> Amount {
        match side {
            Side::Buy => self.quote[1],
            Side::Sell => self.base[1],
        }
    }

    pub fn reserve(&mut self, side: Side, quantity: Amount) -> Result<(), &'static str> {
        if quantity <= 0 || quantity > self.available(side) || self.reserved(side) != 0 {
            return Err("invalid reserve");
        }
        let balances = match side {
            Side::Buy => &mut self.quote,
            Side::Sell => &mut self.base,
        };
        Self::transfer(balances, Account::Available, Account::Reserved, quantity);
        self.validate()
    }

    pub fn release(&mut self, side: Side) -> Result<(), &'static str> {
        let remainder = self.reserved(side);
        let balances = match side {
            Side::Buy => &mut self.quote,
            Side::Sell => &mut self.base,
        };
        Self::transfer(balances, Account::Reserved, Account::Available, remainder);
        self.validate()
    }

    pub fn settle(
        &mut self,
        side: Side,
        quantity: Amount,
        gross: Amount,
        fee: Amount,
    ) -> Result<(), &'static str> {
        if quantity <= 0 || fee < 0 || gross <= fee {
            return Err("invalid fill economics");
        }
        match side {
            Side::Buy if gross + fee <= self.reserved(side) => {
                Self::transfer(&mut self.quote, Account::Reserved, Account::Venue, gross);
                Self::transfer(&mut self.quote, Account::Reserved, Account::Fees, fee);
                Self::transfer(&mut self.base, Account::Venue, Account::Available, quantity);
            }
            Side::Sell if quantity <= self.reserved(side) => {
                Self::transfer(&mut self.base, Account::Reserved, Account::Venue, quantity);
                Self::transfer(
                    &mut self.quote,
                    Account::Venue,
                    Account::Available,
                    gross - fee,
                );
                Self::transfer(&mut self.quote, Account::Venue, Account::Fees, fee);
            }
            _ => return Err("fill exceeds reserve"),
        }
        self.validate()
    }

    pub fn snapshot(&self) -> [Amount; 8] {
        [
            self.quote[0],
            self.quote[1],
            self.base[0],
            self.base[1],
            self.quote[2],
            self.base[2],
            self.quote[3],
            self.quote[4],
        ]
    }

    pub fn position(&self) -> Amount {
        self.base[0] + self.base[1]
    }

    pub fn valuation(&self, price: Amount) -> Amount {
        self.quote[0] + self.quote[1] + self.position() * price / QTY
    }

    fn validate(&self) -> Result<(), &'static str> {
        if self.quote.iter().sum::<Amount>() != 0
            || self.base.iter().sum::<Amount>() != 0
            || self.quote[0..2]
                .iter()
                .chain(&self.base[0..2])
                .any(|v| *v < 0)
        {
            return Err("unbalanced journal");
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn settlement_preserves_both_currencies_through_partial_buy_and_sale() {
        let mut book = Ledger::with_cash(1_000_000);
        assert!(book.reserve(Side::Buy, 2_000_000).is_err());
        book.reserve(Side::Buy, 100_000).unwrap();
        assert!(book.settle(Side::Buy, QTY, 99_950, 100).is_err());
        book.settle(Side::Buy, QTY / 2, 45_000, 90).unwrap();
        assert_eq!(book.reserved(Side::Buy), 54_910);
        book.release(Side::Buy).unwrap();
        book.reserve(Side::Sell, QTY / 2).unwrap();
        book.settle(Side::Sell, QTY / 2, 48_000, 96).unwrap();
        book.release(Side::Sell).unwrap();
        assert_eq!(
            book.snapshot(),
            [1_002_814, 0, 0, 0, -3_000, 0, 186, -1_000_000]
        );
    }
}
