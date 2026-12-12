//! Notice subresource loads that failed at the network level, and which URL each one was.
//!
//! P0.8: Servo's HTTP loader does not retry a failed connect. When the fixture server's listen
//! backlog overflows (8 Servo processes at once), the kernel resets the connection, the font /
//! script / data request fails, and the page still reaches `load` and the ready marker with a
//! fallback font or an empty app. The only trace is a `warn!("network error: ...")` from
//! `net::http_loader`. This logger keeps those lines; `main.rs` makes the job `load_failed` unless
//! every failure is on another origin than the page (`load_origin`), which only adds a warning.
//!
//! `Canceled` errors are left out: Servo cancels in-flight loads on teardown and navigation,
//! which is normal.
//!
//! Which URL failed: the warning does not name it. Servo runs each fetch in its own tokio task,
//! and `net::http_loader` logs `info!("{method:?} request for {url}")` in that task at the start of
//! every network hop (preflight, request, each redirect hop). The logger keeps the current hop's
//! URL per task and fails closed: the URL is known only from a request line it parsed (any RFC 9110
//! token method) until the next `net::http_loader` line the logger sees from that task (an Info
//! response or unparsed request line, a Warn/Error that is not a network error; Debug and Trace
//! are off) or the hop's failure. A failure with no known URL counts as same-origin.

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

/// RFC 9110 `tchar`: the characters of a method token.
fn is_tchar(b: u8) -> bool {
    b.is_ascii_alphanumeric() || b"!#$%&'*+-.^_`|~".contains(&b)
}

/// The URL of a `"{method:?} request for {url}"` line from the HTTP loader (`http::Method`'s
/// Debug is the bare method, so any token: `GET`, `X-CUSTOM`, `patch`).
fn requested_url<'a>(target: &str, message: &'a str) -> Option<&'a str> {
    if target != HTTP_LOADER_TARGET {
        return None;
    }
    let (method, url) = message.split_once(REQUEST_MARKER)?;
    let is_method = !method.is_empty() && method.bytes().all(is_tchar);
    let is_url = !url.is_empty() && !url.contains(char::is_whitespace);
    (is_method && is_url).then_some(url)
}

