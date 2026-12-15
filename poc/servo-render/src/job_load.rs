//! `reuse` mode: keeping a job's load apart from the previous job's page (#15).
//!
//! One WebView serves many jobs, and `WebView::load` is not a clean start in Servo 0.8.0: the
//! constellation drops the embedder's load without telling it while the WebView already has a
//! navigation pending (one the previous job's page asked for, e.g. a late `location.replace` or a
//! form post), and the previous page keeps running script until it is replaced, so it can ask
//! for more navigations, push history entries with any same-origin URL, commit iframes and set
//! the ready marker. Matching the job's URL cannot tell those apart from the job's document: the
//! previous page can post to, push or navigate to that very URL.
//!
//! So a [`Claim`] first clears the WebView: it loads a `data:` document whose URL is new for each
//! job (the barrier) and waits until the session history shows it. Servo accepts that load only
//! once no navigation is pending, and making it active replaces the previous page, so from then
//! on nothing the previous job caused can request, start or show a top-level document. Only then
//! is the job's URL loaded, by the barrier replacing itself (`location.replace`, run by the
//! embedder in the barrier, which has no script of its own): an embedder load always pushes a
//! history entry, and a barrier entry left behind would be the target of the job page's own
//! `history.back()`, showing internal text (or, two steps back, the previous job's page) as the
//! job's result. So the job's page sees the same history as before the barrier existed. The
//! barrier's navigation to the job's URL is the one navigation request a claim allows. The claim
//! ends once Servo requested the job's document after the barrier and its document is shown (the
//! history's current entry is the job's URL, or it started and a history change followed). While
//! a claim is held the embedder denies every other navigation request, ignores load status and
//! console messages until the job's document starts, and re-issues the pending load while Servo
//! has not taken it. The caller waits for that, bounded by the job's timeout.

use url::Url;

/// The state of one job's load on a reused WebView.
#[derive(Debug)]
pub struct Claim {
    /// The barrier document, until the history shows it.
    barrier: Option<Url>,
    target: Url,
    /// Whether Servo fetches the job's document (not `about:`): only then is it requested.
    fetches: bool,
    requested: bool,
    started: bool,
    committed: bool,
    shown_target: bool,
}

/// Where a claimed load is, for the caller's wait and its timeout message.
#[derive(Debug, PartialEq, Eq)]
pub enum Phase {
    /// The barrier is not shown yet: (re-)issue its load.
    Clearing,
    /// Servo has not requested the job's document yet: (re-)issue the job's load from the
    /// barrier.
    Waiting,
    /// The job's document was requested but is not shown yet.
    Requested,
    /// The job's document is the top-level one: the claim can be dropped.
    Done,
}

impl Claim {
    /// `barrier` must be a URL no page can know (see the module doc).
    pub fn new(target: Url, barrier: Url) -> Self {
        Self {
            barrier: Some(barrier),
            fetches: target.scheme() != "about",
            requested: false,
            target,
            started: false,
            committed: false,
            shown_target: false,
        }
    }

    pub fn phase(&self) -> Phase {
        if self.barrier.is_some() {
            return Phase::Clearing;
        }
        let shown = self.shown_target || (self.started && self.committed);
        match (self.requested, shown) {
            (true, true) => Phase::Done,
            (true, false) => Phase::Requested,
            (false, _) => Phase::Waiting,
        }
    }

    /// The load to (re-)issue while `phase` is `Clearing`.
    pub fn barrier(&self) -> Option<&Url> {
        self.barrier.as_ref()
    }

    /// The caller issued the job's load. Servo makes an `about:` document without a fetch, so it
    /// never reports a request for one: once the barrier is shown nothing is pending and the load
    /// is taken, so it counts as requested here.
    pub fn note_issued(&mut self) {
        if self.barrier.is_none() && !self.fetches {
            self.requested = true;
        }
    }

    /// A top-level document request (`load_web_resource` with `is_for_main_frame`). Returns
    /// whether it is the job's own document, seen for the first time. Before the barrier is shown
    /// every request is the previous page's (or the barrier's), whatever its URL.
    pub fn note_request(&mut self, url: &Url, is_redirect: bool) -> bool {
        if self.barrier.is_some()
            || self.requested
            || is_redirect
            || !same_document(url, &self.target)
        {
            return false;
        }
        self.requested = true;
        true
    }

    /// A new top-level document started (`LoadStatus::Started`). Returns whether it is the job's:
    /// after the barrier and the job's request, only the job's load starts a top-level document
    /// (the barrier has no script and the previous page is gone). Load status and console
    /// messages count from here. An `about:` job's own start can not be told from the barrier's
    /// (which may come after the job's load is issued), so it ends with its history entry only.
    pub fn note_started(&mut self) -> bool {
        if self.barrier.is_some() || !self.fetches || !self.requested || self.started {
            return false;
        }
        self.started = true;
        true
    }

