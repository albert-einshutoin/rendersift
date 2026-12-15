//! P0 probe: embed Servo through the `servo` crate (libservo), render offscreen
//! with a `SoftwareRenderingContext`, and write PNGs.
//!
//! Protocol: one JSON job per stdin line. Per job, stdout gets `{"event":"png_written"}` as soon as
//! the native PNG is on disk, then one JSON result line.
//! The process stays up until stdin closes, so the same binary measures both
//! cold (one job, then EOF) and warm (many jobs on one engine) renders.
//!
//! Per job it takes two captures:
//! - `native`: Servo's own readiness rule (`WebView::take_screenshot` waits for
//!   the load event, render-blocking resources, images, web fonts and a
//!   settled frame).
//! - `settled`: after the page sets `window.__p0Ready = true` (the fixture's own
//!   "app finished" signal) plus `settle_ms`. The harness compares the two to
//!   score ready detection.
//!
//! P0.5 additions (all optional, P0 jobs are unchanged):
//! - `out_native: null` skips the native capture and waits for the load event instead
//!   (same as Playwright's `goto(wait_until="load")`).
//! - `stabilize_js` is evaluated once the marker is seen and the top-level document checked
//!   (see `top_document` and `Engine::capture`), before the settle wait.
//! - `probe_js` is evaluated after the settled capture; it must return a string, which is
//!   passed back as `probe_result` (the layout detector returns JSON text).
//!
//! P0.6 (teardown study): `--teardown=<mode>` picks what happens after each job. The default is
//! `signal` (user decision after P0.6); the P0/P0.5 harnesses pass `--teardown=fixed200`, so their
//! reproductions are unchanged.
//! - `fixed200`: drop the WebView, then spin the event loop for a fixed 200 ms (P0/P0.5 behavior).
//! - `none`: drop the WebView and return at once (teardown runs during the next job).
//! - `signal`: drop the WebView, then spin until Servo's memory report lists no live document
//!   (bounded by `SIGNAL_TIMEOUT`); see `live_documents`.
//! - `deferred`: like `fixed200`, but the result line is written before the 200 ms spin.
//! - `reuse`: keep one WebView per viewport size and navigate it (`WebView::load`) per job,
//!   with `session_history_max_length = 0` so the previous document is discarded.
//!
//! `--diag-docs` adds `docs_at_start` (live documents when the job starts) to every result.

use std::cell::{Cell, RefCell};
use std::collections::{HashMap, HashSet};
use std::io::{BufRead, Write};
use std::rc::Rc;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Condvar, Mutex, PoisonError};
use std::time::{Duration, Instant};

use dpi::PhysicalSize;
use serde::{Deserialize, Serialize};
use servo::profile_traits::mem::MemoryReportResult;
use servo::{
    ConsoleLogLevel, EventLoopWaker, JSValue, JavaScriptEvaluationError, LoadStatus,
    NavigationRequest, Preferences, RenderingContext, RgbaImage, Servo, ServoBuilder,
    SoftwareRenderingContext, WebResourceLoad, WebView, WebViewBuilder, WebViewDelegate,
};
use servo_base::generic_channel::GenericCallback;
use url::{Origin, Url};

mod job_load;
mod load_origin;
mod net_errors;
mod top_document;

use job_load::{Claim, Phase};
use top_document::Identity;

const READY_POLL: Duration = Duration::from_millis(50);
const MAX_WAKE_WAIT: Duration = Duration::from_millis(5);
const FIXED_TEARDOWN: Duration = Duration::from_millis(200);
const SIGNAL_TIMEOUT: Duration = Duration::from_millis(1000);
const SIGNAL_POLL: Duration = Duration::from_millis(5);
/// Settled screenshots taken at most per job when navigations keep replacing the checked document.
const MAX_CAPTURES: u32 = 3;
/// `reuse` mode: how often the job's load is re-issued while Servo has not requested it.
const RELOAD_POLL: Duration = Duration::from_millis(100);

#[derive(Clone, Copy, PartialEq, Eq)]
enum Teardown {
    Fixed200,
    None,
    Signal,
    Deferred,
    Reuse,
}

impl Teardown {
    fn parse(name: &str) -> Option<Self> {
        Some(match name {
            "fixed200" => Self::Fixed200,
            "none" => Self::None,
            "signal" => Self::Signal,
            "deferred" => Self::Deferred,
            "reuse" => Self::Reuse,
            _ => return None,
        })
    }
}

struct Args {
    teardown: Teardown,
    diag_docs: bool,
}

fn parse_args() -> Result<Args, String> {
    let mut args = Args {
        teardown: Teardown::Signal,
        diag_docs: false,
    };
    for arg in std::env::args().skip(1) {
        if let Some(mode) = arg.strip_prefix("--teardown=") {
            args.teardown =
                Teardown::parse(mode).ok_or_else(|| format!("unknown teardown mode {mode:?}"))?;
        } else if arg == "--diag-docs" {
            args.diag_docs = true;
        } else {
            return Err(format!("unknown argument {arg:?}"));
        }
    }
    Ok(args)
}

#[derive(Deserialize)]
struct Job {
    id: String,
    url: String,
    width: u32,
    height: u32,
    out_native: Option<String>,
    out_settled: Option<String>,
    timeout_ms: u64,
    settle_ms: u64,
    #[serde(default)]
    stabilize_js: Option<String>,
    #[serde(default)]
    probe_js: Option<String>,
}

