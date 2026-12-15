//! Did the page's own document load? Asked of the top-level document the capture shows.
//!
//! When Servo 0.8.0 cannot load a navigation's document (a network error on the job URL, on a
//! redirect hop on any origin, after an HSTS upgrade, or on a later client-side navigation), it
//! does not fail the navigation: it shows inline content of its own (`resources/neterror.html`,
//! `badcert.html` or `crash.html`, see `ServoParser::process_response` in servo-script), and the
//! WebView URL stays the navigation's URL. Servo logs nothing and tells the embedder nothing on
//! that path, and neither the network log nor Servo's request hook can tell that failed fetch
//! apart from a subresource or an iframe navigation, so servo-render asks the shown document.
//!
//! Servo builds that inline content in a document whose origin it then makes opaque
//! (`Document::mark_as_internal`). A page served over http(s) has an opaque origin only when it is
//! sandboxed (CSP `sandbox`); `file:` and `data:` pages have one too. So a document is Servo's
//! error page when its origin is opaque (`document.domain` is empty) and its elements, element
//! for element, and their texts are one of those templates. Both are Servo 0.8.0 facts; re-check
//! them, with the live cases of the #15 evidence, after a Servo bump.
//!
//! The check runs in the page's own JavaScript realm (Servo has no isolated world), so the page
//! can tamper with every built-in it uses. It is written so tampering can only make it fail or
//! read a document as a page, not make a page look like Servo's error page: it returns plain
//! strings (no `JSON.stringify`, no `toJSON`), reads `document.domain` through the getter on
//! `Document.prototype` (not an own property the page defined on `document`), and returns
//! `page` before reading anything else when the origin is not opaque. Servo's templates run no
//! page code, so on a real error page the check fails only if the caller's own scripts broke it.
//! The one way left to be read as the error page is to replace that built-in getter (or
//! `Object.getOwnPropertyDescriptor`) and rebuild one of the templates element for element.

/// Separates the fields of the check's result; not in Servo's templates.
const SEP: char = '\u{1}';

/// Evaluated in the top-level document (Servo runs embedder scripts in the WebView's top-level
/// browsing context, never in an iframe). Marks the document with `tag` (see [`still_shown`]),
/// then returns `page` for a document with an origin of its own, or, for an opaque one, the
/// fields [`classify`] matches against the templates: `opaque`, the title, every element's name
/// (with its `id`) in document order, then the text of each `<body>` child that is a `p` or a
/// `button` (empty for the others). A text cut inside a surrogate pair reaches Rust with U+FFFD
/// (Servo converts lossily); the error texts are far shorter than the cut.
pub fn probe(tag: &str) -> String {
    format!(
        r##"(function (tag) {{
  document[tag] = true;
  var domain = Object.getOwnPropertyDescriptor(Document.prototype, "domain").get.call(document);
  if (domain !== "") return "page";
  var sep = "\u0001";
  var shape = "";
  var all = document.getElementsByTagName("*");
  for (var i = 0; i < all.length; i++) {{
    shape += (i ? " " : "") + all[i].localName + (all[i].id ? "#" + all[i].id : "");
  }}
  var texts = "";
  var kids = document.body ? document.body.children : [];
  for (var j = 0; j < kids.length; j++) {{
    var name = kids[j].localName;
    texts += sep + (name === "p" || name === "button" ? kids[j].textContent.slice(0, 1000) : "");
  }}
  return "opaque" + sep + document.title + sep + shape + texts;
}})({tag:?})"##
    )
}

/// Evaluated after a capture: whether the document [`probe`] marked with `tag` still carries the
/// mark. Page script can delete the mark, and can copy it to the next page it loads (the key is
/// an own property of `document`), so the mark alone proves nothing; see [`identity`].
pub fn still_shown(tag: &str) -> String {
    format!("document[{tag:?}] === true")
}

