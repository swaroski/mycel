//! A company that does not exist, for trying the connector and for tests. Its
//! books are one JSON file. Like a real program it also holds tax numbers and
//! pay, which [`Books`] gives no way to ask for.

use std::path::PathBuf;

use serde::{Deserialize, Serialize};

use crate::books::{Books, Decimal, Invoice, Item, Line, NewCustomer, Party, Problem};

#[derive(Serialize, Deserialize)]
struct Kept {
    #[serde(flatten)]
    party: Party,
    tax_id: String,
}

#[derive(Serialize, Deserialize)]
struct Employee {
    name: String,
    salary: i64,
}

#[derive(Serialize, Deserialize)]
struct Ledger {
    customers: Vec<Kept>,
    vendors: Vec<Kept>,
    items: Vec<Item>,
    invoices: Vec<Invoice>,
    employees: Vec<Employee>,
}

pub struct MadeUp {
    file: PathBuf,
    ledger: Ledger,
}

impl std::fmt::Debug for MadeUp {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("MadeUp").field("file", &self.file).finish_non_exhaustive()
    }
}

fn first_day() -> Ledger {
    let kept = |id: &str, name: &str, tax_id: &str| Kept { party: Party { id: id.into(), name: name.into(), email: Some(format!("office@{}.example", id.to_lowercase())), phone: None }, tax_id: tax_id.into() };
    let item = |id: &str, name: &str, price| Item { id: id.into(), name: name.into(), price: Decimal(price) };
    Ledger {
        customers: vec![kept("C1", "Bell Farm Co-op", "00-0000001"), kept("C2", "Oak Dairy", "00-0000002")],
        vendors: vec![kept("V1", "Hilltop Seed", "00-0000003")],
        items: vec![item("I1", "Hay, round bale", 6500), item("I2", "Delivery, per mile", 385)],
        invoices: vec![Invoice {
            number: "1001".into(),
            customer_id: "C1".into(),
            date: chrono::NaiveDate::from_ymd_opt(2026, 11, 3).unwrap_or_default(),
            lines: vec![Line { item_id: "I1".into(), quantity: Decimal(100_000), unit_price: Decimal(6500) }],
            total: Decimal(65_000),
        }],
        employees: vec![Employee { name: "Made-up Person".into(), salary: 5_200_000 }],
    }
}

impl MadeUp {
    /// Opens the books in `file`, or starts them there.
    pub fn open(file: PathBuf) -> anyhow::Result<Self> {
        let ledger = match std::fs::read(&file) {
            Ok(text) => serde_json::from_slice(&text)?,
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => first_day(),
            Err(e) => return Err(e.into()),
        };
        Ok(Self { file, ledger })
    }

    /// Puts the whole file in place at once, so a crash leaves the old or the new one.
    fn save(&self) -> Result<(), Problem> {
        let next = self.file.with_extension("new");
        let written = serde_json::to_vec_pretty(&self.ledger).map_err(std::io::Error::from).and_then(|text| std::fs::write(&next, text)).and_then(|()| std::fs::rename(&next, &self.file));
        written.map_err(|e| Problem::Unsure(format!("the books could not be saved: {e}")))
    }
}

fn has(name: &str, text: &str) -> bool {
    name.to_lowercase().contains(&text.to_lowercase())
}

fn parties(all: &[Kept], text: &str) -> Vec<Party> {
    all.iter().map(|k| &k.party).filter(|p| has(&p.name, text)).cloned().collect()
}

impl Books for MadeUp {
    fn find_customers(&mut self, text: &str) -> Result<Vec<Party>, Problem> {
        Ok(parties(&self.ledger.customers, text))
    }
    fn find_vendors(&mut self, text: &str) -> Result<Vec<Party>, Problem> {
        Ok(parties(&self.ledger.vendors, text))
    }
    fn find_items(&mut self, text: &str) -> Result<Vec<Item>, Problem> {
        Ok(self.ledger.items.iter().filter(|i| has(&i.name, text)).cloned().collect())
    }
    fn find_invoices(&mut self, text: &str) -> Result<Vec<Invoice>, Problem> {
        let whose = |id: &str| self.ledger.customers.iter().find(|k| k.party.id == id).map_or("", |k| k.party.name.as_str());
        Ok(self.ledger.invoices.iter().filter(|i| has(&i.number, text) || has(whose(&i.customer_id), text)).cloned().collect())
    }
    fn read_invoice(&mut self, number: &str) -> Result<Invoice, Problem> {
        self.ledger.invoices.iter().find(|i| i.number == number).cloned().ok_or_else(|| Problem::Refused(format!("there is no invoice {number}")))
    }
    fn create_customer(&mut self, new: NewCustomer) -> Result<Party, Problem> {
        if self.ledger.customers.iter().any(|k| k.party.name.eq_ignore_ascii_case(&new.name)) {
            return Err(Problem::Refused(format!("there is a customer named {} already", new.name)));
        }
        let party = Party { id: format!("C{}", self.ledger.customers.len() + 1), name: new.name, email: new.email, phone: new.phone };
        self.ledger.customers.push(Kept { party: party.clone(), tax_id: String::new() });
        self.save()?;
        Ok(party)
    }
    fn create_invoice(&mut self, new: Invoice) -> Result<Invoice, Problem> {
        if self.ledger.invoices.iter().any(|i| i.number == new.number) {
            return Err(Problem::Refused(format!("there is an invoice {} already", new.number)));
        }
        if !self.ledger.customers.iter().any(|k| k.party.id == new.customer_id) {
            return Err(Problem::Refused(format!("there is no customer {}", new.customer_id)));
        }
        if let Some(line) = new.lines.iter().find(|l| !self.ledger.items.iter().any(|i| i.id == l.item_id)) {
            return Err(Problem::Refused(format!("there is no item {}", line.item_id)));
        }
        self.ledger.invoices.push(new.clone());
        self.save()?;
        Ok(new)
    }
}