#[derive(Serialize, Default)]
struct JobResult {
    id: String,
    status: String,
    error: Option<String>,
    t_native_ms: Option<f64>,
    t_settled_ms: Option<f64>,
    t_load_ms: Option<f64>,
    t_marker_ms: Option<f64>,
    t_probe_ms: Option<f64>,
    probe_result: Option<String>,
    stabilize_error: Option<String>,
    marker_at_native: Option<bool>,
    marker_seen: bool,
    load_complete: bool,
    console_errors: Vec<String>,
    page_errors: Vec<String>,
    /// P0.6: time spent waiting for teardown after the job, inside servo-render (not in `deferred`).
    teardown_ms: Option<f64>,
    /// P0.6 `signal` mode: "docs=0" when the memory report showed no live document, else why not.
    teardown_signal: Option<String>,
    /// P0.6 `--diag-docs`: live documents (memory report) when the job started.
    docs_at_start: Option<i64>,
    /// P0.6: job received -> result ready, inside servo-render (the harness subtracts it from its
    /// own wall clock to see how long the job waited before servo-render picked it up).
    t_job_ms: Option<f64>,
    /// P0.8: subresource loads that failed at the network level during the job (see
    /// `net_errors`), on any origin. A same-origin one (or one of unknown URL) makes an otherwise
    /// ok job `load_failed`; third-party ones only add `third_party_load_warnings`.
    net_error_count: usize,
    net_errors: Vec<String>,
    /// Distinct URLs on other origins than the page whose load failed at the network level (see
    /// `load_origin`). Left out of the result line when empty, so results without one are
    /// unchanged. Listed whatever the status, `load_failed` included.
    #[serde(skip_serializing_if = "Vec::is_empty")]
    third_party_load_warnings: Vec<String>,
    /// #15: why the check of the top-level document (see `top_document`) gave no answer, or why
    /// the settled capture could not be confirmed to show the checked document. The job then
    /// counts the document as the page. Left out of the result line when there is none.
    #[serde(skip_serializing_if = "Vec::is_empty")]
    document_check_warnings: Vec<String>,
}

struct WakeFlag {
    flag: Mutex<bool>,
    cv: Condvar,
}

impl WakeFlag {
    fn wait(&self, timeout: Duration) {
        let guard = self.flag.lock().unwrap_or_else(PoisonError::into_inner);
        let mut guard = if *guard {
            guard
        } else {
            self.cv
                .wait_timeout(guard, timeout)
                .unwrap_or_else(PoisonError::into_inner)
                .0
        };
        *guard = false;
    }
}

#[derive(Clone)]
struct Waker(Arc<WakeFlag>);

impl EventLoopWaker for Waker {
    fn clone_box(&self) -> Box<dyn EventLoopWaker> {
        Box::new(self.clone())
    }
    fn wake(&self) {
        *self.0.flag.lock().unwrap_or_else(PoisonError::into_inner) = true;
        self.0.cv.notify_all();
    }
}

#[derive(Default)]
struct Delegate {
    load_complete: Cell<bool>,
    /// How many new top-level documents Servo started in this WebView (`LoadStatus::Started`:
    /// a fetched page, `file:` included, a `javascript:` or `about:blank` result; not Servo's
    /// error page, an iframe's document, a 204 or download that leaves the page, or
    /// `document.open()`). Only differences are read, so `reset` leaves it alone.
    documents_started: Cell<u64>,
    /// `reuse` mode: the job's load until its document is the top-level one (see `job_load`).
    claim: RefCell<Option<Claim>>,
    /// `reuse` mode: this job's barrier document, which must never be the job's result.
    barrier: RefCell<Option<Url>>,
    crashed: RefCell<Option<String>>,
    console_errors: RefCell<Vec<String>>,
}

impl Delegate {
    /// `reuse` mode: one delegate serves many jobs, so per-job state is cleared before each load,
    /// and the previous page is kept from the job (see `job_load`) until `target` is shown.
    /// Returns the barrier document to load first.
    fn reset(&self, target: Url) -> Url {
        self.load_complete.set(false);
        *self.crashed.borrow_mut() = None;
        self.console_errors.borrow_mut().clear();
        let barrier = Url::parse(&format!("data:text/html,{}", new_tag()))
            .expect("a data: URL with an alphanumeric body parses");
        *self.claim.borrow_mut() = Some(Claim::new(target, barrier.clone()));
        *self.barrier.borrow_mut() = Some(barrier.clone());
        barrier
    }

    /// Whether load status and console messages belong to the job (see `Claim`).
    fn counts_page_events(&self) -> bool {
        self.claim
            .borrow()
            .as_ref()
            .is_none_or(Claim::counts_page_events)
    }

    /// Runs `note` on the claim, if any; drops it once the job's document is shown.
    fn update_claim<T: Default>(&self, note: impl FnOnce(&mut Claim) -> T) -> T {
        let mut claim = self.claim.borrow_mut();
        let Some(held) = claim.as_mut() else {
            return T::default();
        };
        let value = note(held);
        if held.phase() == Phase::Done {
            *claim = None;
        }
        value
    }
}

impl WebViewDelegate for Delegate {
    fn notify_new_frame_ready(&self, webview: WebView) {
        webview.paint();
    }
    fn notify_load_status_changed(&self, _webview: WebView, status: LoadStatus) {
        match status {
            LoadStatus::Started => {
                self.documents_started.set(self.documents_started.get() + 1);
                // The job's own document: anything recorded so far was the previous page's.
                if self.update_claim(Claim::note_started) {
                    self.load_complete.set(false);
                    self.console_errors.borrow_mut().clear();
                }
            }
            LoadStatus::Complete if self.counts_page_events() => self.load_complete.set(true),
            _ => {}
        }
    }
    /// Dropping `load` lets the request continue unchanged.
    fn load_web_resource(&self, _webview: WebView, load: WebResourceLoad) {
        let request = load.request();
        if request.is_for_main_frame {
            let url = request.url.as_url().clone();
            let is_redirect = request.is_redirect;
            self.update_claim(|claim| claim.note_request(&url, is_redirect));
        }
    }
    fn notify_history_changed(&self, _webview: WebView, entries: Vec<Url>, current: usize) {
        self.update_claim(|claim| claim.note_history(entries.get(current)));
    }
    /// While a claim is held, only the previous job's page can ask (see `job_load`): it must not
    /// navigate the job's WebView. The one exception is the barrier replacing itself with the
    /// job's URL. Dropping the request allows it.
    fn request_navigation(&self, _webview: WebView, request: NavigationRequest) {
        let denied = self
            .claim
            .borrow()
            .as_ref()
            .is_some_and(|claim| !claim.allows_navigation(&request.url));
        if denied {
            request.deny();
        }
    }
    fn notify_crashed(&self, _webview: WebView, reason: String, _backtrace: Option<String>) {
        *self.crashed.borrow_mut() = Some(reason);
    }
    fn show_console_message(&self, _webview: WebView, level: ConsoleLogLevel, message: String) {
        if matches!(level, ConsoleLogLevel::Error) && self.counts_page_events() {
            self.console_errors.borrow_mut().push(message);
        }
    }
}

