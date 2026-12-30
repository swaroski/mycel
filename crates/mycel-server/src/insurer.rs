//! Fills in one insurer's change form from a recipe a person wrote, and
//! presses its submit button once somebody has approved what the form holds.
//!
//! No model takes part. A recipe names the pages to open, the plain links to
//! follow, the label of each field and the one button that submits. That is
//! how filling in is told apart from submitting: anything else that would
//! have to be clicked stops the job and waits for a person.

use std::collections::BTreeMap;

use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

use crate::tool::{Browser, Reach, Session, ToolError, check_url};

#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Insurer {
    /// As the agency's list of policies names it.
    pub name: String,
    /// The address every page of the recipe is under, `https://...`.
    pub site: String,
    pub sign_in: SignIn,
    /// The form for each kind of change this insurer takes online.
    pub forms: BTreeMap<String, Form>,
    /// The built-in practice insurer, on this machine.
    #[serde(skip)]
    pub practice: bool,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SignIn {
    pub page: String,
    pub user_field: String,
    pub user: String,
    pub password_field: String,
    /// The password, by its name in `MYCEL_SECRET_<NAME>`.
    pub secret: String,
    pub button: String,
    /// Where a one-time code goes, if the site asks for one.
    pub code_field: Option<String>,
    pub code_button: Option<String>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Form {
    pub steps: Vec<Step>,
    /// Our name for each value, and the label of its field on the form.
    pub fields: BTreeMap<String, String>,
    pub submit: String,
    /// The words in front of the confirmation number.
    pub confirmation: String,
    /// The whole line that says the change is in force.
    pub in_force: Option<String>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Step {
    /// A page of the site. `{policy}` is replaced by the policy number.
    Open(String),
    /// A plain link, by its exact words.
    Link(String),
}

/// One field of the form as the page holds it.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Filled {
    pub label: String,
    pub value: String,
}

/// Why the form is not ready.
#[derive(Debug)]
pub enum Halt {
    /// The site wants a one-time code.
    Code,
    /// The form offers a fixed list, and the value is not on it.
    Choose { field: String, options: Vec<String> },
    /// Something a person has to look at. Nothing was submitted.
    Problem(String),
}

impl From<ToolError> for Halt {
    fn from(e: ToolError) -> Self {
        Halt::Problem(match e {
            ToolError::Timeout => "The insurer's site did not answer in time.".into(),
            e => format!("The insurer's site could not be used: {e}"),
        })
    }
}

/// What came of pressing the submit button.
#[derive(Debug)]
pub enum Sent {
    Confirmed { number: String, in_force: bool, page: String },
    /// Not pressed: the form no longer holds what was approved.
    Differs(Vec<Filled>),
    /// Pressed, and the site did not say what happened.
    Unclear(String),
}

/// What one submission needs: the values by our names, with `date` marking the dates.
#[derive(Debug, Clone)]
pub struct Entry {
    pub field: String,
    pub value: String,
    pub date: bool,
}

impl Insurer {
    /// Reads a file of recipes and refuses one that could not work.
    pub fn parse(json: &str) -> anyhow::Result<Vec<Self>> {
        let all: Vec<Self> = serde_json::from_str(json)?;
        for insurer in &all {
            let url = reqwest::Url::parse(&insurer.site)?;
            check_url(&url).map_err(|why| anyhow::anyhow!("{}: {why}", insurer.name))?;
            for step in insurer.forms.values().flat_map(|form| &form.steps) {
                if let Step::Open(page) = step {
                    insurer.address(page, "").map_err(|e| anyhow::anyhow!("{}: {page}: {e:?}", insurer.name))?;
                }
            }
        }
        Ok(all)
    }

    /// A page of this insurer's site, and never of another.
    fn address(&self, page: &str, policy: &str) -> Result<String, Halt> {
        let escaped: String = policy.bytes().map(|b| if b.is_ascii_alphanumeric() || b == b'-' { (b as char).to_string() } else { format!("%{b:02X}") }).collect();
        let problem = |why: String| Halt::Problem(why);
        let site = reqwest::Url::parse(&self.site).map_err(|e| problem(e.to_string()))?;
        let url = site.join(&page.replace("{policy}", &escaped)).map_err(|e| problem(e.to_string()))?;
        match url.origin() == site.origin() {
            true => Ok(url.into()),
            false => Err(problem(format!("{page} is not on {}", self.site))),
        }
    }

    fn host(&self) -> String {
        reqwest::Url::parse(&self.site).ok().and_then(|url| url.host_str().map(String::from)).unwrap_or_default()
    }

    /// The practice insurer is on this machine, and its browser reaches only that.
    fn reach(&self) -> Reach {
        let address = reqwest::Url::parse(&self.site).ok().filter(|_| self.practice).and_then(|url| url.socket_addrs(|| None).ok()?.pop());
        address.map_or(Reach::Public, Reach::Only)
    }

    /// The name its browser is kept under, so each insurer has its own cookies.
    pub fn browser(&self) -> String {
        format!("insurer-{}", self.name.chars().map(|c| if c.is_ascii_alphanumeric() { c.to_ascii_lowercase() } else { '-' }).collect::<String>())
    }

    /// Signs in if needed, opens the form for `kind`, enters `values` and
    /// returns every field of the form as the page then holds it.
    pub async fn fill(&self, browser: &Browser, password: &str, kind: &str, policy: &str, values: &[Entry], code: Option<&str>) -> Result<Vec<Filled>, Halt> {
        let form = self.forms.get(kind).ok_or_else(|| Halt::Problem(format!("{} has no form for this kind of change.", self.name)))?;
        let mut page = browser.page(&self.browser(), self.reach()).await?;
        let result = self.fill_in(&mut page, password, form, policy, values, code).await;
        browser.keep(&self.browser(), page);
        result
    }

    async fn fill_in(&self, page: &mut Session, password: &str, form: &Form, policy: &str, values: &[Entry], code: Option<&str>) -> Result<Vec<Filled>, Halt> {
        self.sign_in(page, password, code).await?;
        for step in &form.steps {
            match step {
                Step::Open(to) => {
                    page.goto(&self.address(to, policy)?).await?;
                }
                Step::Link(words) => {
                    if ask(page, "link", json!([words])).await? != true {
                        return Err(Halt::Problem(format!("{words:?} is not a plain link on the insurer's page, so clicking it might send something. A person has to look at the site.")));
                    }
                    page.settle().await;
                }
            }
            self.still_here(page).await?;
        }
        if ask(page, "shows", json!([policy])).await? != true {
            return Err(Halt::Problem(format!("The insurer's page does not show policy {policy}, so nothing was typed into it.")));
        }
        if ask(page, "hold", json!([form.submit])).await? != true {
            return Err(Halt::Problem(format!("The insurer's form does not have one button called {:?}. The site may have changed.", form.submit)));
        }
        for entry in values {
            // A value without a field is reported by the caller, which knows its name.
            let Some(label) = form.fields.get(&entry.field) else { continue };
            let set = ask(page, "set", json!([form.submit, label, entry.value, entry.date])).await?;
            if let Some(options) = set["options"].as_array() {
                return Err(Halt::Choose { field: entry.field.clone(), options: options.iter().filter_map(Value::as_str).map(String::from).collect() });
            }
            if set != true {
                return Err(Halt::Problem(format!("The insurer's form does not have one field called {label:?}. The site may have changed.")));
            }
        }
        // Lets the page finish whatever typing set off.
        page.settle().await;
        if ask(page, "tried", json!([])).await? == true {
            return Err(Halt::Problem("The insurer's page tried to send the form while it was being filled in. That was stopped, and a person has to look at the site.".into()));
        }
        read(page, &form.submit).await
    }

    async fn sign_in(&self, page: &mut Session, password: &str, code: Option<&str>) -> Result<(), Halt> {
        let how = &self.sign_in;
        let has = async |page: &mut Session, label: &str| ask(page, "has", json!([label])).await.map(|found| found == true);
        // A code belongs to the page that asked for it, so that page is not left.
        let waiting = match (&how.code_field, code) {
            (Some(field), Some(_)) => has(page, field).await.unwrap_or(false),
            _ => false,
        };
        if !waiting {
            page.goto(&self.address(&how.page, "")?).await?;
            self.still_here(page).await?;
            if has(page, &how.password_field).await? {
                if ask(page, "set", json!([how.button, how.user_field, how.user, false])).await? != true {
                    return Err(Halt::Problem(format!("The sign-in page does not have one field called {:?}.", how.user_field)));
                }
                page.fill(&how.password_field, password, &self.host()).await?;
                self.press(page, &how.button).await?;
            }
        }
        if let Some(field) = &how.code_field
            && has(page, field).await?
        {
            let Some(code) = code.filter(|_| waiting) else { return Err(Halt::Code) };
            let button = how.code_button.as_ref().unwrap_or(&how.button);
            ask(page, "set", json!([button, field, code, false])).await?;
            self.press(page, button).await?;
            if has(page, field).await? {
                return Err(Halt::Code);
            }
        }
        // Tried once only: repeated attempts can lock the agency's account.
        match has(page, &how.password_field).await? {
            true => Err(Halt::Problem(format!("{} did not accept the sign-in. It was tried once. Check the password before trying again.", self.name))),
            false => Ok(()),
        }
    }

    /// Presses a button of the sign-in page. The recipe names it.
    async fn press(&self, page: &mut Session, button: &str) -> Result<(), Halt> {
        if ask(page, "press", json!([button])).await? != true {
            return Err(Halt::Problem(format!("The sign-in page does not have one button called {button:?}.")));
        }
        page.settle().await;
        self.still_here(page).await
    }

    /// Stops on another site, and at a check for a person.
    async fn still_here(&self, page: &mut Session) -> Result<(), Halt> {
        let (host, at) = (self.host(), page.eval("location.hostname").await?);
        let at = at.as_str().unwrap_or_default();
        if !(at == host || at.ends_with(&format!(".{host}"))) {
            return Err(Halt::Problem(format!("The insurer's site led to {at:?}, which is not part of {host}.")));
        }
        match ask(page, "robot", json!([])).await? == true {
            true => Err(Halt::Problem(format!("{} asks for proof that a person is there. Mycel does not get around that, so this change has to be entered by hand.", self.name))),
            false => Ok(()),
        }
    }

    /// Compares the open form with `approved` and presses submit in the same
    /// instant, so nothing can change in between.
    pub async fn submit(&self, browser: &Browser, kind: &str, policy: &str, approved: &[Filled]) -> Sent {
        let unclear = |why: &str| Sent::Unclear(why.to_string());
        let (Some(form), Ok(mut page)) = (self.forms.get(kind), browser.page(&self.browser(), self.reach()).await) else {
            return Sent::Differs(Vec::new());
        };
        page.send_once().await;
        let pressed = ask(&mut page, "submit", json!([form.submit, policy, approved])).await;
        let sent = match pressed {
            Ok(Value::Bool(true)) => match self.confirmation(&mut page, form).await {
                Ok(sent) => sent,
                Err(_) => unclear("The insurer's site stopped answering after the button was pressed."),
            },
            Ok(now) => Sent::Differs(serde_json::from_value(now).unwrap_or_default()),
            // The page may have acted on the press before it stopped answering.
            Err(_) => unclear("The insurer's site stopped answering while the button was being pressed."),
        };
        if !matches!(sent, Sent::Unclear(_)) {
            browser.keep(&self.browser(), page);
        }
        sent
    }

    async fn confirmation(&self, page: &mut Session, form: &Form) -> Result<Sent, ToolError> {
        let mut text = String::new();
        for _ in 0..40 {
            page.settle().await;
            // Between two pages there is nothing to read yet.
            if let Ok(seen) = page.eval("document.body ? document.body.innerText : ''").await {
                text = seen.as_str().unwrap_or_default().chars().take(4000).collect();
                if let Some(number) = number_after(&text, &form.confirmation) {
                    let line = |s: &str| s.split_whitespace().collect::<Vec<_>>().join(" ").to_lowercase();
                    let in_force = form.in_force.as_deref().is_some_and(|want| text.lines().any(|l| line(l) == line(want)));
                    return Ok(Sent::Confirmed { number, in_force, page: text });
                }
            }
            if page.eval("location.protocol").await? == "chrome-error:" {
                return Ok(Sent::Unclear("The connection was lost after the button was pressed.".into()));
            }
            tokio::time::sleep(std::time::Duration::from_millis(200)).await;
        }
        let shown: String = text.chars().take(600).collect();
        Ok(Sent::Unclear(format!("The insurer's site gave no confirmation number. Its page says: {shown}")))
    }
}

/// The number that follows `label`: the next word, if it has a digit in it.
fn number_after(text: &str, label: &str) -> Option<String> {
    let at = text.to_ascii_lowercase().find(&label.to_ascii_lowercase())?;
    let word = text.get(at + label.len()..)?.trim_start_matches(|c: char| c.is_whitespace() || ":#.".contains(c)).split_whitespace().next()?;
    let word = word.trim_end_matches(['.', ',', ';']);
    (word.len() <= 40 && word.bytes().any(|b| b.is_ascii_digit())).then(|| word.to_string())
}

async fn read(page: &mut Session, submit: &str) -> Result<Vec<Filled>, Halt> {
    let form = ask(page, "read", json!([submit])).await?;
    serde_json::from_value(form).map_err(|_| Halt::Problem("The insurer's form could not be read back.".into()))
}

/// Runs one function of [`PAGE`] in the page. The arguments are JSON, which
/// is also JavaScript, so no text in them can become code.
async fn ask(page: &mut Session, function: &str, arguments: Value) -> Result<Value, ToolError> {
    page.eval(&format!("({PAGE}).{function}(...{arguments})")).await
}

/// Everything looks for one exact label, and finds nothing when there are two.
const PAGE: &str = r#"(() => {
  const words = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const plain = (s) => words(s).toLowerCase().replace(/[\s:*]+$/, '');
  const shown = (e) => e.getClientRects().length > 0;
  const text = (e) => { const c = e.cloneNode(true); c.querySelectorAll('input, select, textarea').forEach((x) => x.remove()); return words(c.textContent); };
  const own = (e) => (e.labels && e.labels[0] && text(e.labels[0])) || e.getAttribute('aria-label') || e.placeholder || e.name || e.id || '';
  const group = (e) => { const f = e.closest('fieldset'); const l = f && f.querySelector('legend'); return l ? words(l.textContent) : e.name; };
  const label = (e) => words(e.type === 'radio' ? group(e) : own(e)).replace(/[\s:*]+$/, '');
  const only = (list) => (list.length === 1 ? list[0] : null);
  const button = (want) => only([...document.querySelectorAll('button, input[type=submit], input[type=button], [role=button]')].filter((e) => shown(e) && plain(e.innerText || e.value || e.getAttribute('aria-label')) === plain(want)));
  const fields = (submit) => {
    const b = button(submit);
    if (!b) return [];
    return [...(b.form ? b.form.elements : document.querySelectorAll('input, select, textarea'))]
      .filter((e) => /^(INPUT|SELECT|TEXTAREA)$/.test(e.tagName) && !['hidden', 'submit', 'button', 'reset', 'image', 'password'].includes(e.type) && shown(e));
  };
  const value = (e) => e.tagName === 'SELECT' ? [...e.selectedOptions].map((o) => words(o.text)).join(', ') : e.type === 'checkbox' ? (e.checked ? 'yes' : 'no') : e.value;
  const read = (submit) => {
    const out = [], groups = new Set();
    for (const e of fields(submit)) {
      if (e.type !== 'radio') { out.push({ label: label(e), value: value(e) }); continue; }
      if (groups.has(e.name)) continue;
      groups.add(e.name);
      const on = fields(submit).find((r) => r.type === 'radio' && r.name === e.name && r.checked);
      out.push({ label: group(e), value: on ? words(own(on)) : '' });
    }
    return out;
  };
  const shows = (what) => {
    const squash = (s) => s.toLowerCase().replace(/[^a-z0-9]/g, '');
    return document.body.innerText.split(/[\s,;()]+/).some((w) => squash(w) === squash(what)) || words(document.body.innerText).toLowerCase().includes(' ' + what.toLowerCase() + ' ');
  };
  return {
    read, shows,
    has: (want) => [...document.querySelectorAll('input, select, textarea')].some((e) => shown(e) && plain(own(e)) === plain(want)),
    tried: () => window.__mycelTried === true,
    robot: () => [...document.querySelectorAll('iframe')].some((f) => shown(f) && /recaptcha|hcaptcha|challenges\.cloudflare|arkoselabs/.test(f.src)) || /verify (that )?you are (a )?human|i.?m not a robot/i.test(document.body ? document.body.innerText : ''),
    // Only an ordinary link to an address. A script behind it could do anything.
    link: (want) => {
      const a = only([...document.querySelectorAll('a[href]')].filter((e) => shown(e) && plain(e.innerText) === plain(want)));
      if (!a || !/^https?:$/.test(a.protocol) || a.hasAttribute('onclick') || a.origin !== location.origin) return false;
      location.assign(a.href);
      return true;
    },
    press: (want) => { const b = button(want); if (!b) return false; b.click(); return true; },
    // Until `submit` is called, the page cannot send a form, whatever its scripts do.
    // MINIMAL: a page that saves as you type, without a form, is not stopped by this.
    // No insurer's recipe should be written for one before that is handled.
    hold: (submit) => {
      if (!button(submit)) return false;
      if (window.__mycelGo === undefined) {
        window.__mycelGo = false;
        window.addEventListener('submit', (e) => { if (!window.__mycelGo) { e.preventDefault(); e.stopImmediatePropagation(); window.__mycelTried = true; } }, true);
        const send = HTMLFormElement.prototype.submit;
        HTMLFormElement.prototype.submit = function () { if (window.__mycelGo) send.call(this); else window.__mycelTried = true; };
      }
      return true;
    },
    set: (submit, want, to, date) => {
      const e = only(fields(submit).filter((f) => plain(label(f)) === plain(want)));
      if (!e || e.disabled || e.readOnly || e.type === 'checkbox' || e.type === 'radio') return false;
      if (e.tagName === 'SELECT') {
        const options = [...e.options].filter((o) => o.value !== '' && !o.disabled);
        const hit = only(options.filter((o) => plain(o.text) === plain(to) || plain(o.value) === plain(to)));
        if (!hit) return { options: options.map((o) => words(o.text)) };
        e.value = hit.value;
      } else {
        // A date typed into an ordinary field is written the American way.
        const typed = date && e.type !== 'date' ? to.replace(/^(\d+)-(\d+)-(\d+)$/, '$2/$3/$1') : to;
        const proto = e.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
        e.focus();
        Object.getOwnPropertyDescriptor(proto, 'value').set.call(e, typed);
      }
      for (const kind of ['input', 'change', 'blur']) e.dispatchEvent(new Event(kind, { bubbles: true }));
      return true;
    },
    submit: (submit, policy, approved) => {
      const b = button(submit), now = read(submit);
      if (!b || b.disabled || !shows(policy) || JSON.stringify(now) !== JSON.stringify(approved)) return now;
      window.__mycelGo = true;
      b.click();
      return true;
    },
  };
})()"#;

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_confirmation_number_is_the_word_after_its_label() {
        assert_eq!(number_after("Thank you.\nConfirmation number: PM-20481.\nStatus", "confirmation number"), Some("PM-20481".into()));
        assert_eq!(number_after("Your confirmation number will be mailed", "confirmation number"), None);
        assert_eq!(number_after("Received", "confirmation number"), None);
    }

    #[test]
    fn a_recipe_stays_on_its_own_https_site() {
        let recipe = |site: &str, page: &str| {
            format!(r#"[{{"name":"A","site":"{site}","sign_in":{{"page":"/in","user_field":"User","user":"u","password_field":"Password","secret":"a","button":"Sign in"}},"forms":{{"add_vehicle":{{"steps":[{{"open":"{page}"}}],"fields":{{}},"submit":"Submit","confirmation":"Confirmation"}}}}}}]"#)
        };
        let good = Insurer::parse(&recipe("https://agents.example.com", "/p/{policy}")).unwrap();
        assert_eq!(good[0].address("/p/{policy}", "BA 1/2?x").unwrap(), "https://agents.example.com/p/BA%201%2F2%3Fx");
        assert!(Insurer::parse(&recipe("http://agents.example.com", "/p")).is_err());
        assert!(Insurer::parse(&recipe("https://127.0.0.1", "/p")).is_err());
        assert!(Insurer::parse(&recipe("https://agents.example.com", "https://evil.example.com/p")).is_err());
    }
}