/// Whether a capture shows the document checked before it.
#[derive(Debug, PartialEq)]
pub enum Identity {
    /// It still carries the mark, and no new top-level document started since the check.
    Same,
    /// The mark is gone and a new top-level document started since the check: a navigation
    /// may have committed during the capture.
    Changed,
    /// It carries the mark, but a new top-level document started since the check: either that
    /// document copied the mark (page script can read its key), or it was not shown yet.
    Started,
    /// The mark is gone or unreadable and no new top-level document started since the check;
    /// the text says why. Page script on the checked document can do that (delete the mark,
    /// `document.open()`, an iframe or a 204 navigation, none of which starts a top-level
    /// document), and so can a document that reports no start (Servo's error page) or started
    /// before the check and became active after it, so the caller checks the shown document again.
    Unconfirmed(String),
}

/// Decides [`Identity`] from [`still_shown`]'s answer (`None` when the eval gave none) and the
/// embedder's count of new top-level documents (`LoadStatus::Started`), read before the check and
/// again after the capture. Servo reports `Started` for a new top-level document its loaders
/// initialize (a fetched page, a `javascript:` URL result, `about:blank`) before that document
/// runs any script, so such a document shown after the check moved the count unless it started
/// before the check. Servo's error page (a missing `file:` page included) reports no `Started`
/// (observed with 0.8.0); it runs no script that could keep the mark, so it shows up as a
/// missing mark. Servo drops a `Started` that directly follows another one (`WebView` keeps a
/// status only if it changed), so a document replaced before it reached `HeadParsed` hides the next one's
/// start; that shows up as a missing mark. The mark is new per check, so a document from earlier
/// in the job (back in history) does not carry it.
pub fn identity(started_at_check: u64, started_now: u64, mark: Option<bool>) -> Identity {
    let started = started_now != started_at_check;
    match (mark, started) {
        (Some(true), false) => Identity::Same,
        (Some(true), true) => Identity::Started,
        (_, true) => Identity::Changed,
        (Some(false), false) => Identity::Unconfirmed(
            "could not confirm the settled capture shows the checked document: the check's mark is gone, and no new top-level document started since the check"
                .into(),
        ),
        (None, false) => Identity::Unconfirmed(
            "could not confirm the settled capture shows the checked document: the check's mark could not be read, and no new top-level document started since the check"
                .into(),
        ),
    }
}

/// What the top-level document is at the end of the capture.
#[derive(Debug, PartialEq)]
pub enum Shown {
    /// A document Servo loaded (healthy or not, it is the page's own content).
    Page,
    /// Servo's own error content instead of the page; the text says why.
    ErrorPage(String),
    /// The check gave no readable answer (the text says why). Treated as a page: the check must
    /// never fail a page, and on an error page only the caller's own scripts can break it.
    Unknown(String),
}

/// `neterror.html`.
const NET_ERROR_TITLE: &str = "Error loading page";
const NET_ERROR_SHAPE: &str = "html head title body p";
const NET_ERROR_TEXT: &str = "Could not load the requested page:";
/// `badcert.html`: the reason, its two buttons, the certificate bytes and its script.
const CERT_ERROR_TITLE: &str = "Certificate error";
const CERT_ERROR_SHAPE: &str = "html head title body p button#leave button#allow div#bytes script";
const CERT_ERROR_BUTTONS: [&str; 2] = ["Go back (recommended)", "Allow certificate temporarily"];
/// `crash.html`: no title; the details are in `<pre><plaintext>`.
const CRASH_SHAPE: &str = "html head body p button pre plaintext";
const CRASH_TEXT: &str = "Servo crashed!";
const CRASH_BUTTON: &str = "Reload";
/// Longest error text kept in the job's `error`.
const MAX_TEXT: usize = 200;