type OpenView = (Rc<SoftwareRenderingContext>, WebView, Rc<Delegate>);

struct View {
    context: Rc<SoftwareRenderingContext>,
    webview: WebView,
    delegate: Rc<Delegate>,
}

struct Engine {
    servo: Servo,
    wake: Arc<WakeFlag>,
    mode: Teardown,
    diag_docs: bool,
    /// `reuse` mode: one live WebView per viewport size.
    views: RefCell<HashMap<(u32, u32), View>>,
}

enum Wait<T> {
    Done(T),
    Crashed(String),
    TimedOut,
}

impl Engine {
    fn new(args: &Args) -> Self {
        let wake = Arc::new(WakeFlag {
            flag: Mutex::new(false),
            cv: Condvar::new(),
        });
        let mut prefs = Preferences::default();
        // Fixtures are served from 127.0.0.1; a system proxy must not interfere.
        prefs.network_http_proxy_uri = String::new();
        prefs.network_https_proxy_uri = String::new();
        if args.teardown == Teardown::Reuse {
            // Evict the previous document from session history on every navigation, so a reused
            // WebView holds one document at a time, like a fresh WebView per job.
            prefs.session_history_max_length = 0;
        }
        if let Err(e) = warm_up_gl() {
            // Not fatal: start-up continues without the mitigation. Whether jobs then fail on
            // their own context is not verified.
            eprintln!("servo-render: GL warm-up failed: {e}");
        }
        let servo = ServoBuilder::default()
            .preferences(prefs)
            .event_loop_waker(Box::new(Waker(wake.clone())))
            .build();
        Self {
            servo,
            wake,
            mode: args.teardown,
            diag_docs: args.diag_docs,
            views: RefCell::new(HashMap::new()),
        }
    }

    /// Live documents in all script threads, from Servo's public memory-report API: every
    /// `Document` adds `url(<doc url>)/js/dom/element-nodes` to the report while it is alive
    /// (servo-script `Document::collect_reports`). `None` if no report arrived before `deadline`.
    fn live_documents(&self, delegate: &Delegate, deadline: Instant) -> Option<i64> {
        let slot: Arc<Mutex<Option<MemoryReportResult>>> = Arc::new(Mutex::new(None));
        let sink = slot.clone();
        let waker = Waker(self.wake.clone());
        let callback = GenericCallback::new(move |result: Result<MemoryReportResult, _>| {
            if let Ok(report) = result {
                *sink.lock().unwrap_or_else(PoisonError::into_inner) = Some(report);
            }
            waker.wake();
        })
        .ok()?;
        self.servo.create_memory_report(callback);
        let report = match self.spin_until(delegate, deadline, || {
            slot.lock().unwrap_or_else(PoisonError::into_inner).take()
        }) {
            Wait::Done(report) => report,
            Wait::Crashed(_) | Wait::TimedOut => return None,
        };
        let docs: HashSet<&str> = report
            .results
            .iter()
            .flat_map(|process| process.reports.iter())
            .filter(|r| r.path.len() == 4 && r.path[1..] == ["js", "dom", "element-nodes"])
            .map(|r| r.path[0].as_str())
            .collect();
        Some(docs.len() as i64)
    }

    /// Spin until the memory report shows no live document, bounded by `SIGNAL_TIMEOUT`.
    fn wait_for_no_documents(&self, delegate: &Delegate) -> String {
        let deadline = Instant::now() + SIGNAL_TIMEOUT;
        loop {
            match self.live_documents(delegate, deadline) {
                Some(0) => return "docs=0".into(),
                Some(n) if Instant::now() >= deadline => return format!("timeout docs={n}"),
                None => return "timeout no-report".into(),
                Some(_) => {}
            }
            let next = (Instant::now() + SIGNAL_POLL).min(deadline);
            let _ = self.spin_until(delegate, next, || None::<()>);
        }
    }

    fn spin_for(&self, delegate: &Delegate, duration: Duration) {
        let _ = self.spin_until(delegate, Instant::now() + duration, || None::<()>);
    }

    /// Post-job wait for the modes that wait after emitting (`deferred`).
    fn after_emit(&self) {
        if self.mode == Teardown::Deferred {
            self.spin_for(&Delegate::default(), FIXED_TEARDOWN);
        }
    }

    fn spin_until<T>(
        &self,
        delegate: &Delegate,
        deadline: Instant,
        mut ready: impl FnMut() -> Option<T>,
    ) -> Wait<T> {
        loop {
            self.servo.spin_event_loop();
            if let Some(reason) = delegate.crashed.borrow().clone() {
                return Wait::Crashed(reason);
            }
            if let Some(value) = ready() {
                return Wait::Done(value);
            }
            let now = Instant::now();
            if now >= deadline {
                return Wait::TimedOut;
            }
            self.wake
                .wait(MAX_WAKE_WAIT.min(deadline.saturating_duration_since(now)));
        }
    }

    fn eval(
        &self,
        webview: &WebView,
        delegate: &Delegate,
        deadline: Instant,
        script: &str,
    ) -> Wait<Result<JSValue, JavaScriptEvaluationError>> {
        let slot = Rc::new(RefCell::new(None));
        let sink = slot.clone();
        webview.evaluate_javascript(script, move |value| *sink.borrow_mut() = Some(value));
        self.spin_until(delegate, deadline, || slot.borrow_mut().take())
    }

    fn screenshot(
        &self,
        webview: &WebView,
        delegate: &Delegate,
        deadline: Instant,
    ) -> Wait<Result<RgbaImage, String>> {
        let slot = Rc::new(RefCell::new(None));
        let sink = slot.clone();
        webview.take_screenshot(None, move |result| {
            *sink.borrow_mut() = Some(result.map_err(|e| format!("{e:?}")));
        });
        self.spin_until(delegate, deadline, || slot.borrow_mut().take())
    }

    fn marker(&self, webview: &WebView, delegate: &Delegate, deadline: Instant) -> bool {
        matches!(
            self.eval(webview, delegate, deadline, "window.__p0Ready === true"),
            Wait::Done(Ok(JSValue::Boolean(true)))
        )
    }