    /// The WebView's session history changed, with `current` its current entry. Servo sends this
    /// after it makes a document active, and for a pushed entry or an iframe commit too.
    ///
    /// Servo's own error page (a missing `file:` page's too) reports no `Started` (observed with
    /// 0.8.0), so the job's document is also shown once the current entry is the job's URL
    /// (an error page keeps the URL Servo was asked to load). Once the barrier is shown, the
    /// job's load is the only thing that can change the history.
    pub fn note_history(&mut self, current: Option<&Url>) {
        if let Some(barrier) = &self.barrier {
            if current == Some(barrier) {
                self.barrier = None;
            }
            return;
        }
        if !self.requested {
            return;
        }
        self.committed = true;
        if current.is_some_and(|url| same_document(url, &self.target)) {
            self.shown_target = true;
        }
    }

    /// Whether a top-level navigation request may proceed: only the barrier's load of the job's
    /// URL, issued once the barrier is shown (the previous page is gone by then) and until the
    /// job's document is shown. An `about:` job counts as requested once issued, so `requested`
    /// alone can not end it.
    pub fn allows_navigation(&self, url: &Url) -> bool {
        self.barrier.is_none() && self.phase() != Phase::Done && same_document(url, &self.target)
    }

    /// Whether load status and console messages are the job's (see `note_started`).
    pub fn counts_page_events(&self) -> bool {
        self.started
    }
}

/// Whether the barrier may navigate to `url`: only the schemes Servo 0.8.0 fetches as a document
/// (`scheme_fetch`: `http`, `https`, `about`, and the `data`, `blob` and `file` handlers).
/// `location.replace` runs a `javascript:` URL as script in the barrier instead of fetching a
/// document, and the re-issue would run it again; any other scheme is Servo's "Unsupported
/// scheme" error page (`load_failed`) when loaded directly, so it is rejected the same way here.
/// One exception: `scheme_fetch` answers `chrome:allowcert` (path exactly `allowcert`, so not
/// `chrome://allowcert`) with a blank page, so a direct (signal-mode) load is `ok` with a blank
/// PNG while this rejects it. That is acceptable: it is Servo's internal certificate-exception
/// URL and has no content a job should render.
pub fn loads_from_barrier(url: &Url) -> bool {
    matches!(
        url.scheme(),
        "http" | "https" | "about" | "data" | "blob" | "file"
    )
}

/// Whether a request is for the job's URL. The fragment is not sent, and HSTS may have upgraded
/// `http` to `https` before Servo asks the embedder (it changes only the scheme).
fn same_document(request: &Url, target: &Url) -> bool {
    let strip = |url: &Url| {
        let mut url = url.clone();
        url.set_fragment(None);
        url
    };
    let (request, target) = (strip(request), strip(target));
    if request == target {
        return true;
    }
    if !(target.scheme() == "http" && request.scheme() == "https") {
        return false;
    }
    let mut upgraded = target;
    upgraded.set_scheme("https").is_ok() && upgraded == request
}

#[cfg(test)]
mod tests {
    use super::*;

    fn url(text: &str) -> Url {
        Url::parse(text).unwrap()
    }

    const BARRIER: &str = "data:text/html,barrier-1";

    /// A claim for `target` whose barrier is already shown.
    fn cleared(target: &str) -> Claim {
        let mut claim = Claim::new(url(target), url(BARRIER));
        claim.note_history(Some(&url(BARRIER)));
        claim
    }

    fn claim() -> Claim {
        cleared("http://example.test/second#top")
    }

    #[test]
    fn job_document_must_be_requested_started_and_committed() {
        let mut claim = claim();
        assert_eq!(claim.phase(), Phase::Waiting);
        assert!(claim.note_request(&url("http://example.test/second"), false));
        assert_eq!(claim.phase(), Phase::Requested);
        assert!(!claim.counts_page_events());
        assert!(claim.note_started());
        assert!(claim.counts_page_events());
        assert_eq!(claim.phase(), Phase::Requested);
        claim.note_history(Some(&url("http://example.test/landing")));
        assert_eq!(claim.phase(), Phase::Done);
    }

    #[test]
    fn commit_notice_before_start_also_ends_the_claim() {
        // Servo activates a document before its parser reports `Started`.
        let mut claim = claim();
        claim.note_request(&url("http://example.test/second"), false);
        claim.note_history(Some(&url("http://example.test/landing")));
        assert_eq!(claim.phase(), Phase::Requested);
        claim.note_started();
        assert_eq!(claim.phase(), Phase::Done);
    }

    #[test]
    fn job_url_shown_without_start_ends_the_claim() {
        // #15 round 7: Servo's error page reports no `Started`; its entry keeps the job's URL,
        // after an HSTS upgrade too.
        let mut claim = claim();
        claim.note_request(&url("https://example.test/second"), false);
        claim.note_history(Some(&url("https://example.test/second")));
        assert_eq!(claim.phase(), Phase::Done);
        assert!(!claim.counts_page_events());
    }

