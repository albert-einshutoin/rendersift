//! `reuse` mode: keeping a job's load apart from the previous job's page (#15).
//!
//! One WebView serves many jobs, and `WebView::load` is not a clean start in Servo 0.8.0: the
//! constellation drops the embedder's load without telling it while the WebView already has a
//! navigation pending (one the previous job's page asked for, e.g. a late `location.replace`),
//! and the previous page keeps running script, so it can ask for more navigations, set the ready
//! marker and answer the job's scripts until the job's own document replaces it.
//!
//! A [`Claim`] tracks the job's load from `WebView::load` until its document is the top-level one.
//! While a claim is held the embedder denies every navigation request (they can only come from
//! the previous page: the job's own document asks only once it has committed, see `note_history`),
//! ignores the previous page's load status and console messages, and re-issues the load until
//! Servo requests the job's document. The claim ends at the first history change after that
//! request that shows the job's document: one whose current entry is the job's URL, or any one
//! once the job's document has started. The caller waits for that, bounded by the job's timeout.

use url::Url;

/// The state of one job's load on a reused WebView.
#[derive(Debug)]
pub struct Claim {
    target: Url,
    requested: bool,
    started: bool,
    committed: bool,
    shown_target: bool,
}

/// Where a claimed load is, for the caller's wait and its timeout message.
#[derive(Debug, PartialEq, Eq)]
pub enum Phase {
    /// Servo has not requested the job's document yet: re-issue the load.
    Waiting,
    /// The job's document was requested but is not shown yet.
    Requested,
    /// The job's document is the top-level one: the claim can be dropped.
    Done,
}

impl Claim {
    pub fn new(target: Url) -> Self {
        Self {
            target,
            requested: false,
            started: false,
            committed: false,
            shown_target: false,
        }
    }

    pub fn phase(&self) -> Phase {
        let shown = self.shown_target || (self.started && self.committed);
        match (self.requested, shown) {
            (_, true) => Phase::Done,
            (true, false) => Phase::Requested,
            (false, false) => Phase::Waiting,
        }
    }

    /// A top-level document request (`load_web_resource` with `is_for_main_frame`). Returns
    /// whether it is the job's own document, seen for the first time: the caller then drops the
    /// per-job state the previous page may have set. Every other request is the previous page's
    /// (one it was allowed before the claim, or an iframe of it) and is ignored.
    pub fn note_request(&mut self, url: &Url, is_redirect: bool) -> bool {
        if self.requested || is_redirect || !same_document(url, &self.target) {
            return false;
        }
        self.requested = true;
        true
    }

    /// A new top-level document started (`LoadStatus::Started`). Returns whether it is the job's:
    /// Servo started no top-level document between the job's request and its document, since the
    /// previous page's navigations are denied and the one Servo already had pending was the
    /// reason the job's earlier loads were dropped. Load status and console messages count from
    /// here.
    pub fn note_started(&mut self) -> bool {
        if !self.requested || self.started {
            return false;
        }
        self.started = true;
        true
    }

    /// The WebView's session history changed, with `current` its current entry. Servo sends
    /// this after it makes a document active: the job's, but also an iframe of the previous page
    /// (its entry has the previous page's URL), so it counts only after the job's request.
    ///
    /// Servo's own error page and a `file:` page never report `Started` (observed with 0.8.0),
    /// so the job's document is shown once the current entry is the job's URL (an error page
    /// keeps the URL Servo was asked to load), or once it started and any change followed.
    pub fn note_history(&mut self, current: Option<&Url>) {
        if !self.requested {
            return;
        }
        self.committed = true;
        if current.is_some_and(|url| same_document(url, &self.target)) {
            self.shown_target = true;
        }
    }

    /// Whether load status and console messages are the job's (see `note_started`).
    pub fn counts_page_events(&self) -> bool {
        self.started
    }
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

    fn claim() -> Claim {
        Claim::new(url("http://example.test/second#top"))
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
        // #15 round 7: Servo's error page (and a `file:` page) reports no `Started`; its entry
        // keeps the job's URL, after an HSTS upgrade too.
        let mut claim = claim();
        claim.note_request(&url("https://example.test/second"), false);
        claim.note_history(Some(&url("https://example.test/second")));
        assert_eq!(claim.phase(), Phase::Done);
        assert!(!claim.counts_page_events());
    }

    #[test]
    fn previous_page_iframe_commit_does_not_end_the_claim() {
        // An iframe of the previous page commits while the job's document is in flight: the
        // entry has the previous page's URL and nothing started.
        let mut claim = claim();
        claim.note_request(&url("http://example.test/second"), false);
        claim.note_history(Some(&url("http://example.test/first")));
        claim.note_history(None);
        assert_eq!(claim.phase(), Phase::Requested);
    }

    #[test]
    fn previous_page_documents_do_not_count() {
        // #15 round 7 (P1): the previous job's page ran `location.replace("/last")`, allowed
        // before the claim; it is requested, starts and commits while the job's load waits.
        let mut claim = claim();
        assert!(!claim.note_request(&url("http://example.test/last"), false));
        assert!(!claim.note_started());
        claim.note_history(Some(&url("http://example.test/second")));
        assert_eq!(claim.phase(), Phase::Waiting);
        assert!(!claim.counts_page_events());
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
}