    fn page_errors(
        &self,
        webview: &WebView,
        delegate: &Delegate,
        deadline: Instant,
    ) -> Vec<String> {
        let script = "JSON.stringify(window.__p0Errors || [])";
        match self.eval(webview, delegate, deadline, script) {
            Wait::Done(Ok(JSValue::String(json))) => {
                serde_json::from_str(&json).unwrap_or_else(|_| vec![json])
            }
            Wait::Done(Ok(_)) => Vec::new(),
            Wait::Done(Err(e)) => vec![format!("probe eval failed: {e:?}")],
            Wait::Crashed(reason) => vec![format!("crashed during probe: {reason}")],
            Wait::TimedOut => vec!["probe eval timed out".into()],
        }
    }

    /// Whether the top-level document is the page or Servo's error page (see `top_document`),
    /// marking it with `tag`. Only a crash fails the job: a check that gives no answer is
    /// `Unknown`, which counts as the page (a warning says why), so the check never fails a page.
    fn top_document(
        &self,
        job: &Job,
        webview: &WebView,
        delegate: &Delegate,
        tag: &str,
    ) -> Result<top_document::Shown, (&'static str, String)> {
        use top_document::Shown;
        let deadline = Instant::now() + Duration::from_millis(job.timeout_ms);
        Ok(
            match self.eval(webview, delegate, deadline, &top_document::probe(tag)) {
                Wait::Done(Ok(JSValue::String(value))) => top_document::classify(&value),
                Wait::Done(Ok(other)) => {
                    Shown::Unknown(format!("document check returned a non-string: {other:?}"))
                }
                Wait::Done(Err(e)) => Shown::Unknown(format!("document check eval failed: {e:?}")),
                Wait::Crashed(reason) => {
                    return Err(("crash", format!("document check: page crashed: {reason}")));
                }
                Wait::TimedOut => Shown::Unknown("document check timed out".into()),
            },
        )
    }

    /// Whether the top-level document carries the mark `top_document` set with `tag`.
    /// `None` when that cannot be told (the eval failed or timed out).
    fn still_shown(
        &self,
        job: &Job,
        webview: &WebView,
        delegate: &Delegate,
        tag: &str,
    ) -> Result<Option<bool>, (&'static str, String)> {
        let deadline = Instant::now() + Duration::from_millis(job.timeout_ms);
        match self.eval(webview, delegate, deadline, &top_document::still_shown(tag)) {
            Wait::Done(Ok(JSValue::Boolean(same))) => Ok(Some(same)),
            Wait::Done(_) | Wait::TimedOut => Ok(None),
            Wait::Crashed(reason) => {
                Err(("crash", format!("document check: page crashed: {reason}")))
            }
        }
    }

    fn render(&self, job: &Job) -> JobResult {
        let mut result = JobResult {
            id: job.id.clone(),
            ..JobResult::default()
        };
        if self.diag_docs {
            let deadline = Instant::now() + SIGNAL_TIMEOUT;
            result.docs_at_start = self.live_documents(&Delegate::default(), deadline);
        }
        let start = Instant::now();
        let deadline = start + Duration::from_millis(job.timeout_ms);
        let url = match Url::parse(&job.url) {
            Ok(url) => url,
            Err(e) => return fail(result, "error", format!("bad url: {e}")),
        };
        // `reuse` mode loads the job's URL from the barrier's script, which must never run one.
        if self.mode == Teardown::Reuse && !job_load::loads_from_barrier(&url) {
            return fail(
                result,
                "load_failed",
                format!(
                    "load: unsupported scheme `{}:`: reuse mode loads only http, https, about, data, blob and file URLs",
                    url.scheme()
                ),
            );
        }
        net_errors::reset();
        let job_url = url.clone();
        // `_context` outlives the teardown spin below, as before P0.6.
        let (_context, webview, delegate) = match self.open(job, url) {
            Ok(view) => view,
            Err(e) => return fail(result, "error", e),
        };

        let outcome = self
            .await_job_document(&webview, &delegate, &job_url, deadline)
            .and_then(|()| self.capture(job, &webview, &delegate, start, deadline, &mut result));
        let outcome = outcome.and_then(|shown| {
            // The barrier leaves no history entry, but its text must never pass as the page.
            if webview.url().is_some() && webview.url() == *delegate.barrier.borrow() {
                return Err((
                    "error",
                    "the shown document is the internal barrier, not this job's page".into(),
                ));
            }
            if let top_document::Shown::Unknown(why) = &shown {
                result.document_check_warnings.push(why.clone());
            }
            let page = load_origin::page_origins(&job_url, webview.url().as_ref());
            check_loads(&mut result, net_errors::take(), &page, &shown)
        });
        result.load_complete = delegate.load_complete.get();
        result.console_errors = delegate.console_errors.borrow().clone();
        let failed = outcome.is_err();
        if let Err((status, error)) = outcome {
            result.status = status.into();
            result.error = Some(error);
        } else {
            result.status = "ok".into();
        }
        if self.mode == Teardown::Reuse {
            if failed {
                // Never carry a failed page into the next job: rebuild this view next time.
                self.views.borrow_mut().remove(&(job.width, job.height));
            }
            return result;
        }
        drop(webview);
        let t_teardown = Instant::now();
        match self.mode {
            // Let Servo tear the pipeline down before the next job.
            Teardown::Fixed200 => self.spin_for(&delegate, FIXED_TEARDOWN),
            Teardown::Signal => {
                result.teardown_signal = Some(self.wait_for_no_documents(&delegate))
            }
            Teardown::None | Teardown::Deferred | Teardown::Reuse => {}
        }
        if self.mode != Teardown::Deferred {
            result.teardown_ms = Some(ms(t_teardown.elapsed()));
        }
        result
    }

    /// A WebView showing `url`: a fresh one per job, or in `reuse` mode the cached one for this
    /// viewport size, navigated to `url`.
    fn open(&self, job: &Job, url: Url) -> Result<OpenView, String> {
        let size = (job.width, job.height);
        if self.mode == Teardown::Reuse
            && let Some(view) = self.views.borrow().get(&size)
        {
            view.context
                .make_current()
                .map_err(|e| format!("make_current: {e:?}"))?;
            let barrier = view.delegate.reset(url);
            view.webview.load(barrier);
            return Ok((
                view.context.clone(),
                view.webview.clone(),
                view.delegate.clone(),
            ));
        }
        let context = SoftwareRenderingContext::new(PhysicalSize::new(job.width, job.height))
            .map(Rc::new)
            .map_err(|e| format!("rendering context: {e:?}"))?;
        context
            .make_current()
            .map_err(|e| format!("make_current: {e:?}"))?;
        let delegate = Rc::new(Delegate::default());
        let webview = WebViewBuilder::new(&self.servo, context.clone())
            .delegate(delegate.clone())
            .url(url)
            .build();
        if self.mode == Teardown::Reuse {
            let view = View {
                context: context.clone(),
                webview: webview.clone(),
                delegate: delegate.clone(),
            };
            self.views.borrow_mut().insert(size, view);
        }
        Ok((context, webview, delegate))
    }

