//! What model calls cost. Providers change their prices and few of them say
//! what a call came to, so the operator writes the prices down.

use std::collections::HashMap;

/// The tokens of one model call, each counted once.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct Used {
    pub input: u64,
    pub output: u64,
    /// Read from the provider's cache, and written to it.
    pub cached: u64,
    pub written: u64,
}

impl Used {
    pub fn total(&self) -> u64 {
        self.input + self.output + self.cached + self.written
    }
}

/// Dollars for a million tokens, by model: read, written by the model, and
/// read from and written to the cache.
#[derive(Debug, Clone, Default)]
pub struct Prices(HashMap<String, [f64; 4]>);

impl Prices {
    /// `model=read/written`, separated by commas, with the two prices of the
    /// cache after them where they differ from reading.
    pub fn parse(text: &str) -> Result<Self, String> {
        let mut out = HashMap::new();
        for entry in text.split(',').map(str::trim).filter(|e| !e.is_empty()) {
            let wrong = || format!("{entry:?} is not a price. Write model=1/5, in dollars for a million tokens read and written, or model=1/5/0.1/1.25 with the cache");
            let (model, prices) = entry.rsplit_once('=').ok_or_else(wrong)?;
            let p: Vec<f64> = prices.split('/').map(|n| n.trim().parse().ok().filter(|n: &f64| n.is_finite() && *n >= 0.0)).collect::<Option<_>>().ok_or_else(wrong)?;
            let all = match p[..] {
                [read, written] => [read, written, read, read],
                [read, written, cached, stored] => [read, written, cached, stored],
                _ => return Err(wrong()),
            };
            out.insert(model.trim().to_string(), all);
        }
        Ok(Self(out))
    }

    /// Billionths of a dollar, or `None` for a model without a price.
    pub fn cost(&self, model: &str, used: Used) -> Option<u64> {
        let p = self.0.get(model)?;
        let dollars_per_million = used.input as f64 * p[0] + used.output as f64 * p[1] + used.cached as f64 * p[2] + used.written as f64 * p[3];
        // Rounded up, so that a limit is never passed by rounding.
        Some((dollars_per_million * 1000.0).ceil() as u64)
    }

    pub fn is_empty(&self) -> bool {
        self.0.is_empty()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_call_is_priced_by_what_it_read_and_wrote() {
        let prices = Prices::parse("big = 2/10, vendor/small=1/5/0.1/1.25").unwrap();
        let used = Used { input: 1000, output: 100, cached: 10_000, written: 200 };
        assert_eq!(prices.cost("big", used), Some(2_000_000 + 1_000_000 + 20_000_000 + 400_000));
        assert_eq!(prices.cost("vendor/small", used), Some(1_000_000 + 500_000 + 1_000_000 + 250_000));
        assert_eq!(prices.cost("other", used), None);
        for bad in ["big", "big=1", "big=1/-2", "big=a/b", "big=1/2/3", "big=NaN/1"] {
            assert!(Prices::parse(bad).is_err(), "{bad}");
        }
    }
}
