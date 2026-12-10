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
//! - `stabilize_js` is evaluated once the marker is seen, before the settle wait.
//! - `probe_js` is evaluated after the settled capture; it must return a string, which is
//!   passed back as `probe_result` (the layout detector returns JSON text).

use std::cell::{Cell, RefCell};
use std::io::{BufRead, Write};
use std::rc::Rc;
use std::sync::{Arc, Condvar, Mutex, PoisonError};
use std::time::{Duration, Instant};

use dpi::PhysicalSize;
use serde::{Deserialize, Serialize};
use servo::{
    ConsoleLogLevel, EventLoopWaker, JSValue, JavaScriptEvaluationError, LoadStatus, Preferences,
    RenderingContext, RgbaImage, Servo, ServoBuilder, SoftwareRenderingContext, WebView,
    WebViewBuilder, WebViewDelegate,
};
use url::Url;

const READY_POLL: Duration = Duration::from_millis(50);
const MAX_WAKE_WAIT: Duration = Duration::from_millis(5);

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
    crashed: RefCell<Option<String>>,
    console_errors: RefCell<Vec<String>>,
}

impl WebViewDelegate for Delegate {
    fn notify_new_frame_ready(&self, webview: WebView) {
        webview.paint();
    }
    fn notify_load_status_changed(&self, _webview: WebView, status: LoadStatus) {
        if matches!(status, LoadStatus::Complete) {
            self.load_complete.set(true);
        }
    }
    fn notify_crashed(&self, _webview: WebView, reason: String, _backtrace: Option<String>) {
        *self.crashed.borrow_mut() = Some(reason);
    }
    fn show_console_message(&self, _webview: WebView, level: ConsoleLogLevel, message: String) {
        if matches!(level, ConsoleLogLevel::Error) {
            self.console_errors.borrow_mut().push(message);
        }
    }
}

struct Engine {
    servo: Servo,
    wake: Arc<WakeFlag>,
}

enum Wait<T> {
    Done(T),
    Crashed(String),
    TimedOut,
}

impl Engine {
    fn new() -> Self {
        let wake = Arc::new(WakeFlag {
            flag: Mutex::new(false),
            cv: Condvar::new(),
        });
        let mut prefs = Preferences::default();
        // Fixtures are served from 127.0.0.1; a system proxy must not interfere.
        prefs.network_http_proxy_uri = String::new();
        prefs.network_https_proxy_uri = String::new();
        let servo = ServoBuilder::default()
            .preferences(prefs)
            .event_loop_waker(Box::new(Waker(wake.clone())))
            .build();
        Self { servo, wake }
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

    fn page_errors(&self, webview: &WebView, delegate: &Delegate, deadline: Instant) -> Vec<String> {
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

    fn render(&self, job: &Job) -> JobResult {
        let mut result = JobResult {
            id: job.id.clone(),
            ..JobResult::default()
        };
        let start = Instant::now();
        let deadline = start + Duration::from_millis(job.timeout_ms);
        let url = match Url::parse(&job.url) {
            Ok(url) => url,
            Err(e) => return fail(result, "error", format!("bad url: {e}")),
        };
        let context = match SoftwareRenderingContext::new(PhysicalSize::new(job.width, job.height))
        {
            Ok(ctx) => Rc::new(ctx),
            Err(e) => return fail(result, "error", format!("rendering context: {e:?}")),
        };
        if let Err(e) = context.make_current() {
            return fail(result, "error", format!("make_current: {e:?}"));
        }
        let delegate = Rc::new(Delegate::default());
        let webview = WebViewBuilder::new(&self.servo, context.clone())
            .delegate(delegate.clone())
            .url(url)
            .build();

        let outcome = self.capture(job, &webview, &delegate, start, deadline, &mut result);
        result.load_complete = delegate.load_complete.get();
        result.console_errors = delegate.console_errors.borrow().clone();
        if let Err((status, error)) = outcome {
            result.status = status.into();
            result.error = Some(error);
        } else {
            result.status = "ok".into();
        }
        drop(webview);
        // Let Servo tear the pipeline down before the next job.
        let teardown = Instant::now() + Duration::from_millis(200);
        let _ = self.spin_until(&delegate, teardown, || None::<()>);
        result
    }

    fn capture(
        &self,
        job: &Job,
        webview: &WebView,
        delegate: &Delegate,
        start: Instant,
        deadline: Instant,
        result: &mut JobResult,
    ) -> Result<(), (&'static str, String)> {
        if let Some(out_native) = &job.out_native {
            let image =
                unwrap_wait(self.screenshot(webview, delegate, deadline), "native screenshot")?
                    .map_err(|e| ("error", format!("native screenshot failed: {e}")))?;
            image
                .save(out_native)
                .map_err(|e| ("error", format!("write png: {e}")))?;
            result.t_native_ms = Some(ms(start.elapsed()));
            // Lets the harness stop the cold clock on its own wall clock, before the probes and teardown below.
            emit(&serde_json::json!({ "event": "png_written", "id": job.id }));
            result.marker_at_native = Some(self.marker(webview, delegate, deadline));
        } else {
            let loaded = self.spin_until(delegate, deadline, || delegate.load_complete.get().then_some(()));
            unwrap_wait(loaded, "load event")?;
            result.t_load_ms = Some(ms(start.elapsed()));
        }

        let Some(out_settled) = &job.out_settled else {
            result.page_errors = self.page_errors(webview, delegate, deadline);
            return Ok(());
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
        let image = unwrap_wait(
            self.screenshot(webview, delegate, settled_deadline),
            "settled screenshot",
        )?
        .map_err(|e| ("error", format!("settled screenshot failed: {e}")))?;
        image
            .save(out_settled)
            .map_err(|e| ("error", format!("write png: {e}")))?;
        result.t_settled_ms = Some(ms(start.elapsed()));
        if let Some(script) = &job.probe_js {
            let t_probe = Instant::now();
            let value = unwrap_wait(self.eval(webview, delegate, settled_deadline, script), "probe")?;
            result.t_probe_ms = Some(ms(t_probe.elapsed()));
            result.probe_result = Some(match value {
                Ok(JSValue::String(text)) => text,
                Ok(other) => return Err(("error", format!("probe returned a non-string: {other:?}"))),
                Err(e) => return Err(("error", format!("probe eval failed: {e:?}"))),
            });
        }
        result.page_errors = self.page_errors(webview, delegate, settled_deadline);
        Ok(())
    }
}

fn unwrap_wait<T>(wait: Wait<T>, what: &str) -> Result<T, (&'static str, String)> {
    match wait {
        Wait::Done(value) => Ok(value),
        Wait::Crashed(reason) => Err(("crash", format!("{what}: page crashed: {reason}"))),
        Wait::TimedOut => Err(("timeout", format!("{what}: timed out"))),
    }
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
    let started = Instant::now();
    let engine = Engine::new();
    emit(&serde_json::json!({ "event": "ready", "init_ms": ms(started.elapsed()) }));
    for line in std::io::stdin().lock().lines() {
        let Ok(line) = line else { break };
        if line.trim().is_empty() {
            continue;
        }
        match serde_json::from_str::<Job>(&line) {
            Ok(job) => emit(&engine.render(&job)),
            Err(e) => emit(&serde_json::json!({ "status": "error", "error": format!("bad job: {e}") })),
        }
    }
    // Dropping `Servo` sends Exit to the constellation and spins until shutdown completes.
    drop(engine);
}