    /// `reuse` mode: waits until the barrier and then the job's own document is the top-level one
    /// (see `job_load`), re-issuing each load while Servo has not taken it: Servo drops a load
    /// while the WebView has a navigation pending, and a load issued while the same one is
    /// pending is dropped the same way (the barrier's `location.replace` too: Servo drops a
    /// script navigation while one is awaiting approval or pending), so re-issuing never starts a
    /// second one. The wait is bounded by the job's deadline. A fresh WebView holds no claim.
    fn await_job_document(
        &self,
        webview: &WebView,
        delegate: &Delegate,
        url: &Url,
        deadline: Instant,
    ) -> Result<(), (&'static str, String)> {
        loop {
            let (phase, barrier) = match delegate.claim.borrow().as_ref() {
                None => return Ok(()),
                Some(claim) => (claim.phase(), claim.barrier().cloned()),
            };
            if Instant::now() >= deadline {
                let why = match phase {
                    Phase::Clearing => {
                        "the previous job's page kept a navigation pending, so it was never replaced"
                    }
                    Phase::Waiting => "Servo never requested this job's document",
                    Phase::Requested | Phase::Done => {
                        "this job's document was requested but never shown (no new top-level document became active)"
                    }
                };
                return Err(("timeout", format!("load: timed out: {why}")));
            }
            match (&phase, barrier) {
                (Phase::Clearing, Some(barrier)) => webview.load(barrier),
                // The barrier replaces itself so it leaves no history entry (see `job_load`).
                (Phase::Waiting, _) => {
                    let target =
                        serde_json::to_string(url.as_str()).expect("a string serializes to JSON");
                    webview.evaluate_javascript(format!("location.replace({target})"), |_| {});
                    delegate.update_claim(Claim::note_issued);
                }
                _ => {}
            }
            let next = (Instant::now() + RELOAD_POLL).min(deadline);
            let moved = self.spin_until(delegate, next, || {
                let now = delegate.claim.borrow().as_ref().map(Claim::phase);
                (now.as_ref() != Some(&phase)).then_some(())
            });
            if let Wait::Crashed(reason) = moved {
                return Err(("crash", format!("load: page crashed: {reason}")));
            }
        }
    }

    /// Takes the job's captures and returns what the top-level document of the last one is.
    ///
    /// The document check runs before any caller script (`stabilize_js`, `probe_js`) touches the
    /// document. With a settled capture it marks the document first and, after the screenshot,
    /// asks whether the mark is still there and whether a new top-level document started since
    /// (`top_document::identity`). After a start a new document may be shown: it checks the
    /// shown document and retakes the screenshot (at most `MAX_CAPTURES` in all), so the status
    /// describes the document in the saved PNG. A missing mark with no start is checked again
    /// without a retake: page script can delete the mark, and the capture is retaken only if the
    /// shown document is Servo's error page. Otherwise the PNG is kept with a warning that its
    /// document could not be confirmed. A native-only capture is checked right after its
    /// screenshot, unconfirmed: retaking it would change the cold-render timing the native
    /// capture measures.
    fn capture(
        &self,
        job: &Job,
        webview: &WebView,
        delegate: &Delegate,
        start: Instant,
        deadline: Instant,
        result: &mut JobResult,
    ) -> Result<top_document::Shown, (&'static str, String)> {
        if let Some(out_native) = &job.out_native {
            let image = unwrap_wait(
                self.screenshot(webview, delegate, deadline),
                "native screenshot",
            )?
            .map_err(|e| ("error", format!("native screenshot failed: {e}")))?;
            image
                .save(out_native)
                .map_err(|e| ("error", format!("write png: {e}")))?;
            result.t_native_ms = Some(ms(start.elapsed()));
            // Lets the harness stop the cold clock on its own wall clock, before the probes and teardown below.
            emit(&serde_json::json!({ "event": "png_written", "id": job.id }));
            result.marker_at_native = Some(self.marker(webview, delegate, deadline));
        } else {
            let loaded = self.spin_until(delegate, deadline, || {
                delegate.load_complete.get().then_some(())
            });
            unwrap_wait(loaded, "load event")?;
            result.t_load_ms = Some(ms(start.elapsed()));
        }

        let Some(out_settled) = &job.out_settled else {
            let shown = self.top_document(job, webview, delegate, &new_tag())?;
            result.page_errors = self.page_errors(webview, delegate, deadline);
            return Ok(shown);
        };
        // Wait for the fixture's own "done" marker, polling like the Chromium side.
        loop {
            if self.marker(webview, delegate, deadline) {
                result.marker_seen = true;
                break;
            }
            if Instant::now() >= deadline {
                break;
            }
            let next = (Instant::now() + READY_POLL).min(deadline);
            let _ = self.spin_until(delegate, next, || None::<()>);
        }
        result.t_marker_ms = Some(ms(start.elapsed()));
        let mut started = delegate.documents_started.get();
        let mut tag = new_tag();
        let mut shown = self.top_document(job, webview, delegate, &tag)?;
        if let Some(script) = &job.stabilize_js {
            result.stabilize_error = match self.eval(webview, delegate, deadline, script) {
                Wait::Done(Ok(_)) => None,
                Wait::Done(Err(e)) => Some(format!("{e:?}")),
                Wait::Crashed(reason) => return Err(("crash", format!("stabilize: {reason}"))),
                Wait::TimedOut => Some("stabilize eval timed out".into()),
            };
        }
        let settle = (Instant::now() + Duration::from_millis(job.settle_ms)).min(deadline);
        let _ = self.spin_until(delegate, settle, || None::<()>);
        let settled_deadline = Instant::now() + Duration::from_millis(job.timeout_ms);
        let mut captures = 0;
        let image = loop {
            captures += 1;
            let image = unwrap_wait(
                self.screenshot(webview, delegate, settled_deadline),
                "settled screenshot",
            )?
            .map_err(|e| ("error", format!("settled screenshot failed: {e}")))?;
            // Current here: a new top-level document reports `Started` from its script thread
            // before it runs any script, this eval included, and the event loop spin that
            // receives the eval's reply drains every message sent before it.
            let mark = self.still_shown(job, webview, delegate, &tag)?;
            match top_document::identity(started, delegate.documents_started.get(), mark) {
                Identity::Same => break image,
                Identity::Changed if captures >= MAX_CAPTURES => {
                    return Err((
                        "error",
                        format!(
                            "the top-level document changed during each of {captures} settled captures"
                        ),
                    ));
                }
                // The shown document runs page script (Servo's error page runs none, so it
                // cannot carry the mark): after the last capture it is kept, with a warning.
                Identity::Started if captures >= MAX_CAPTURES => {
                    result.document_check_warnings.push(format!(
                        "could not confirm the settled capture shows the checked document: a new top-level document started during each of {captures} settled captures"
                    ));
                    break image;
                }
                Identity::Changed | Identity::Started => {}
                // Page script on the checked document, or a document started before the check
                // that became active after it: only the second can show Servo's error page,
                // which the check reads without page script interfering. Retake only for that.
                Identity::Unconfirmed(why) => {
                    let (at, now_tag) = (delegate.documents_started.get(), new_tag());
                    let now = self.top_document(job, webview, delegate, &now_tag)?;
                    if !matches!(now, top_document::Shown::ErrorPage(_)) {
                        result.document_check_warnings.push(why);
                        break image;
                    }
                    if captures >= MAX_CAPTURES {
                        return Err((
                            "error",
                            format!(
                                "the top-level document changed during each of {captures} settled captures"
                            ),
                        ));
                    }
                    (started, tag, shown) = (at, now_tag, now);
                    continue;
                }
            }
            // A document may have replaced the checked one: check what is shown now, retake.
            started = delegate.documents_started.get();
            tag = new_tag();
            shown = self.top_document(job, webview, delegate, &tag)?;
        };
        image
            .save(out_settled)
            .map_err(|e| ("error", format!("write png: {e}")))?;
        result.t_settled_ms = Some(ms(start.elapsed()));
        let mut probe_error = None;
        if let Some(script) = &job.probe_js {
            let t_probe = Instant::now();
            let value = unwrap_wait(
                self.eval(webview, delegate, settled_deadline, script),
                "probe",
            )?;
            result.t_probe_ms = Some(ms(t_probe.elapsed()));
            match value {
                Ok(JSValue::String(text)) => result.probe_result = Some(text),
                Ok(other) => probe_error = Some(format!("probe returned a non-string: {other:?}")),
                Err(e) => probe_error = Some(format!("probe eval failed: {e:?}")),
            }
        }
        result.page_errors = self.page_errors(webview, delegate, settled_deadline);
        match (probe_error, &shown) {
            // A caller probe written for the page may well fail on Servo's error page: the job's
            // status stays the document's `load_failed`, and the probe's failure is listed.
            (Some(error), top_document::Shown::ErrorPage(_)) => result.page_errors.push(error),
            (Some(error), _) => return Err(("error", error)),
            (None, _) => {}
        }
        Ok(shown)
    }
}

