//! Did the page's own document load? Asked of the top-level document the capture shows.
//!
//! When Servo 0.8.0 cannot load a navigation's document (a network error on the job URL, on a
//! redirect hop on any origin, after an HSTS upgrade, or on a later client-side navigation), it
//! does not fail the navigation: it shows inline content of its own (`resources/neterror.html`,
//! `badcert.html` or `crash.html`, see `ServoParser::process_response` in servo-script), and the
//! WebView URL stays the navigation's URL. Neither the network log nor Servo's request hook can
//! tell that failed fetch apart from a subresource or an iframe navigation, so servo-render asks
//! the shown document instead, after the capture.
//!
//! Servo builds that inline content in a document whose origin it then makes opaque
//! (`Document::mark_as_internal`), which a page served over http(s) never has unless it is
//! sandboxed (CSP `sandbox`). So a document is Servo's error page when its origin is opaque
//! (`document.domain` is empty) and it is one of those templates. Both are Servo 0.8.0 facts;
//! re-check them, with the live cases of the #15 evidence, after a Servo bump.

use serde::Deserialize;

/// Evaluated in the top-level document (Servo runs embedder scripts in the WebView's top-level
/// browsing context, never in an iframe). Returns a JSON string, read by [`classify`].
pub const PROBE: &str = r#"JSON.stringify({
  opaque: document.domain === "",
  title: document.title,
  text: ((document.body && document.body.textContent) || "").slice(0, 400)
})"#;

/// What the top-level document is at the end of the capture.
#[derive(Debug, PartialEq)]
pub enum Shown {
    /// A document Servo loaded (healthy or not, it is the page's own content).
    Page,
    /// Servo's own error content instead of the page; the text says why.
    ErrorPage(String),
}

#[derive(Deserialize)]
struct Probe {
    opaque: bool,
    title: String,
    text: String,
}

/// `neterror.html`: `<title>Error loading page</title>`, body `Could not load the requested
/// page: ${reason}`.
const NET_ERROR_TITLE: &str = "Error loading page";
const NET_ERROR_TEXT: &str = "Could not load the requested page:";
/// `badcert.html`: `<title>Certificate error</title>`; its body has buttons and a script.
const CERT_ERROR_TITLE: &str = "Certificate error";
/// `crash.html`: no title, body starts `Servo crashed!`.
const CRASH_TEXT: &str = "Servo crashed!";
/// Longest error text kept in the job's `error`.
const MAX_TEXT: usize = 200;

/// Read [`PROBE`]'s result. Anything that is not that JSON is an error: the check did not run.
pub fn classify(probe: &str) -> Result<Shown, String> {
    let probe: Probe = serde_json::from_str(probe)
        .map_err(|e| format!("document check returned {probe:?}: {e}"))?;
    let text = probe.text.split_whitespace().collect::<Vec<_>>().join(" ");
    if !probe.opaque {
        return Ok(Shown::Page);
    }
    let reason = if probe.title == NET_ERROR_TITLE && text.starts_with(NET_ERROR_TEXT) {
        text.chars().take(MAX_TEXT).collect()
    } else if probe.title == CERT_ERROR_TITLE {
        CERT_ERROR_TITLE.to_owned()
    } else if probe.title.is_empty() && text.starts_with(CRASH_TEXT) {
        CRASH_TEXT.to_owned()
    } else {
        return Ok(Shown::Page);
    };
    Ok(Shown::ErrorPage(reason))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn probe(opaque: bool, title: &str, text: &str) -> String {
        serde_json::json!({ "opaque": opaque, "title": title, "text": text }).to_string()
    }

    /// `textContent` of `neterror.html`'s body, as filled in for the reviewers' cases (#15).
    fn net_error(reason: &str) -> String {
        let text = format!("\n  Could not load the requested page: {reason}\n");
        probe(true, NET_ERROR_TITLE, &text)
    }

    #[test]
    fn servo_network_error_page_is_an_error_page() {
        for reason in ["client error (Connect)", "client error (SendRequest)"] {
            assert_eq!(
                classify(&net_error(reason)),
                Ok(Shown::ErrorPage(format!(
                    "Could not load the requested page: {reason}"
                )))
            );
        }
    }

    #[test]
    fn certificate_and_crash_pages_are_error_pages() {
        let cert = probe(
            true,
            CERT_ERROR_TITLE,
            "\n  bad cert\n  Go back (recommended)",
        );
        assert_eq!(
            classify(&cert),
            Ok(Shown::ErrorPage("Certificate error".into()))
        );
        let crash = probe(true, "", "Servo crashed!\n\nReload\n\npanic at ...");
        assert_eq!(
            classify(&crash),
            Ok(Shown::ErrorPage("Servo crashed!".into()))
        );
    }

    #[test]
    fn long_error_text_is_cut() {
        let reason = "x".repeat(1000);
        let Ok(Shown::ErrorPage(text)) = classify(&net_error(&reason)) else {
            panic!("not an error page");
        };
        assert_eq!(text.chars().count(), MAX_TEXT);
    }

    #[test]
    fn page_on_its_own_origin_is_a_page() {
        assert_eq!(classify(&probe(false, "Shop", "Welcome")), Ok(Shown::Page));
    }

    /// A page may copy the template; only Servo's own content has an opaque origin over http(s).
    #[test]
    fn page_looking_like_the_error_page_on_its_own_origin_is_a_page() {
        let text = "Could not load the requested page: client error (Connect)";
        assert_eq!(
            classify(&probe(false, NET_ERROR_TITLE, text)),
            Ok(Shown::Page)
        );
        assert_eq!(classify(&probe(false, "", CRASH_TEXT)), Ok(Shown::Page));
    }

    /// CSP `sandbox` pages (raw file hosts send it) have an opaque origin too.
    #[test]
    fn sandboxed_page_is_a_page() {
        assert_eq!(
            classify(&probe(true, "", "plain text file")),
            Ok(Shown::Page)
        );
        assert_eq!(
            classify(&probe(true, NET_ERROR_TITLE, "something else")),
            Ok(Shown::Page)
        );
    }

    #[test]
    fn unreadable_probe_result_is_an_error() {
        assert!(classify("null").is_err());
        assert!(classify(r#"{"opaque":true}"#).is_err());
        assert!(classify("not json").is_err());
    }
}
