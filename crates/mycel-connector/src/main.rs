//! `mycel-connector pair <server> <code>` once, then `mycel-connector run`.
//!
//! MINIMAL: it runs while its user is signed in to Windows, started by Task
//! Scheduler. Make it a Windows service when a customer's server needs it to
//! run with nobody signed in.

use std::path::{Path, PathBuf};

use anyhow::Context;
use mycel_connector::{Paired, made_up::MadeUp};

const USE: &str = "mycel-connector pair <https://your-mycel-server> <code>\nmycel-connector run";

/// A folder of the user this runs as, which other users cannot read.
fn folder() -> anyhow::Result<PathBuf> {
    let set = |name: &str| std::env::var_os(name).filter(|v| !v.is_empty()).map(PathBuf::from);
    let folder = set("MYCEL_CONNECTOR_DIR").or_else(|| Some(set("LOCALAPPDATA")?.join("Mycel"))).or_else(|| Some(set("HOME")?.join(".mycel-connector")));
    let folder = folder.context("set MYCEL_CONNECTOR_DIR to a folder for this program's files")?;
    std::fs::create_dir_all(&folder)?;
    Ok(folder)
}

/// Writes the key so that only this user can read it. On Windows the user's
/// own application folder already sees to that.
fn keep(file: &Path, paired: &Paired) -> anyhow::Result<()> {
    let mut options = std::fs::OpenOptions::new();
    options.write(true).create(true).truncate(true);
    #[cfg(unix)]
    std::os::unix::fs::OpenOptionsExt::mode(&mut options, 0o600);
    std::io::Write::write_all(&mut options.open(file)?, &serde_json::to_vec_pretty(paired)?)?;
    Ok(())
}

#[tokio::main]
async fn main() -> anyhow::Result<()> {
    tracing_subscriber::fmt::init();
    let words: Vec<String> = std::env::args().skip(1).collect();
    let file = folder()?.join("connector.json");
    match words.iter().map(String::as_str).collect::<Vec<_>>()[..] {
        ["pair", server, code] => {
            let paired = mycel_connector::pair(server, code).await?;
            keep(&file, &paired).context("the key could not be saved, so make a new code and pair again")?;
            println!("Paired with {} as {}. Start it with: mycel-connector run", paired.server, paired.service);
            Ok(())
        }
        ["run"] => {
            let paired = std::fs::read(&file).context("this computer is not paired yet")?;
            // The made-up company is the only program so far.
            let books = MadeUp::open(folder()?.join("made-up-company.json"))?;
            mycel_connector::run(serde_json::from_slice(&paired)?, Box::new(books)).await
        }
        _ => anyhow::bail!("use it like this:\n{USE}"),
    }
}
