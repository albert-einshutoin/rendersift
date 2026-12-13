//! Third-party load warnings: split a job's failed loads by origin.
//!
//! A failed load on the page's own origin makes the job `load_failed` (P0.8). A failed load on
//! another origin (a CDN, an analytics host) is only listed as a warning: the page under test is
//! still inspected and its status stays `ok`.
//!
//! "Same origin" is the URL origin: scheme, host and port, with default ports filled in
//! (`http://a.test` and `http://a.test:80` match; `https://a.test` does not). Subdomains are other
//! origins. The page's origins are the job URL's and, after a redirect of the document, the final
//! document URL's. A failed load is judged by the URL of the request that failed, so a same-origin
//! URL that redirected to another origin counts as third-party only if the failing hop is there.
//! A load whose URL is unknown, unparsable or not http(s)/ws(s) (data:, blob:, file:, ...) counts
//! as same-origin, so anything unclear keeps today's `load_failed`.
//!
//! The page's own document is never a warning. When a redirect of the document leads to another
//! origin that fails (`http://a.test/` 301 to `https://www.a.test/`, reset), Servo shows its
//! network error page and still reports the job URL as the document URL, so the failed hop looks
//! third-party. Neither the network log nor Servo's request hook names the hop's URL (the hook
//! only says a document request is a redirect), so the rule is: if the document was redirected
//! but its URL is still the job URL, the redirect never finished and every failed load is a
//! document failure. A redirect chain that ends back at the job URL and then has a failed
//! third-party load is `load_failed` too; that only fails closed.

use url::{Origin, Url};

/// Failed loads of one job, split by what failed.
#[derive(Debug, Default, PartialEq)]
pub struct LoadSplit {
    /// Failed loads counted as the page's own document: all of them when its redirect never
    /// finished, else none.
    pub document: usize,
    /// Failed loads on the page's origin, or of unknown origin.
    pub same_origin: usize,
    /// Distinct failed third-party URLs, in the order first seen.
    pub third_party: Vec<String>,
}

/// The page under test.
pub struct Page {
    /// The job URL's origin and, after a redirect of the document, the final document URL's.
    origins: Vec<Origin>,
    /// The document was redirected and its URL is still the job URL (or unknown).
    redirect_unfinished: bool,
}

impl Page {
    /// `document_redirected`: Servo saw a redirect of the main frame's document request.
    pub fn new(job_url: &Url, document_url: Option<&Url>, document_redirected: bool) -> Self {
        let origins = std::iter::once(job_url)
            .chain(document_url)
            .map(Url::origin)
            .collect();
        let redirect_unfinished = document_redirected
            && document_url.is_none_or(|d| without_fragment(d) == without_fragment(job_url));
        Page {
            origins,
            redirect_unfinished,
        }
    }
}

fn without_fragment(url: &Url) -> Url {
    let mut url = url.clone();
    url.set_fragment(None);
    url
}

/// Split failed loads (`None` = URL unknown) into document, same-origin and third-party.
pub fn split(failed: &[Option<String>], page: &Page) -> LoadSplit {
    if page.redirect_unfinished {
        return LoadSplit {
            document: failed.len(),
            ..LoadSplit::default()
        };
    }
    failed.iter().fold(LoadSplit::default(), |mut acc, url| {
        match url.as_deref().filter(|u| is_third_party(u, &page.origins)) {
            Some(u) if !acc.third_party.iter().any(|seen| seen == u) => {
                acc.third_party.push(u.to_owned())
            }
            Some(_) => {}
            None => acc.same_origin += 1,
        }
        acc
    })
}

/// A network URL on an origin other than the page's.
fn is_third_party(url: &str, page: &[Origin]) -> bool {
    let Ok(url) = Url::parse(url) else {
        return false;
    };
    matches!(url.scheme(), "http" | "https" | "ws" | "wss") && !page.contains(&url.origin())
}

#[cfg(test)]
mod tests {
    use super::*;

    const PAGE: &str = "http://127.0.0.1:8765/b02/index.html";
    const CDN_FONT: &str = "https://cdn.example.com/fonts/inter.woff2";

    fn url(u: &str) -> Url {
        Url::parse(u).unwrap()
    }

    fn page() -> Page {
        Page::new(&url(PAGE), None, false)
    }

    fn some(urls: &[&str]) -> Vec<Option<String>> {
        urls.iter().map(|u| Some((*u).to_owned())).collect()
    }