impl<K: Hash + Eq> NetErrorLog<K> {
    fn lock(&self) -> std::sync::MutexGuard<'_, Seen<K>> {
        self.seen.lock().unwrap_or_else(PoisonError::into_inner)
    }

    /// The task's current hop is `url`, or unknown (`None`).
    fn set_hop(&self, task: Option<K>, url: Option<&str>) {
        let Some(task) = task else { return };
        let mut seen = self.lock();
        match url {
            Some(url) => seen.requested.insert(task, url.to_owned()),
            None => seen.requested.remove(&task),
        };
    }

    /// A failure of the task's current hop, which it ends. `attributable` is false for a failure
    /// logged outside the HTTP loader: it gets no URL.
    fn record(&self, task: Option<K>, attributable: bool, message: String) {
        let mut seen = self.lock();
        let hop = task.and_then(|t| seen.requested.remove(&t));
        seen.count += 1;
        seen.failed_urls.push(hop.filter(|_| attributable));
        if seen.messages.len() < MAX_KEPT {
            seen.messages.push(message);
        }
    }

    /// One enabled log line, logged from async task `task` (`None` outside a task).
    fn observe(&self, task: Option<K>, level: log::Level, target: &str, message: String) {
        if level <= log::Level::Warn && is_load_failure(target, &message) {
            self.record(task, target == HTTP_LOADER_TARGET, message);
        } else if target == HTTP_LOADER_TARGET {
            // A parsed request line starts a hop; any other loader line (a response, a request
            // line this parser does not read) means the hop's URL is no longer known.
            self.set_hop(task, requested_url(target, &message));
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
        self.observe(
            tokio::task::try_id(),
            record.level(),
            record.target(),
            message,
        );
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
            log.record(None, true, format!("network error: {i}"));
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
        log.set_hop(Some(1), Some("http://127.0.0.1:8765/app.js"));
        log.set_hop(Some(2), Some("https://cdn.example.com/font.woff2"));
        log.record(Some(2), true, RESET.into());
        log.record(Some(1), true, RESET.into());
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
        log.set_hop(Some(7), Some("http://127.0.0.1:8765/go"));
        log.set_hop(Some(7), Some("https://cdn.example.com/lib.js"));
        log.record(Some(7), true, RESET.into());
        assert_eq!(
            log.take().failed_urls,
            vec![Some("https://cdn.example.com/lib.js".into())]
        );
    }

    #[test]
    fn failure_without_a_known_request_has_no_url() {
        let log = log();
        log.set_hop(Some(1), Some("https://cdn.example.com/a.css"));
        log.record(Some(2), true, RESET.into());
        log.record(None, true, RESET.into());
        assert_eq!(log.take().failed_urls, vec![None, None]);
    }

    #[test]
    fn take_forgets_requests_of_the_previous_job() {
        let log = log();
        log.set_hop(Some(1), Some("https://cdn.example.com/a.css"));
        log.take();
        log.record(Some(1), true, RESET.into());
        assert_eq!(log.take().failed_urls, vec![None]);
    }
    const LOADER: &str = "net::http_loader";
    const A: &str = "http://127.0.0.1:8765";
    const B: &str = "http://127.0.0.1:9876";

    fn info(log: &NetErrorLog<u32>, task: u32, line: String) {
        log.observe(Some(task), log::Level::Info, LOADER, line);
    }

    fn failure(log: &NetErrorLog<u32>, task: u32) {
        log.observe(Some(task), log::Level::Warn, LOADER, RESET.into());
    }

    #[test]
    fn any_token_method_is_a_request_line() {
        for method in ["X-CUSTOM", "patch", "M.1", "A!#$%&'*+^_`|~9"] {
            let line = format!("{method} request for https://cdn.example.com/x");
            assert_eq!(
                requested_url(LOADER, &line),
                Some("https://cdn.example.com/x"),
                "{method}"
            );
        }
        for bad in ["", "X CUSTOM", "X/1", "X\"Y"] {
            let line = format!("{bad} request for https://cdn.example.com/x");
            assert_eq!(requested_url(LOADER, &line), None, "{bad:?}");
        }
        assert_eq!(requested_url(LOADER, "GET request for "), None);
        assert_eq!(requested_url(LOADER, "GET request for a b"), None);
    }

    /// codex repro on 43b0975: a third-party `X-CUSTOM` fetch 307-redirects to the page's own
    /// origin, the redirect hop skips its (cached) preflight and is reset. It is a same-origin
    /// failure.
    #[test]
    fn custom_method_redirect_to_the_page_origin_is_attributed_to_the_failing_hop() {
        let log = log();
        info(&log, 1, format!("OPTIONS request for {B}/check"));
        info(
            &log,
            1,
            format!("got 204 No Content response for \"{B}/check\""),
        );
        info(&log, 1, format!("X-CUSTOM request for {B}/check"));
        info(
            &log,
            1,
            format!("got 307 Temporary Redirect response for \"{B}/check\""),
        );
        info(&log, 1, format!("X-CUSTOM request for {A}/endpoint"));
        failure(&log, 1);
        assert_eq!(log.take().failed_urls, vec![Some(format!("{A}/endpoint"))]);
    }

    #[test]
    fn unparsed_request_line_makes_the_hop_unknown() {
        let log = log();
        info(&log, 1, format!("GET request for {B}/check"));
        info(
            &log,
            1,
            format!("got 307 Temporary Redirect response for \"{B}/check\""),
        );
        info(&log, 1, format!("X CUSTOM request for {A}/endpoint"));
        failure(&log, 1);
        assert_eq!(log.take().failed_urls, vec![None]);
    }

    #[test]
    fn failure_after_a_response_line_has_no_url() {
        let log = log();
        info(&log, 1, format!("GET request for {B}/check"));
        info(&log, 1, format!("got 200 OK response for \"{B}/check\""));
        failure(&log, 1);
        assert_eq!(log.take().failed_urls, vec![None]);
    }

    #[test]
    fn a_failure_ends_the_hop() {
        let log = log();
        info(&log, 1, format!("GET request for {B}/a.png"));
        failure(&log, 1);
        failure(&log, 1);
        assert_eq!(
            log.take().failed_urls,
            vec![Some(format!("{B}/a.png")), None]
        );
    }

    #[test]
    fn failure_from_another_net_target_has_no_url() {
        let log = log();
        info(&log, 1, format!("GET request for {B}/a.png"));
        log.observe(Some(1), log::Level::Warn, "net::fetch", RESET.into());
        assert_eq!(log.take().failed_urls, vec![None]);
    }
}