/// Read [`probe`]'s result. Any value it never returns is [`Shown::Unknown`].
pub fn classify(value: &str) -> Shown {
    if value == "page" {
        return Shown::Page;
    }
    let fields: Vec<String> = value.split(SEP).map(normalize).collect();
    let [head, title, shape, texts @ ..] = fields.as_slice() else {
        return unknown(value);
    };
    if head != "opaque" {
        return unknown(value);
    }
    let texts: Vec<&str> = texts.iter().map(String::as_str).collect();
    let reason = match (title.as_str(), shape.as_str(), texts.as_slice()) {
        (NET_ERROR_TITLE, NET_ERROR_SHAPE, [text]) if text.starts_with(NET_ERROR_TEXT) => {
            (*text).to_owned()
        }
        (CERT_ERROR_TITLE, CERT_ERROR_SHAPE, [reason, leave, allow, "", ""])
            if [*leave, *allow] == CERT_ERROR_BUTTONS =>
        {
            format!("{CERT_ERROR_TITLE}: {reason}")
        }
        ("", CRASH_SHAPE, [CRASH_TEXT, CRASH_BUTTON, ""]) => CRASH_TEXT.to_owned(),
        _ => return Shown::Page,
    };
    Shown::ErrorPage(cut(&reason))
}

fn normalize(text: &str) -> String {
    text.split_whitespace().collect::<Vec<_>>().join(" ")
}

fn cut(text: &str) -> String {
    text.chars().take(MAX_TEXT).collect()
}

fn unknown(value: &str) -> Shown {
    Shown::Unknown(format!("document check returned {:?}", cut(value)))
}

#[cfg(test)]
mod tests {
    use super::*;

    /// What [`probe`] returns for an opaque document.
    fn opaque(title: &str, shape: &str, texts: &[&str]) -> String {
        let mut value = format!("opaque{SEP}{title}{SEP}{shape}");
        for text in texts {
            value.push(SEP);
            value.push_str(text);
        }
        value
    }

    /// `neterror.html` as filled in for the reviewers' cases (#15).
    fn net_error(reason: &str) -> String {
        let text = format!("Could not load the requested page: {reason}");
        opaque(NET_ERROR_TITLE, NET_ERROR_SHAPE, &[&text])
    }

    fn bad_cert(reason: &str) -> String {
        let [leave, allow] = CERT_ERROR_BUTTONS;
        opaque(
            CERT_ERROR_TITLE,
            CERT_ERROR_SHAPE,
            &[reason, leave, allow, "", ""],
        )
    }

    #[test]
    fn servo_network_error_page_is_an_error_page() {
        for reason in ["client error (Connect)", "client error (SendRequest)"] {
            assert_eq!(
                classify(&net_error(reason)),
                Shown::ErrorPage(format!("Could not load the requested page: {reason}"))
            );
        }
    }

    #[test]
    fn certificate_and_crash_pages_are_error_pages() {
        assert_eq!(
            classify(&bad_cert("\n  invalid peer certificate: UnknownIssuer\n")),
            Shown::ErrorPage("Certificate error: invalid peer certificate: UnknownIssuer".into())
        );
        let crash = opaque("", CRASH_SHAPE, &[CRASH_TEXT, CRASH_BUTTON, ""]);
        assert_eq!(classify(&crash), Shown::ErrorPage(CRASH_TEXT.into()));
    }

    #[test]
    fn long_error_text_is_cut() {
        let Shown::ErrorPage(text) = classify(&net_error(&"😀".repeat(1000))) else {
            panic!("not an error page");
        };
        assert_eq!(text.chars().count(), MAX_TEXT);
    }

    #[test]
    fn page_on_its_own_origin_is_a_page() {
        assert_eq!(classify("page"), Shown::Page);
    }

    /// CSP `sandbox` pages (raw file hosts send it) and `file:`/`data:` pages have an opaque
    /// origin too: only a document that is one of the templates is the error page.
    #[test]
    fn opaque_page_that_is_not_a_template_is_a_page() {
        assert_eq!(
            classify(&opaque("", "html head body pre", &[""])),
            Shown::Page
        );
        let text = "Could not load the requested page: demo";
        let with_script = opaque(
            NET_ERROR_TITLE,
            "html head title body p script",
            &[text, ""],
        );
        assert_eq!(classify(&with_script), Shown::Page);
        let other_text = opaque(NET_ERROR_TITLE, NET_ERROR_SHAPE, &["something else"]);
        assert_eq!(classify(&other_text), Shown::Page);
    }