    #[test]
    fn previous_page_cannot_end_the_claim_before_the_barrier_is_shown() {
        // #15 round 8 (P1): the previous page posts to the job's URL, pushes it or moves to its
        // fragment, commits an iframe, or runs a late `location.replace`. All of it lands before
        // the barrier: none of it is the job's document, whatever the URL.
        let mut claim = Claim::new(url("http://example.test/same#new"), url(BARRIER));
        assert_eq!(claim.phase(), Phase::Clearing);
        assert!(!claim.note_request(&url("http://example.test/same"), false));
        assert!(!claim.note_started());
        claim.note_history(Some(&url("http://example.test/same#old")));
        claim.note_history(Some(&url("http://example.test/same")));
        claim.note_history(Some(&url("data:text/html,barrier-0")));
        assert_eq!(claim.phase(), Phase::Clearing);
        assert!(!claim.counts_page_events());
        assert!(!claim.allows_navigation(&url("http://example.test/same")));
        claim.note_history(Some(&url(BARRIER)));
        assert_eq!(claim.phase(), Phase::Waiting);
        // #15 round 9: only the barrier's replacement by the job's URL may navigate.
        assert!(!claim.allows_navigation(&url("http://example.test/other")));
        assert!(claim.allows_navigation(&url("http://example.test/same#new")));
        assert!(claim.note_request(&url("http://example.test/same"), false));
        claim.note_history(Some(&url("http://example.test/same#new")));
        assert_eq!(claim.phase(), Phase::Done);
    }

    #[test]
    fn about_blank_needs_no_request() {
        // #15 round 8 (P2): Servo makes `about:blank` without a fetch.
        let mut claim = Claim::new(url("about:blank"), url(BARRIER));
        claim.note_issued();
        claim.note_history(Some(&url("about:blank")));
        assert_eq!(claim.phase(), Phase::Clearing);
        claim.note_history(Some(&url(BARRIER)));
        assert_eq!(claim.phase(), Phase::Waiting);
        claim.note_issued();
        assert_eq!(claim.phase(), Phase::Requested);
        // The barrier's own start, reported after the job's load was issued.
        assert!(!claim.note_started());
        assert_eq!(claim.phase(), Phase::Requested);
        claim.note_history(Some(&url("about:blank")));
        assert_eq!(claim.phase(), Phase::Done);
    }

    #[test]
    fn a_fetched_job_is_not_requested_by_issuing_it() {
        let mut claim = claim();
        claim.note_issued();
        assert_eq!(claim.phase(), Phase::Waiting);
    }

    #[test]
    fn barrier_change_alone_does_not_show_the_job() {
        // The barrier's own history change ends the clearing only; the job's document still has
        // to be requested and shown.
        let mut claim = claim();
        claim.note_history(Some(&url(BARRIER)));
        assert_eq!(claim.phase(), Phase::Waiting);
        claim.note_request(&url("http://example.test/second"), false);
        claim.note_history(Some(&url(BARRIER)));
        assert_eq!(claim.phase(), Phase::Requested);
    }

    #[test]
    fn redirect_hops_and_repeats_are_not_a_new_request() {
        let mut claim = claim();
        assert!(!claim.note_request(&url("http://example.test/second"), true));
        assert!(claim.note_request(&url("http://example.test/second"), false));
        assert!(!claim.note_request(&url("http://example.test/second"), false));
        assert!(claim.note_started());
        assert!(!claim.note_started());
    }

    #[test]
    fn request_matches_without_fragment_and_after_hsts_upgrade() {
        let target = url("http://example.test/second?q=1#top");
        assert!(same_document(
            &url("http://example.test/second?q=1"),
            &target
        ));
        assert!(same_document(
            &url("https://example.test/second?q=1"),
            &target
        ));
        assert!(!same_document(
            &url("http://example.test/second?q=2"),
            &target
        ));
        assert!(!same_document(
            &url("http://other.test/second?q=1"),
            &target
        ));
        let secure = url("https://example.test/a");
        assert!(!same_document(&url("http://example.test/a"), &secure));
    }

    #[test]
    fn barrier_navigates_only_to_fetched_schemes() {
        for ok in [
            "http://a.test/",
            "https://a.test/",
            "about:blank",
            "data:text/html,x",
            "blob:http://a.test/0",
            "file:///tmp/a.html",
        ] {
            assert!(loads_from_barrier(&url(ok)), "{ok}");
        }
        for denied in [
            "javascript:void(0)",
            "JavaScript:'<h1>x</h1>'",
            "ftp://a.test/",
            "chrome://allowcert",
            "chrome:allowcert",
            "mailto:a@a.test",
        ] {
            assert!(!loads_from_barrier(&url(denied)), "{denied}");
        }
    }
}
