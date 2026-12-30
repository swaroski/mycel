//! Which processors each running solve may use. They are divided again when
//! one starts or ends, so a long search gets the ones a finished solve leaves,
//! and a small solve is not crowded out by a search with many threads.
//!
//! Linux only, through `taskset`. Where that is missing, the system shares
//! the processors as it sees fit.

use std::process::{Command, Stdio};
use std::sync::{Arc, Mutex, PoisonError};
use std::time::Duration;

/// The running solves: the process of each, and how many processors it can use.
#[derive(Debug, Clone, Default)]
pub struct Processors(Arc<Mutex<Vec<(u32, usize)>>>);

/// A solve's place among them, given up when it is dropped.
#[derive(Debug)]
pub struct Seat(Processors, u32);

impl Processors {
    pub fn seat(&self, pid: u32, want: usize) -> Seat {
        self.0.lock().unwrap_or_else(PoisonError::into_inner).push((pid, want));
        self.divide();
        Seat(self.clone(), pid)
    }

    /// Off to the side, since it starts programs. Twice, because a process
    /// that was just started may not have started its own yet.
    fn divide(&self) {
        let all = self.clone();
        std::thread::spawn(move || {
            all.pin();
            std::thread::sleep(Duration::from_millis(300));
            all.pin();
        });
    }

    fn pin(&self) {
        // Held throughout, so that an older division never lands on a newer one.
        let running = self.0.lock().unwrap_or_else(PoisonError::into_inner);
        let ids = allowed("self");
        let mut from = 0;
        for ((pid, _), share) in running.iter().zip(shares(&running.iter().map(|r| r.1).collect::<Vec<_>>(), ids.len())) {
            // More solves than processors: they all share every one.
            let mine = if share == 0 { &ids[..] } else { &ids[from..from + share] };
            from += share;
            let list = mine.iter().map(usize::to_string).collect::<Vec<_>>().join(",");
            for pid in family(*pid) {
                let _ = Command::new("taskset").args(["-a", "-c", "-p", &list, &pid.to_string()]).stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null()).status();
            }
        }
    }
}

impl Drop for Seat {
    fn drop(&mut self) {
        self.0.0.lock().unwrap_or_else(PoisonError::into_inner).retain(|(pid, _)| *pid != self.1);
        self.0.divide();
    }
}

/// One each in turn until everybody has what they can use, then the rest in
/// turn as well. Nobody gets any when there are too few to go round.
fn shares(wants: &[usize], processors: usize) -> Vec<usize> {
    let mut out = vec![0; wants.len()];
    if wants.is_empty() || wants.len() > processors {
        return out;
    }
    let mut left = processors;
    while left > 0 {
        let short = (0..wants.len()).any(|i| out[i] < wants[i]);
        for i in 0..wants.len() {
            if left > 0 && (!short || out[i] < wants[i]) {
                out[i] += 1;
                left -= 1;
            }
        }
    }
    out
}

/// Ends once a process and all it started hold more than `most` megabytes.
/// Memory they share is counted once.
pub async fn outgrown(pid: u32, most: u64) {
    loop {
        tokio::time::sleep(Duration::from_millis(500)).await;
        let held: u64 = family(pid).into_iter().map(|p| kilobytes(p).unwrap_or(0)).sum();
        if held > most << 10 {
            return;
        }
    }
}

fn kilobytes(pid: u32) -> Option<u64> {
    let read = |file: &str, key: &str| std::fs::read_to_string(format!("/proc/{pid}/{file}")).ok()?.lines().find_map(|l| l.strip_prefix(key)?.trim().strip_suffix(" kB")?.parse().ok());
    read("smaps_rollup", "Pss:").or_else(|| read("status", "VmRSS:"))
}

/// The processors a process may use, by number.
fn allowed(pid: &str) -> Vec<usize> {
    let status = std::fs::read_to_string(format!("/proc/{pid}/status")).unwrap_or_default();
    let list = status.lines().find_map(|l| l.strip_prefix("Cpus_allowed_list:")).unwrap_or_default();
    list.trim()
        .split(',')
        .filter_map(|part| {
            let (first, last) = part.split_once('-').unwrap_or((part, part));
            Some(first.parse::<usize>().ok()?..=last.parse().ok()?)
        })
        .flatten()
        .collect()
}

/// A process and every one it started, down to the last.
fn family(pid: u32) -> Vec<u32> {
    let mut all = vec![pid];
    let mut next = 0;
    while next < all.len() {
        for thread in std::fs::read_dir(format!("/proc/{}/task", all[next])).into_iter().flatten().flatten() {
            let children = std::fs::read_to_string(thread.path().join("children")).unwrap_or_default();
            all.extend(children.split_whitespace().filter_map(|c| c.parse::<u32>().ok()));
        }
        next += 1;
    }
    all
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn processors_go_to_those_who_can_use_them() {
        assert_eq!(shares(&[1], 12), [12]);
        assert_eq!(shares(&[1, 8], 4), [1, 3]);
        assert_eq!(shares(&[usize::MAX, usize::MAX], 5), [3, 2]);
        assert_eq!(shares(&[1, 8], 12), [3, 9]);
        assert_eq!(shares(&[1, 1, 1], 2), [0, 0, 0]);
        assert_eq!(shares(&[], 4), [0; 0]);
    }

    #[tokio::test]
    async fn one_that_holds_too_much_is_noticed() {
        // The shell keeps 40 MB in a variable, in a program that another one started.
        let mut child = Command::new("sh").args(["-c", "sh -c 'x=$(head -c 40000000 /dev/zero | tr \\\\0 a); sleep 20'; true"]).spawn().unwrap();
        let limit = Duration::from_secs(8);
        assert!(tokio::time::timeout(limit, outgrown(child.id(), 30)).await.is_ok());
        assert!(tokio::time::timeout(Duration::from_millis(1200), outgrown(child.id(), 400)).await.is_err());
        for pid in family(child.id()) {
            let _ = Command::new("kill").arg(pid.to_string()).status();
        }
        let _ = child.wait();
    }

    #[test]
    fn a_running_solve_gets_the_processors_another_leaves() {
        let all = allowed("self");
        if all.len() < 2 || Command::new("taskset").arg("-V").stdout(Stdio::null()).status().is_err() {
            return;
        }
        // The shell stays, and the program it starts is what does the work.
        let start = || Command::new("sh").args(["-c", "sleep 20; true"]).spawn().unwrap();
        let has = |pid: u32, count: usize| {
            (0..100).any(|_| {
                std::thread::sleep(Duration::from_millis(50));
                let family = family(pid);
                family.len() == 2 && family.iter().all(|p| allowed(&p.to_string()).len() == count)
            })
        };
        let (processors, mut long, mut short) = (Processors::default(), start(), start());
        let _long = processors.seat(long.id(), usize::MAX);
        assert!(has(long.id(), all.len()));
        let seat = processors.seat(short.id(), 1);
        assert!(has(long.id(), all.len() - 1) && has(short.id(), 1));
        drop(seat);
        assert!(has(long.id(), all.len()));
        for child in [&mut long, &mut short] {
            for pid in family(child.id()) {
                let _ = Command::new("kill").arg(pid.to_string()).status();
            }
            let _ = child.wait();
        }
    }
}