/// A name, new per check, that `top_document` marks the checked document with. Random, so a
/// document cannot carry the mark by guessing it; new per check, so a document checked earlier
/// in the job does not carry the current one.
fn new_tag() -> String {
    use std::hash::{BuildHasher, Hasher};
    static NEXT: AtomicU64 = AtomicU64::new(0);
    let mut random = std::collections::hash_map::RandomState::new().build_hasher();
    random.write_u64(NEXT.fetch_add(1, Ordering::Relaxed));
    format!("__renderSiftChecked{:016x}", random.finish())
}

/// Start-up SIGSEGV mitigation (docs/servo-start-crash.md). In every crash report, Servo's
/// `SystemFontService` thread (started by `ServoBuilder::build`) crashes in CoreFoundation during
/// its first font enumeration while the main thread creates the first job's GL context (in all 10
/// reports under surfman's `create_context_descriptor`; in 9 explicitly in `CGLChoosePixelFormat`,
/// OpenGL's one-time init; 1 has an unsymbolicated top frame). Hypothesis, not proven: the two
/// inits race on CoreFoundation bundle state. Creating one context here, before Servo exists, runs
/// OpenGL's one-time init first, but only if it succeeds: a failure is logged by the caller and
/// start-up continues unprotected. Only the one-time init moves earlier; the first job still
/// creates its own context while font enumeration may be running. Measured: 7/600 crashes before,
/// 0/600 after. Must be called before `ServoBuilder::build`.
fn warm_up_gl() -> Result<(), String> {
    SoftwareRenderingContext::new(PhysicalSize::new(1, 1))
        .map(drop)
        .map_err(|e| format!("rendering context: {e:?}"))
}

fn unwrap_wait<T>(wait: Wait<T>, what: &str) -> Result<T, (&'static str, String)> {
    match wait {
        Wait::Done(value) => Ok(value),
        Wait::Crashed(reason) => Err(("crash", format!("{what}: page crashed: {reason}"))),
        Wait::TimedOut => Err(("timeout", format!("{what}: timed out"))),
    }
}

/// P0.8: an ok capture whose same-origin subresource loads failed is `load_failed`: the page may
/// show a fallback font or an app that never got its data, so its findings are not the page's.
/// Failed third-party loads are listed in `third_party_load_warnings` and leave the status alone.
/// If the capture shows Servo's error page instead of the page, the page's own document failed
/// (on any origin, redirect hops included): `load_failed`, whatever the network log says, with no
/// warnings, since the failed loads were the document's, not the page's subresources.
fn check_loads(
    result: &mut JobResult,
    seen: net_errors::NetErrors,
    page: &[Origin],
    shown: &top_document::Shown,
) -> Result<(), (&'static str, String)> {
    result.net_error_count = seen.count;
    result.net_errors = seen.messages;
    if let top_document::Shown::ErrorPage(reason) = shown {
        return Err((
            "load_failed",
            format!("the page's document failed to load; Servo showed its error page: {reason}"),
        ));
    }
    let split = load_origin::split(&seen.failed_urls, page);
    result.third_party_load_warnings = split.third_party;
    if split.same_origin == 0 {
        return Ok(());
    }
    // The count is same-origin failures only; the third-party rest is named, not counted in.
    let rest = match seen.count - split.same_origin {
        0 => String::new(),
        n => format!(" (+{n} third-party, see third_party_load_warnings)"),
    };
    Err((
        "load_failed",
        format!(
            "{} subresource load(s) failed at the network level{rest}",
            split.same_origin
        ),
    ))
}

