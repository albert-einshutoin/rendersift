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
//!
//! Which URL failed: the warning does not name it. `net::http_loader` also logs
//! `info!("{method} request for {url}")` before each network request, and Servo runs each fetch
//! in its own tokio task, where both lines are logged. The logger keeps the last requested URL per
//! task, so an error is matched to the URL of the request that failed (the current redirect hop).
//! An error logged outside a task, or in a task with no request line, has no URL.

use std::collections::HashMap;
use std::hash::Hash;
use std::sync::{LazyLock, Mutex, PoisonError};

/// At most this many messages are kept per job (the count is always exact).
const MAX_KEPT: usize = 8;
const TARGET_PREFIX: &str = "net";
const HTTP_LOADER_TARGET: &str = "net::http_loader";
const MESSAGE_PREFIX: &str = "network error";
const REQUEST_MARKER: &str = " request for ";

/// Per-job state; `K` identifies the async task a log line came from.
struct Seen<K> {
    count: usize,
    messages: Vec<String>,
    /// The URL each task last requested from the network.
    requested: HashMap<K, String>,
    /// One entry per failure: the URL of the failed request, `None` if unknown.
    failed_urls: Vec<Option<String>>,
}

impl<K> Default for Seen<K> {
    fn default() -> Self {
        Seen {
            count: 0,
            messages: Vec::new(),
            requested: HashMap::new(),
            failed_urls: Vec::new(),
        }
    }
}

/// Network errors seen since the last `take`.
#[derive(Debug, Default, PartialEq)]
pub struct NetErrors {
    pub count: usize,
    pub messages: Vec<String>,
    /// One entry per error (`count` entries): the failed request's URL, `None` if unknown.
    pub failed_urls: Vec<Option<String>>,
}

struct NetErrorLog<K> {
    seen: Mutex<Seen<K>>,
}

static LOG: LazyLock<NetErrorLog<tokio::task::Id>> = LazyLock::new(|| NetErrorLog {
    seen: Mutex::new(Seen::default()),
});

/// True for a log line that means a subresource load failed (not a cancel).
fn is_load_failure(target: &str, message: &str) -> bool {
    target.starts_with(TARGET_PREFIX)
        && message.starts_with(MESSAGE_PREFIX)
        && !message.contains("Canceled")
}

/// The URL of a `"{method:?} request for {url}"` line from the HTTP loader.
fn requested_url<'a>(target: &str, message: &'a str) -> Option<&'a str> {
    if target != HTTP_LOADER_TARGET {
        return None;
    }
    let (method, url) = message.split_once(REQUEST_MARKER)?;
    let is_method = !method.is_empty() && method.bytes().all(|b| b.is_ascii_uppercase());
    is_method.then_some(url)
}

impl<K: Hash + Eq> NetErrorLog<K> {
    fn lock(&self) -> std::sync::MutexGuard<'_, Seen<K>> {
        self.seen.lock().unwrap_or_else(PoisonError::into_inner)
    }

    fn record_request(&self, task: Option<K>, url: &str) {
        if let Some(task) = task {
            self.lock().requested.insert(task, url.to_owned());
        }
    }

    fn record(&self, task: Option<K>, message: String) {
        let mut seen = self.lock();
        let url = task.and_then(|t| seen.requested.get(&t).cloned());
        seen.count += 1;
        seen.failed_urls.push(url);
        if seen.messages.len() < MAX_KEPT {
            seen.messages.push(message);
        }
    }

    fn take(&self) -> NetErrors {
        let taken = std::mem::take(&mut *self.lock());
        NetErrors {
            count: taken.count,
            messages: taken.messages,
            failed_urls: taken.failed_urls,
        }
    }
}

impl log::Log for NetErrorLog<tokio::task::Id> {
    fn enabled(&self, metadata: &log::Metadata) -> bool {
        let target = metadata.target();
        match metadata.level() {
            log::Level::Error | log::Level::Warn => target.starts_with(TARGET_PREFIX),
            log::Level::Info => target == HTTP_LOADER_TARGET,
            log::Level::Debug | log::Level::Trace => false,
        }
    }

    fn log(&self, record: &log::Record) {
        if !self.enabled(record.metadata()) {
            return;
        }
        let message = record.args().to_string();
        let task = tokio::task::try_id();
        if let Some(url) = requested_url(record.target(), &message) {
            self.record_request(task, url);
        } else if record.level() <= log::Level::Warn && is_load_failure(record.target(), &message) {
            self.record(task, message);
        }
    }

    fn flush(&self) {}
}

/// Install the logger. Call once, before Servo starts. Other log output stays off, as before.
pub fn install() -> Result<(), String> {
    log::set_logger(&*LOG).map_err(|e| format!("set_logger: {e}"))?;
    log::set_max_level(log::LevelFilter::Info);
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

    fn log() -> NetErrorLog<u32> {
        NetErrorLog {
            seen: Mutex::new(Seen::default()),
        }
    }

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
    fn request_line_gives_the_url() {
        let line = "GET request for https://cdn.example.com/a.woff2?v=1";
        assert_eq!(
            requested_url("net::http_loader", line),
            Some("https://cdn.example.com/a.woff2?v=1")
        );
        assert_eq!(requested_url("net::hsts", line), None);
        let response = "got 200 OK response for \"https://cdn.example.com/a.woff2\"";
        assert_eq!(requested_url("net::http_loader", response), None);
    }

    #[test]
    fn take_counts_all_and_keeps_a_capped_sample() {
        let log = log();
        for i in 0..(MAX_KEPT + 3) {
            log.record(None, format!("network error: {i}"));
        }
        let taken = log.take();
        assert_eq!(taken.count, MAX_KEPT + 3);
        assert_eq!(taken.messages.len(), MAX_KEPT);
        assert_eq!(taken.failed_urls.len(), MAX_KEPT + 3);
        assert_eq!(log.take(), NetErrors::default());
    }

    #[test]
    fn failure_gets_the_url_its_task_requested() {
        let log = log();
        log.record_request(Some(1), "http://127.0.0.1:8765/app.js");
        log.record_request(Some(2), "https://cdn.example.com/font.woff2");
        log.record(Some(2), RESET.into());
        log.record(Some(1), RESET.into());
        assert_eq!(
            log.take().failed_urls,
            vec![
                Some("https://cdn.example.com/font.woff2".into()),
                Some("http://127.0.0.1:8765/app.js".into()),
            ]
        );
    }

    #[test]
    fn failure_after_a_redirect_gets_the_current_hop() {
        let log = log();
        log.record_request(Some(7), "http://127.0.0.1:8765/go");
        log.record_request(Some(7), "https://cdn.example.com/lib.js");
        log.record(Some(7), RESET.into());
        assert_eq!(
            log.take().failed_urls,
            vec![Some("https://cdn.example.com/lib.js".into())]
        );
    }

    #[test]
    fn failure_without_a_known_request_has_no_url() {
        let log = log();
        log.record_request(Some(1), "https://cdn.example.com/a.css");
        log.record(Some(2), RESET.into());
        log.record(None, RESET.into());
        assert_eq!(log.take().failed_urls, vec![None, None]);
    }

    #[test]
    fn take_forgets_requests_of_the_previous_job() {
        let log = log();
        log.record_request(Some(1), "https://cdn.example.com/a.css");
        log.take();
        log.record(Some(1), RESET.into());
        assert_eq!(log.take().failed_urls, vec![None]);
    }
}
