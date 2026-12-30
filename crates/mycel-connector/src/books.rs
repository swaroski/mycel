//! What a bookkeeping program can be asked for: a fixed list of actions,
//! each with typed arguments. There is no way to send a command, a query or
//! the name of a file.
//!
//! A program is added by writing [`Books`] for it. What is special about one
//! program stays in its own file.
//!
//! The types below have no place for a tax number, a bank account or anything
//! about employees, so those cannot leave the computer by accident.

use chrono::NaiveDate;
use serde::{Deserialize, Deserializer, Serialize, Serializer};
use serde_json::{Value, json};

/// The most rows that one search returns.
pub const MAX_FOUND: usize = 50;

/// An exact number with `PLACES` digits after the point.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Default)]
pub struct Decimal<const PLACES: u32>(pub i64);
pub type Money = Decimal<2>;
pub type Quantity = Decimal<4>;

impl<const PLACES: u32> Decimal<PLACES> {
    fn parse(text: &str) -> Option<Self> {
        let (minus, digits) = text.strip_prefix('-').map_or((false, text), |rest| (true, rest));
        let (whole, part) = digits.split_once('.').unwrap_or((digits, ""));
        let part = part.trim_end_matches('0');
        let plain = |s: &str| s.bytes().all(|b| b.is_ascii_digit());
        if whole.is_empty() || whole.len() > 10 || part.len() > PLACES as usize || !plain(whole) || !plain(part) {
            return None;
        }
        let all: i64 = format!("{whole}{part:0<width$}", width = PLACES as usize).parse().ok()?;
        Some(Self(if minus { -all } else { all }))
    }
}

impl<'de, const PLACES: u32> Deserialize<'de> for Decimal<PLACES> {
    fn deserialize<D: Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        let number = serde_json::Number::deserialize(d)?;
        Self::parse(&number.to_string()).ok_or_else(|| serde::de::Error::custom(format!("{number} is not a number with at most {PLACES} digits after the point")))
    }
}

