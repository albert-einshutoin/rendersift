//! P0.8: notice subresource loads that failed at the network level.
//!
//! Servo's HTTP loader does not retry a failed connect. When the fixture server's listen backlog
//! overflows (8 Servo processes at once), the kernel resets the connection, the font / script /
//! data request fails, and the page still reaches `load` and the ready marker with a fallback
//! font or an empty app. The only trace is a `warn!("network error: ...")` from
//! `net::http_loader`. This logger keeps those lines so the job can report `load_failed` instead
//! of a silent `ok`.
//!
//! `Canceled` errors are left out: Servo cancels in-flight loads on teardown and navigation,
//! which is normal.

use std::sync::{Mutex, PoisonError};

/// At most this many messages are kept per job (the count is always exact).
const MAX_KEPT: usize = 8;
const TARGET_PREFIX: &str = "net";
const MESSAGE_PREFIX: &str = "network error";

#[derive(Default)]
struct Seen {
    count: usize,
    messages: Vec<String>,
}

/// Network errors seen since the last `take`.
#[derive(Debug, Default, PartialEq)]
pub struct NetErrors {
    pub count: usize,
    pub messages: Vec<String>,
}

struct NetErrorLog {
    seen: Mutex<Seen>,
}

static LOG: NetErrorLog = NetErrorLog {
    seen: Mutex::new(Seen {
        count: 0,
        messages: Vec::new(),
    }),
};

/// True for a log line that means a subresource load failed (not a cancel).
fn is_load_failure(target: &str, message: &str) -> bool {
    target.starts_with(TARGET_PREFIX)
        && message.starts_with(MESSAGE_PREFIX)
        && !message.contains("Canceled")
}

impl NetErrorLog {
    fn record(&self, message: String) {
        let mut seen = self.seen.lock().unwrap_or_else(PoisonError::into_inner);
        seen.count += 1;
        if seen.messages.len() < MAX_KEPT {
            seen.messages.push(message);
        }
    }

    fn take(&self) -> NetErrors {
        let mut seen = self.seen.lock().unwrap_or_else(PoisonError::into_inner);
        let taken = std::mem::take(&mut *seen);
        NetErrors {
            count: taken.count,
            messages: taken.messages,
        }
    }
}

impl log::Log for NetErrorLog {
    fn enabled(&self, metadata: &log::Metadata) -> bool {
        metadata.level() <= log::Level::Warn && metadata.target().starts_with(TARGET_PREFIX)
    }

    fn log(&self, record: &log::Record) {
        if !self.enabled(record.metadata()) {
            return;
        }
        let message = record.args().to_string();
        if is_load_failure(record.target(), &message) {
            self.record(message);
        }
    }

    fn flush(&self) {}
}

/// Install the logger. Call once, before Servo starts. Other log output stays off, as before.
pub fn install() -> Result<(), String> {
    log::set_logger(&LOG).map_err(|e| format!("set_logger: {e}"))?;
    log::set_max_level(log::LevelFilter::Warn);
    Ok(())
}

/// Forget errors from before this point (start of a job).
pub fn reset() {
    LOG.take();
}

/// Errors seen since the last `reset` / `take`.
pub fn take() -> NetErrors {
    LOG.take()
}

#[cfg(test)]
mod tests {
    use super::*;

    const RESET: &str = "network error: Hyper(\"hyper_util::client::legacy::Error(Connect, \
        ConnectError(\\\"tcp connect error\\\", Os { code: 54, kind: ConnectionReset }))\")";

    #[test]
    fn connect_reset_is_a_load_failure() {
        assert!(is_load_failure("net::http_loader", RESET));
    }

    #[test]
    fn canceled_load_is_not_a_failure() {
        assert!(!is_load_failure(
            "net::http_loader",
            "network error: Hyper(\"Error(Canceled)\")"
        ));
    }

    #[test]
    fn other_targets_and_messages_are_ignored() {
        assert!(!is_load_failure("script::dom", RESET));
        assert!(!is_load_failure("net::http_loader", "cache miss"));
    }

    #[test]
    fn take_counts_all_and_keeps_a_capped_sample() {
        let log = NetErrorLog {
            seen: Mutex::new(Seen::default()),
        };
        for i in 0..(MAX_KEPT + 3) {
            log.record(format!("network error: {i}"));
        }
        let taken = log.take();
        assert_eq!(taken.count, MAX_KEPT + 3);
        assert_eq!(taken.messages.len(), MAX_KEPT);
        assert_eq!(log.take(), NetErrors::default());
    }
}