    #[test]
    fn third_party_only_failure_is_a_warning() {
        let got = split(&some(&[CDN_FONT]), &page());
        assert_eq!(
            got,
            LoadSplit {
                document: 0,
                same_origin: 0,
                third_party: vec![CDN_FONT.into()],
            }
        );
    }

    #[test]
    fn same_origin_failure_is_counted() {
        let got = split(&some(&["http://127.0.0.1:8765/fonts/a.woff2"]), &page());
        assert_eq!((got.same_origin, got.third_party.len()), (1, 0));
    }

    #[test]
    fn mixed_failure_counts_same_origin_and_still_lists_third_party() {
        let failed = some(&[
            CDN_FONT,
            "http://127.0.0.1:8765/data.json",
            CDN_FONT,
            "https://stats.example.org/beacon",
        ]);
        let got = split(&failed, &page());
        assert_eq!(got.same_origin, 1);
        assert_eq!(
            got.third_party,
            vec![
                CDN_FONT.to_owned(),
                "https://stats.example.org/beacon".into()
            ]
        );
    }

    #[test]
    fn unknown_url_counts_as_same_origin() {
        let got = split(&[None, Some(CDN_FONT.into())], &page());
        assert_eq!((got.same_origin, got.third_party.len()), (1, 1));
    }

    #[test]
    fn origin_is_scheme_host_and_port() {
        let page = Page::new(&url("http://a.test/x"), None, false);
        let failed = some(&[
            "http://a.test:80/default-port",
            "https://a.test/other-scheme",
            "http://a.test:8080/other-port",
            "http://cdn.a.test/subdomain",
        ]);
        let got = split(&failed, &page);
        assert_eq!(got.same_origin, 1);
        assert_eq!(got.third_party.len(), 3);
    }

    #[test]
    fn redirected_document_origin_is_the_page_too() {
        let job = url("http://a.test/");
        let doc = url("https://www.a.test/");
        let page = Page::new(&job, Some(&doc), true);
        let got = split(
            &some(&["https://www.a.test/app.js", "http://a.test/x"]),
            &page,
        );
        assert_eq!((got.same_origin, got.third_party.len()), (2, 0));
    }

    #[test]
    fn non_network_and_unparsable_urls_count_as_same_origin() {
        let failed = some(&[
            "data:text/plain,hi",
            "blob:https://cdn.example.com/0b5e",
            "file:///x.css",
            "not a url",
        ]);
        let got = split(&failed, &page());
        assert_eq!((got.same_origin, got.third_party.len()), (4, 0));
    }

    /// Gemini #10 P1: the document redirects to another origin, which fails at the network level.
    /// Servo shows its error page and keeps the job URL as the document URL.
    #[test]
    fn document_redirect_target_failure_is_a_document_failure() {
        for (job, target) in [
            (
                "http://127.0.0.1:8765/start",
                "https://127.0.0.1:8765/start",
            ),
            ("http://a.test/", "https://www.a.test/"),
            ("http://a.test/#top", "http://b.test:81/landing"),
        ] {
            for document_url in [
                Some(url(job)),
                Some(url(job.trim_end_matches("#top"))),
                None,
            ] {
                let page = Page::new(&url(job), document_url.as_ref(), true);
                let got = split(&some(&[target]), &page);
                assert_eq!(
                    got,
                    LoadSplit {
                        document: 1,
                        ..LoadSplit::default()
                    },
                    "{job} -> {target}, document {document_url:?}"
                );
            }
        }
    }

    #[test]
    fn failure_without_a_document_redirect_keeps_the_origin_split() {
        let page = Page::new(&url(PAGE), Some(&url(PAGE)), false);
        let got = split(&some(&[CDN_FONT, "http://127.0.0.1:8765/a.png"]), &page);
        assert_eq!(
            got,
            LoadSplit {
                document: 0,
                same_origin: 1,
                third_party: vec![CDN_FONT.into()],
            }
        );
    }

    #[test]
    fn finished_redirect_keeps_the_origin_split() {
        let job = url("http://a.test/");
        let page = Page::new(&job, Some(&url("https://www.a.test/")), true);
        let got = split(&some(&[CDN_FONT]), &page);
        assert_eq!(
            got,
            LoadSplit {
                document: 0,
                same_origin: 0,
                third_party: vec![CDN_FONT.into()],
            }
        );
    }
}