fn fail(mut result: JobResult, status: &str, error: String) -> JobResult {
    result.status = status.into();
    result.error = Some(error);
    result
}

fn ms(d: Duration) -> f64 {
    d.as_secs_f64() * 1000.0
}

fn emit(value: &impl Serialize) {
    let mut out = std::io::stdout().lock();
    let line = serde_json::to_string(value).expect("result serializes");
    let _ = writeln!(out, "{line}");
    let _ = out.flush();
}

fn main() {
    let args = match parse_args() {
        Ok(args) => args,
        Err(e) => {
            eprintln!("servo-render: {e}");
            std::process::exit(2);
        }
    };
    if let Err(e) = net_errors::install() {
        eprintln!("servo-render: {e}");
        std::process::exit(2);
    }
    let started = Instant::now();
    let engine = Engine::new(&args);
    emit(&serde_json::json!({ "event": "ready", "init_ms": ms(started.elapsed()) }));
    for line in std::io::stdin().lock().lines() {
        let Ok(line) = line else { break };
        if line.trim().is_empty() {
            continue;
        }
        match serde_json::from_str::<Job>(&line) {
            Ok(job) => {
                let received = Instant::now();
                let mut result = engine.render(&job);
                result.t_job_ms = Some(ms(received.elapsed()));
                emit(&result);
                engine.after_emit();
            }
            Err(e) => {
                emit(&serde_json::json!({ "status": "error", "error": format!("bad job: {e}") }))
            }
        }
    }
    engine.views.borrow_mut().clear();
    // Dropping `Servo` sends Exit to the constellation and spins until shutdown completes.
    drop(engine);
}

#[cfg(test)]
mod tests {
    use super::*;

    const PAGE: &str = "http://127.0.0.1:8765/b02/index.html";
    const CDN: &str = "https://cdn.example.com/inter.woff2";
    const SAME: &str = "http://127.0.0.1:8765/data.json";

    fn errors(urls: &[&str]) -> net_errors::NetErrors {
        net_errors::NetErrors {
            count: urls.len(),
            messages: urls.iter().map(|u| format!("network error: {u}")).collect(),
            failed_urls: urls.iter().map(|u| Some((*u).to_owned())).collect(),
        }
    }

    fn url(u: &str) -> Url {
        Url::parse(u).unwrap()
    }