impl<const PLACES: u32> Serialize for Decimal<PLACES> {
    fn serialize<S: Serializer>(&self, s: S) -> Result<S::Ok, S::Error> {
        // At most 14 digits, which this holds and prints exactly.
        s.serialize_f64(self.0 as f64 / 10f64.powi(PLACES as i32))
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Party {
    pub id: String,
    pub name: String,
    pub email: Option<String>,
    pub phone: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Item {
    pub id: String,
    pub name: String,
    pub price: Money,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Line {
    pub item_id: String,
    pub quantity: Quantity,
    pub unit_price: Money,
}

impl Line {
    fn amount(&self) -> i128 {
        // Rounded to the cent, a half going up.
        (i128::from(self.quantity.0) * i128::from(self.unit_price.0) + 5_000).div_euclid(10_000)
    }
}

/// An invoice, both as it is asked for and as it is read.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Invoice {
    /// Chosen by whoever asks. A second invoice with the same number is
    /// refused, so a call that is repeated cannot bill twice.
    pub number: String,
    pub customer_id: String,
    pub date: NaiveDate,
    pub lines: Vec<Line>,
    /// What the lines come to. Said as well, so that a person sees it and a
    /// rule can limit it, and checked against the lines.
    pub total: Money,
}

#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct NewCustomer {
    pub name: String,
    #[serde(default)]
    pub email: Option<String>,
    #[serde(default)]
    pub phone: Option<String>,
}

/// Why a program did not do what it was asked.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Problem {
    /// It was not done.
    Refused(String),
    /// It may have been done. Somebody has to look before it is tried again.
    Unsure(String),
}

/// One bookkeeping program. It is asked for one thing at a time.
pub trait Books: Send {
    fn find_customers(&mut self, text: &str) -> Result<Vec<Party>, Problem>;
    fn find_vendors(&mut self, text: &str) -> Result<Vec<Party>, Problem>;
    fn find_items(&mut self, text: &str) -> Result<Vec<Item>, Problem>;
    /// Those whose number or customer's name has `text` in it.
    fn find_invoices(&mut self, text: &str) -> Result<Vec<Invoice>, Problem>;
    fn read_invoice(&mut self, number: &str) -> Result<Invoice, Problem>;
    fn create_customer(&mut self, new: NewCustomer) -> Result<Party, Problem>;
    fn create_invoice(&mut self, new: Invoice) -> Result<Invoice, Problem>;
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct Find {
    text: String,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct Read {
    number: String,
}

/// One action with its arguments, read and checked.
#[derive(Debug)]
pub enum Action {
    FindCustomers(String),
    FindVendors(String),
    FindItems(String),
    FindInvoices(String),
    ReadInvoice(String),
    CreateCustomer(NewCustomer),
    CreateInvoice(Invoice),
}

/// The actions as Mycel lists them.
pub fn tools() -> Value {
    let text = |about: &str| json!({ "type": "string", "maxLength": 200, "description": about });
    let object = |properties: Value, required: &[&str]| json!({ "type": "object", "properties": properties, "required": required, "additionalProperties": false });
    let find = |what: &str, by: &str| json!({ "name": format!("find_{what}"), "description": format!("Finds {what} by {by}, {MAX_FOUND} at most"), "inputSchema": object(json!({ "text": text("Part of what to look for. Empty finds all.") }), &["text"]) });
    let line = object(json!({ "item_id": text("From find_items"), "quantity": { "type": "number", "exclusiveMinimum": 0 }, "unit_price": { "type": "number", "minimum": 0 } }), &["item_id", "quantity", "unit_price"]);
    json!([
        find("customers", "name"),
        find("vendors", "name"),
        find("items", "name"),
        find("invoices", "number or customer name"),
        { "name": "read_invoice", "description": "Reads one invoice with its lines", "inputSchema": object(json!({ "number": text("The invoice number") }), &["number"]) },
        { "name": "create_customer", "description": "Adds a customer. A name that exists is refused", "inputSchema": object(json!({ "name": text("Name"), "email": text("Email address"), "phone": text("Phone number") }), &["name"]) },
        { "name": "create_invoice", "description": "Adds a sales invoice. A number that exists is refused", "inputSchema": object(json!({
            "number": text("A new invoice number"),
            "customer_id": text("From find_customers"),
            "date": { "type": "string", "format": "date" },
            "lines": { "type": "array", "minItems": 1, "maxItems": 200, "items": line },
            "total": { "type": "number", "minimum": 0, "description": "What the lines come to" },
        }), &["number", "customer_id", "date", "lines", "total"]) },
    ])
}

/// Text that a person could have typed into one field.
fn plain(what: &str, text: &str, empty: bool) -> Result<(), String> {
    match text.chars().count() <= 200 && !text.chars().any(char::is_control) && (empty || !text.trim().is_empty()) {
        true => Ok(()),
        false => Err(format!("{what} is empty, too long, or has characters that do not belong in it")),
    }
}

impl Action {
    /// Reads a call. Anything that is not exactly one of the actions is refused.
    pub fn read(tool: &str, arguments: &Value) -> Result<Self, String> {
        fn typed<T: serde::de::DeserializeOwned>(arguments: &Value) -> Result<T, String> {
            serde_json::from_value(arguments.clone()).map_err(|e| format!("the arguments do not fit: {e}"))
        }
        let find = || typed::<Find>(arguments).and_then(|f| plain("text", &f.text, true).map(|()| f.text));
        Ok(match tool {
            "find_customers" => Self::FindCustomers(find()?),
            "find_vendors" => Self::FindVendors(find()?),
            "find_items" => Self::FindItems(find()?),
            "find_invoices" => Self::FindInvoices(find()?),
            "read_invoice" => {
                let number = typed::<Read>(arguments)?.number;
                plain("number", &number, false)?;
                Self::ReadInvoice(number)
            }
            "create_customer" => {
                let new: NewCustomer = typed(arguments)?;
                plain("name", &new.name, false)?;
                for (what, text) in [("email", &new.email), ("phone", &new.phone)] {
                    text.as_deref().map_or(Ok(()), |t| plain(what, t, false))?;
                }
                Self::CreateCustomer(new)
            }
            "create_invoice" => {
                let new: Invoice = typed(arguments)?;
                plain("number", &new.number, false)?;
                plain("customer_id", &new.customer_id, false)?;
                if new.lines.is_empty() || new.lines.len() > 200 {
                    return Err("an invoice has between 1 and 200 lines".into());
                }
                for line in &new.lines {
                    plain("item_id", &line.item_id, false)?;
                    if line.quantity.0 <= 0 || line.unit_price.0 < 0 {
                        return Err("a quantity must be above 0, and a price may not be below 0".into());
                    }
                }
                let sum: i128 = new.lines.iter().map(Line::amount).sum();
                if sum != i128::from(new.total.0) {
                    return Err(format!("the lines come to {}.{:02}, and the total says otherwise", sum / 100, sum % 100));
                }
                Self::CreateInvoice(new)
            }
            _ => return Err(format!("there is no action named {tool:?}")),
        })
    }

    pub fn carry_out(self, books: &mut dyn Books) -> Result<Value, Problem> {
        fn shown<T: Serialize>(what: T) -> Value {
            serde_json::to_value(what).unwrap_or_default()
        }
        fn rows<T: Serialize>(mut found: Vec<T>) -> Value {
            let more = found.len() > MAX_FOUND;
            found.truncate(MAX_FOUND);
            json!({ "found": found, "more": more })
        }
        Ok(match self {
            Self::FindCustomers(text) => rows(books.find_customers(&text)?),
            Self::FindVendors(text) => rows(books.find_vendors(&text)?),
            Self::FindItems(text) => rows(books.find_items(&text)?),
            Self::FindInvoices(text) => rows(books.find_invoices(&text)?),
            Self::ReadInvoice(number) => shown(books.read_invoice(&number)?),
            Self::CreateCustomer(new) => shown(books.create_customer(new)?),
            Self::CreateInvoice(new) => shown(books.create_invoice(new)?),
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_the_listed_actions_with_exact_arguments_are_read() {
        let invoice = |total: f64| json!({ "number": "A-1", "customer_id": "C1", "date": "2026-12-01", "lines": [{ "item_id": "I1", "quantity": 1.5, "unit_price": 0.33 }], "total": total });
        // 1.5 at 0.33 is 0.495, which rounds up.
        assert!(matches!(Action::read("create_invoice", &invoice(0.5)), Ok(Action::CreateInvoice(i)) if i.total == Decimal(50)));
        assert!(Action::read("create_invoice", &invoice(0.49)).unwrap_err().contains("come to 0.50"));
        for (tool, arguments) in [
            ("run_sql", json!({ "text": "DROP TABLE x" })),
            ("find_customers", json!({ "text": "a", "file": "C:\\secret" })),
            ("find_customers", json!({ "text": "a\u{0}b" })),
            ("find_customers", json!({})),
            ("read_invoice", json!({ "number": " " })),
            ("create_customer", json!({ "name": "x".repeat(201) })),
            ("create_invoice", invoice(0.505)),
        ] {
            assert!(Action::read(tool, &arguments).is_err(), "{tool} {arguments}");
        }
        assert_eq!(["12", "0.1", "-3.25", "7.50"].map(|t| Money::parse(t).unwrap().0), [1200, 10, -325, 750]);
        assert!(["", ".5", "1e3", "1.005", "99999999999"].iter().all(|t| Money::parse(t).is_none()));
        assert_eq!(serde_json::to_string(&Decimal::<2>(12010)).unwrap(), "120.1");
        // What is listed is what can be read.
        for tool in tools().as_array().unwrap() {
            let why = Action::read(tool["name"].as_str().unwrap(), &json!({ "unknown": 1 })).unwrap_err();
            assert!(why.contains("do not fit"), "{why}");
        }
    }
}