    /// #15 review (P2): a normal page whose text has an emoji where the old check cut it is a
    /// page; the check returns `page` before reading any text. An opaque page cut there reaches
    /// Rust with U+FFFD and is read like any other.
    #[test]
    fn normal_page_with_an_emoji_at_the_cut_is_a_page() {
        assert_eq!(classify("page"), Shown::Page);
        let text = format!("{}\u{fffd}", "あ".repeat(999));
        assert_eq!(
            classify(&opaque("Shop", "html head title body p", &[&text])),
            Shown::Page
        );
    }

    /// #15 review (P2): a sandboxed, file: or data: page titled like `badcert.html` is a page.
    #[test]
    fn page_titled_certificate_error_is_a_page() {
        let page = opaque(CERT_ERROR_TITLE, "html head title body p", &["hello"]);
        assert_eq!(classify(&page), Shown::Page);
        let article = opaque(CERT_ERROR_TITLE, "html head title body article h1 p", &[""]);
        assert_eq!(classify(&article), Shown::Page);
        let wrong_buttons = opaque(
            CERT_ERROR_TITLE,
            CERT_ERROR_SHAPE,
            &["bad", "Back", "Allow", "", ""],
        );
        assert_eq!(classify(&wrong_buttons), Shown::Page);
    }

    /// #15 review: an untitled opaque page starting with crash.html's text is a page.
    #[test]
    fn untitled_page_starting_like_the_crash_page_is_a_page() {
        let page = opaque(
            "",
            "html head body p",
            &["Servo crashed! Troubleshooting guide"],
        );
        assert_eq!(classify(&page), Shown::Page);
        let page = opaque(
            "",
            CRASH_SHAPE,
            &["Servo crashed! Troubleshooting", "Reload", ""],
        );
        assert_eq!(classify(&page), Shown::Page);
    }

    /// #15 review (P2): a value the check never returns (a page tampered with the built-ins it
    /// uses) is not the error page and not a failure: the caller keeps the page, with a warning.
    #[test]
    fn unexpected_probe_value_is_not_a_failure() {
        for value in ["\"legacy\"", "custom", "", "opaque", "opaque\u{1}title"] {
            assert!(matches!(classify(value), Shown::Unknown(_)), "{value:?}");
        }
    }

    #[test]
    fn probe_and_tag_check_quote_the_tag() {
        assert!(probe("__rs1").ends_with(r#"})("__rs1")"#));
        assert_eq!(still_shown("__rs1"), r#"document["__rs1"] === true"#);
    }

    #[test]
    fn mark_lost_on_the_same_document_is_unconfirmed() {
        // #15 review: the page deletes the mark, and may also `document.open()` / `write()` /
        // `close()` itself, or (round 7, P2) navigate an iframe or to a 204; none of them starts
        // a top-level document.
        assert!(matches!(
            identity(3, 3, Some(false)),
            Identity::Unconfirmed(_)
        ));
        assert!(matches!(identity(3, 3, None), Identity::Unconfirmed(_)));
    }

    #[test]
    fn new_document_after_the_check_is_a_change() {
        // A navigation that committed during the capture: the new document has no mark.
        assert_eq!(identity(3, 4, Some(false)), Identity::Changed);
        // ... or one whose script makes the mark check fail.
        assert_eq!(identity(3, 5, None), Identity::Changed);
    }

    #[test]
    fn marked_document_with_no_start_since_the_check_is_the_same() {
        assert_eq!(identity(3, 3, Some(true)), Identity::Same);
    }

    #[test]
    fn mark_carried_to_a_started_document_is_not_the_same() {
        // #15 review (P3): the checked page passes the mark's key to the next page it loads,
        // which sets it again; round 7 (P3): also a `javascript:` URL result, which needs no fetch.
        assert_eq!(identity(3, 4, Some(true)), Identity::Started);
    }
}