    /// One job's check: the job URL, the WebView URL at the end, what the top-level document
    /// is, and the failed loads' URLs.
    fn check_job(
        job: &str,
        document: &str,
        shown: top_document::Shown,
        urls: &[&str],
    ) -> (Result<(), (&'static str, String)>, JobResult) {
        let page = load_origin::page_origins(&url(job), Some(&url(document)));
        let mut result = JobResult::default();
        let outcome = check_loads(&mut result, errors(urls), &page, &shown);
        (outcome, result)
    }

    fn check(urls: &[&str]) -> (Result<(), (&'static str, String)>, JobResult) {
        check_job(PAGE, PAGE, top_document::Shown::Page, urls)
    }

    fn error_page(reason: &str) -> top_document::Shown {
        top_document::Shown::ErrorPage(format!("Could not load the requested page: {reason}"))
    }

    fn document_failed(reason: &str) -> Result<(), (&'static str, String)> {
        Err((
            "load_failed",
            format!(
                "the page's document failed to load; Servo showed its error page: \
                 Could not load the requested page: {reason}"
            ),
        ))
    }

    #[test]
    fn third_party_only_failure_stays_ok_with_a_warning() {
        let (outcome, result) = check(&[CDN, CDN]);
        assert_eq!(outcome, Ok(()));
        assert_eq!(result.third_party_load_warnings, vec![CDN.to_owned()]);
        assert_eq!(result.net_error_count, 2);
    }

    #[test]
    fn error_text_counts_same_origin_failures_and_names_the_third_party_rest() {
        let (outcome, _) = check(&[SAME, SAME]);
        assert_eq!(
            outcome.unwrap_err().1,
            "2 subresource load(s) failed at the network level"
        );
        let (outcome, _) = check(&[CDN, SAME, CDN]);
        assert_eq!(
            outcome.unwrap_err().1,
            "1 subresource load(s) failed at the network level \
             (+2 third-party, see third_party_load_warnings)"
        );
    }

    #[test]
    fn same_origin_failure_is_load_failed() {
        let (outcome, result) = check(&[SAME]);
        let (status, error) = outcome.unwrap_err();
        assert_eq!(status, "load_failed");
        assert_eq!(error, "1 subresource load(s) failed at the network level");
        assert!(result.third_party_load_warnings.is_empty());
    }

    #[test]
    fn mixed_failure_is_load_failed_and_lists_the_third_party_part() {
        let (outcome, result) = check(&[CDN, SAME]);
        assert_eq!(outcome.unwrap_err().0, "load_failed");
        assert_eq!(result.third_party_load_warnings, vec![CDN.to_owned()]);
        assert_eq!(result.net_error_count, 2);
    }

    #[test]
    fn no_failure_leaves_the_result_line_as_before() {
        let (outcome, result) = check(&[]);
        assert_eq!(outcome, Ok(()));
        let line = serde_json::to_value(&result).unwrap();
        assert!(line.get("third_party_load_warnings").is_none());
        assert_eq!(line["net_error_count"], 0);
    }

    #[test]
    fn warnings_are_in_the_result_line() {
        let (_, result) = check(&[CDN]);
        let line = serde_json::to_value(&result).unwrap();
        assert_eq!(line["third_party_load_warnings"], serde_json::json!([CDN]));
    }

    /// Gemini #10 P1 (live cases start-reset, start-refused, start-tls): the job URL redirects
    /// to another origin that resets, refuses or is not TLS. Servo shows its error page, the
    /// WebView URL stays the job URL, and the failed hop looks third-party.
    #[test]
    fn failed_cross_origin_document_redirect_is_load_failed() {
        const START: &str = "http://127.0.0.1:8765/start";
        for (target, reason) in [
            (
                "http://127.0.0.1:8766/reset-landing",
                "client error (SendRequest)",
            ),
            ("http://127.0.0.1:8767/landing", "client error (Connect)"),
            ("https://127.0.0.1:8765/start", "client error (Connect)"),
        ] {
            let (outcome, result) = check_job(START, START, error_page(reason), &[target]);
            assert_eq!(outcome, document_failed(reason), "{target}");
            assert!(result.third_party_load_warnings.is_empty());
            assert_eq!(result.net_error_count, 1);
        }
    }

    /// #15 review P1: an HSTS-preloaded `http://` host is fetched as `https://` with no redirect
    /// hop, and the https load fails.
    #[test]
    fn failed_hsts_upgraded_document_is_load_failed() {
        let job = "http://rendersift-nonexistent.github.com/";
        let hop = "https://rendersift-nonexistent.github.com/";
        let reason = "client error (Connect)";
        let (outcome, result) = check_job(job, job, error_page(reason), &[hop]);
        assert_eq!(outcome, document_failed(reason));
        assert!(result.third_party_load_warnings.is_empty());
    }

    /// #15 review P2: a client-side navigation (`location.replace`, meta refresh) to U on the
    /// page's origin, then U redirects to another origin that fails. The WebView URL is U.
    #[test]
    fn failed_redirect_after_a_client_side_navigation_is_load_failed() {
        let job = "http://127.0.0.1:8765/client-js-then-redir";
        let u = "http://127.0.0.1:8765/start-reset";
        let reason = "client error (SendRequest)";
        let failed = ["http://127.0.0.1:8766/reset-landing"];
        let (outcome, result) = check_job(job, u, error_page(reason), &failed);
        assert_eq!(outcome, document_failed(reason));
        assert!(result.third_party_load_warnings.is_empty());
    }

    /// #15 review P3: the document fails on the page's own origin (the job URL itself, or a
    /// same-origin redirect hop). The error names the document, not a subresource.
    #[test]
    fn failed_same_origin_document_is_a_document_failure() {
        let job = "http://127.0.0.1:8765/same-fail";
        let reason = "client error (SendRequest)";
        for failed in [job, "http://127.0.0.1:8765/reset-local"] {
            let (outcome, _) = check_job(job, job, error_page(reason), &[failed]);
            assert_eq!(outcome, document_failed(reason), "{failed}");
        }
    }

    /// Servo's error page with no network error logged (a failure the log does not cover) is
    /// still a failed document.
    #[test]
    fn error_page_without_a_logged_network_error_is_load_failed() {
        let reason = "ContentSecurityPolicy";
        let (outcome, result) = check_job(PAGE, PAGE, error_page(reason), &[]);
        assert_eq!(outcome, document_failed(reason));
        assert_eq!(result.net_error_count, 0);
    }

    /// #15 review P2: the healthy page has an iframe that navigates itself (JS or meta refresh)
    /// through a redirect, and one dead third-party image. The top-level document is the page.
    #[test]
    fn healthy_page_with_a_navigating_iframe_keeps_third_party_warnings() {
        let job = "http://127.0.0.1:8765/page-iframe-js";
        let image = "http://127.0.0.1:8799/tracker.png";
        let (outcome, result) = check_job(job, job, top_document::Shown::Page, &[image]);
        assert_eq!(outcome, Ok(()));
        assert_eq!(result.third_party_load_warnings, vec![image.to_owned()]);
    }

    /// #15 review P2/P3: a healthy page whose URL ends at the job URL again (A -> B -> A
    /// redirects, or `history.replaceState` back to the job URL) with one dead third-party image.
    #[test]
    fn healthy_page_back_at_the_job_url_keeps_third_party_warnings() {
        let image = "http://127.0.0.1:8799/tracker.png";
        for job in [
            "http://127.0.0.1:8765/back",
            "http://127.0.0.1:8765/rewrite",
            "http://127.0.0.1:8765/spa-start",
        ] {
            let (outcome, result) = check_job(job, job, top_document::Shown::Page, &[image]);
            assert_eq!(outcome, Ok(()), "{job}");
            assert_eq!(result.third_party_load_warnings, vec![image.to_owned()]);
        }
    }

    /// #10 live cases start-ok and third: the document loads (start-ok after a cross-origin
    /// redirect) and a third-party image fails.
    #[test]
    fn loaded_document_with_a_failed_third_party_image_stays_ok() {
        let image = "http://127.0.0.1:8799/x.png";
        let (outcome, result) = check_job(
            "http://127.0.0.1:8765/start-ok",
            "http://127.0.0.1:8766/landing-third",
            top_document::Shown::Page,
            &[image],
        );
        assert_eq!(outcome, Ok(()));
        assert_eq!(result.third_party_load_warnings, vec![image.to_owned()]);
        let (outcome, _) = check(&["http://127.0.0.1:8766/reset.png"]);
        assert_eq!(outcome, Ok(()));
    }

    /// #15 review (P2): a document check that gave no answer counts as the page, so a normal
    /// page stays ok (third-party failures stay warnings, same-origin ones `load_failed`).
    #[test]
    fn unknown_document_counts_as_the_page() {
        let unknown = || top_document::Shown::Unknown("document check eval failed".into());
        let image = "https://cdn.example.com/x.png";
        let (outcome, result) = check_job(PAGE, PAGE, unknown(), &[image]);
        assert_eq!(outcome, Ok(()));
        assert_eq!(result.third_party_load_warnings, vec![image.to_owned()]);
        let (outcome, _) = check_job(PAGE, PAGE, unknown(), &[SAME]);
        assert_eq!(outcome.unwrap_err().0, "load_failed");
    }

    #[test]
    fn warm_up_gl_creates_a_context_before_servo_exists() {
        assert_eq!(warm_up_gl(), Ok(()));
    }

    #[test]
    fn warm_up_gl_can_run_again_after_the_first_init() {
        assert_eq!(warm_up_gl(), Ok(()));
        assert_eq!(warm_up_gl(), Ok(()));
    }
}
