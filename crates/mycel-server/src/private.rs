//! Keeps email addresses, phone numbers, card numbers and US social security
//! numbers out of what a model provider is sent. Each one is replaced by a
//! mark such as `[email 1]`, and the marks in the reply are turned back.
//!
//! Names and postal addresses are not recognized, so this makes a leak
//! smaller and does not rule one out.

/// `d` stands for a digit, and everything else for itself.
const PHONES: [&str; 8] = ["(ddd) ddd-dddd", "(ddd)ddd-dddd", "ddd-ddd-dddd", "ddd.ddd.dddd", "1-ddd-ddd-dddd", "1 (ddd) ddd-dddd", "1 ddd-ddd-dddd", "1.ddd.ddd.dddd"];
const SOCIAL: [&str; 1] = ["ddd-dd-dddd"];

/// The length of the first shape that `text` starts with and that ends there.
fn shaped(text: &[u8], shapes: &[&str]) -> Option<usize> {
    let fits = |shape: &&&str| text.len() >= shape.len() && shape.bytes().zip(text).all(|(s, t)| if s == b'd' { t.is_ascii_digit() } else { s == *t }) && !text.get(shape.len()).is_some_and(u8::is_ascii_alphanumeric);
    shapes.iter().find(fits).map(|s| s.len())
}

/// A run of digits with single separators among them, as its digits and length.
fn digits(text: &[u8], between: &[u8]) -> (Vec<u8>, usize) {
    let (mut found, mut end, mut gap) = (vec![], 0, 0);
    for (i, b) in text.iter().enumerate() {
        match b {
            b'0'..=b'9' => {
                found.push(b - b'0');
                (end, gap) = (i + 1, 0);
            }
            b if between.contains(b) && gap < 2 && !found.is_empty() => gap += 1,
            _ => break,
        }
    }
    (found, end)
}

fn card(text: &[u8]) -> Option<usize> {
    let (found, end) = digits(text, b" -");
    let sum: u32 = found.iter().rev().enumerate().map(|(i, d)| u32::from(*d) * (1 + i as u32 % 2)).map(|n| if n > 9 { n - 9 } else { n }).sum();
    ((13..=19).contains(&found.len()) && found.iter().any(|d| *d != 0) && sum.is_multiple_of(10)).then_some(end)
}

/// An international number, which starts with a plus sign.
fn abroad(text: &[u8]) -> Option<usize> {
    let (found, end) = digits(text.strip_prefix(b"+")?, b" -().");
    (8..=15).contains(&found.len()).then_some(end + 1)
}

fn email(text: &[u8]) -> Option<usize> {
    let run = |from: usize, extra: &[u8]| text[from..].iter().take_while(|b| b.is_ascii_alphanumeric() || extra.contains(b)).count();
    let name = run(0, b"._%+-");
    let domain = (name > 0 && text.get(name) == Some(&b'@')).then(|| run(name + 1, b".-"))?;
    let kept = text[name + 1..name + 1 + domain].iter().rposition(u8::is_ascii_alphanumeric)? + 1;
    text[name + 1..name + 1 + kept].contains(&b'.').then_some(name + 1 + kept)
}

/// `text` without private details, and what each mark stands for.
pub fn hide(text: &str) -> (String, Vec<(String, String)>) {
    let bytes = text.as_bytes();
    let (mut out, mut marks, mut at, mut kept) = (String::with_capacity(text.len()), Vec::<(String, String)>::new(), 0, 0);
    while at < bytes.len() {
        let rest = &bytes[at..];
        let starts = at == 0 || !(bytes[at - 1].is_ascii_alphanumeric() || b"._%+-@".contains(&bytes[at - 1]));
        let found = starts.then(|| {
            let kinds = [("email", email(rest)), ("social security number", shaped(rest, &SOCIAL)), ("phone number", shaped(rest, &PHONES).or_else(|| abroad(rest))), ("card number", card(rest))];
            kinds.into_iter().find_map(|(kind, length)| length.map(|n| (kind, n)))
        });
        // Every match is plain ASCII, so it starts and ends on a character.
        let Some((kind, length)) = found.flatten() else {
            at += 1;
            continue;
        };
        let value = &text[at..at + length];
        let mark = marks.iter().find(|(_, v)| v == value).map(|(m, _)| m.clone()).unwrap_or_else(|| {
            let mark = format!("[{kind} {}]", marks.len() + 1);
            marks.push((mark.clone(), value.to_string()));
            mark
        });
        out.push_str(&text[kept..at]);
        out.push_str(&mark);
        at += length;
        kept = at;
    }
    out.push_str(&text[kept..]);
    (out, marks)
}

/// Turns the marks in a reply back into what they stand for.
pub fn show(reply: &str, marks: &[(String, String)]) -> String {
    marks.iter().fold(reply.to_string(), |text, (mark, value)| text.replace(mark, value))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn private_details_are_hidden_and_come_back() {
        let text = "From: Tom <tom.bell+x@bellfarm.example>. Call (503) 555-0142 or +44 20 7946 0958, card 4111 1111 1111 1111, SSN 078-05-1120. Again: tom.bell+x@bellfarm.example, Zoë.";
        let (hidden, marks) = hide(text);
        assert_eq!(hidden, "From: Tom <[email 1]>. Call [phone number 2] or [phone number 3], card [card number 4], SSN [social security number 5]. Again: [email 1], Zoë.");
        assert_eq!(show(&hidden, &marks), text);
    }

    #[test]
    fn ordinary_numbers_stay() {
        for text in ["2026-12-29 10:30:00", "1M8GDM9AXKP042788", "192.168.100.200", "order 1234567890", "total 1,234.50 of 98,765.43", "5000 6000 7000", "4111111111111112", "a@b", "x = 3.14159265358979", "0000000000000000", "INV-2026-555-01"] {
            assert_eq!(hide(text).0, text);
        }
    }
}
