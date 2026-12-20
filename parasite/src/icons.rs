//! The built-in icons: a small set of line drawings (24 by 24, a line 1.5
//! wide, in the text's colour, by the theme's CSS: `.i`), and the GitHub
//! mark, filled. A site names one by `icon = "feed"` on a navigation
//! entry; the framework gives the same names to the repository links and
//! the other formats of a page. An icon is always drawn beside the text it
//! stands for (the entry's `text`, which is its accessible name and its
//! tooltip), never instead of it. A name not here is an error when the
//! configuration is read.
//!
//! Drawn for this project, but the GitHub mark: that one is the mark of
//! simple-icons (CC0-1.0), for links to GitHub only (it is GitHub's
//! trademark).

use panir::{Inline, MetaValue};
use serde::{Deserialize, Deserializer};

/// (name, filled, the drawing)
const ICONS: &[(&str, bool, &str)] = &[
    (
        "feed",
        false,
        r#"<path d="M4 4a16 16 0 0 1 16 16"/><path d="M4 10a10 10 0 0 1 10 10"/><path d="M5 19v.01"/>"#,
    ),
    (
        "github",
        true,
        r#"<path d="M12 .297c-6.63 0-12 5.373-12 12 0 5.303 3.438 9.8 8.205 11.385.6.113.82-.258.82-.577 0-.285-.01-1.04-.015-2.04-3.338.724-4.042-1.61-4.042-1.61C4.422 18.07 3.633 17.7 3.633 17.7c-1.087-.744.084-.729.084-.729 1.205.084 1.838 1.236 1.838 1.236 1.07 1.835 2.809 1.305 3.495.998.108-.776.417-1.305.76-1.605-2.665-.3-5.466-1.332-5.466-5.93 0-1.31.465-2.38 1.235-3.22-.135-.303-.54-1.523.105-3.176 0 0 1.005-.322 3.3 1.23.96-.267 1.98-.399 3-.405 1.02.006 2.04.138 3 .405 2.28-1.552 3.285-1.23 3.285-1.23.645 1.653.24 2.873.12 3.176.765.84 1.23 1.91 1.23 3.22 0 4.61-2.805 5.625-5.475 5.92.42.36.81 1.096.81 2.22 0 1.606-.015 2.896-.015 3.286 0 .315.21.69.825.57C20.565 22.092 24 17.592 24 12.297c0-6.627-5.373-12-12-12"/>"#,
    ),
    (
        "graph",
        false,
        r#"<circle cx="6" cy="6" r="2.5"/><circle cx="18" cy="8" r="2.5"/><circle cx="9" cy="18" r="2.5"/><path d="M8.4 6.4l7.2 1.2M7.2 15.7L6.4 8.5M16.8 10.2l-6.2 6.3"/>"#,
    ),
    (
        "tag",
        false,
        r#"<path d="M3.5 12.5v-8a1 1 0 0 1 1-1h8l8 8a1 1 0 0 1 0 1.4l-7.6 7.6a1 1 0 0 1-1.4 0z"/><path d="M8 8v.01"/>"#,
    ),
    (
        "document",
        false,
        r#"<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4M9 13h6M9 17h6"/>"#,
    ),
    (
        "pdf",
        false,
        r#"<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4M9 13h6M9 17h6"/>"#,
    ),
    (
        "slides",
        false,
        r#"<rect x="3" y="4" width="18" height="12" rx="1"/><path d="M12 16v4M8 20h8"/>"#,
    ),
    ("source", false, r#"<path d="M8 7l-5 5 5 5M16 7l5 5-5 5"/>"#),
    (
        "edit",
        false,
        r#"<path d="M4 20l1-4L16.5 4.5a2 2 0 0 1 3 3L8 19z"/>"#,
    ),
    ("issue", false, r#"<path d="M5 21V4M5 4h11l-2 4 2 4H5"/>"#),
    (
        "external",
        false,
        r#"<path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>"#,
    ),
    ("home", false, r#"<path d="M4 11l8-7 8 7M6 9.5V20h12V9.5"/>"#),
    (
        "person",
        false,
        r#"<circle cx="12" cy="8.5" r="3.5"/><path d="M5 20c.8-4 3.5-6 7-6s6.2 2 7 6"/>"#,
    ),
    (
        "food",
        false,
        r#"<path d="M3 12h18a9 9 0 0 1-18 0z"/><path d="M9 3.5c-1 1.5 1 2.5 0 4.5M14 3.5c-1 1.5 1 2.5 0 4.5"/>"#,
    ),
    (
        "knife",
        false,
        r#"<path d="M4 20l8-8"/><path d="M12 12l6-8c2.5 2.5 2.5 5.5 0 7.5L14.5 15z"/>"#,
    ),
    (
        "book",
        false,
        r#"<path d="M5 4h10a3 3 0 0 1 3 3v13H8a3 3 0 0 1-3-3z"/><path d="M5 17a3 3 0 0 1 3-3h10"/>"#,
    ),
    (
        "camera",
        false,
        r#"<path d="M4 8h3l2-3h6l2 3h3v11H4z"/><circle cx="12" cy="13" r="3.5"/>"#,
    ),
    (
        "info",
        false,
        r#"<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/>"#,
    ),
    (
        "archive",
        false,
        r#"<rect x="3" y="4" width="18" height="4"/><path d="M5 8v12h14V8M10 12h4"/>"#,
    ),
    ("more", false, r#"<path d="M5 12v.01M12 12v.01M19 12v.01"/>"#),
    (
        "globe",
        false,
        r#"<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18"/>"#,
    ),
    (
        "search",
        false,
        r#"<circle cx="11" cy="11" r="7"/><path d="M20 20l-4-4"/>"#,
    ),
    (
        "sun",
        false,
        r#"<circle cx="12" cy="12" r="4"/><path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6l1.4 1.4M17 17l1.4 1.4M5.6 18.4L7 17M17 7l1.4-1.4"/>"#,
    ),
    (
        "moon",
        false,
        r#"<path d="M20 14.5A8.5 8.5 0 0 1 9.5 4 8.5 8.5 0 1 0 20 14.5z"/>"#,
    ),
];

/// The icon `name` as an inline SVG (XHTML), hidden from screen readers:
/// the text beside it names it. `None`: no such icon.
pub(crate) fn svg(name: &str) -> Option<String> {
    let (_, filled, body) = ICONS.iter().find(|i| i.0 == name)?;
    let filled = if *filled { " filled" } else { "" };
    Some(format!(
        r#"<svg class="i icon-{name}{filled}" viewBox="0 0 24 24" aria-hidden="true">{body}</svg>"#
    ))
}

/// The icon `name` as a metadata value for a template (`$it.icon$`).
pub(crate) fn meta(name: &str) -> Option<MetaValue> {
    let text = svg(name)?;
    Some(MetaValue::MetaInlines(vec![Inline::RawInline(Box::new(
        panir::RawInline {
            format: "html".into(),
            text: text.into(),
        },
    ))]))
}

/// A configuration's `icon`: a name from the set.
pub(crate) fn name<'de, D: Deserializer<'de>>(d: D) -> Result<Option<String>, D::Error> {
    let Some(name) = Option::<String>::deserialize(d)? else {
        return Ok(None);
    };
    if ICONS.iter().any(|i| i.0 == name) {
        return Ok(Some(name));
    }
    let known: Vec<_> = ICONS.iter().map(|i| i.0).collect();
    Err(serde::de::Error::custom(format!(
        "no icon `{name}`: one of {}",
        known.join(", ")
    )))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn named_and_well_formed() {
        for (name, _, _) in ICONS {
            let s = svg(name).expect("an icon");
            // XHTML: every element closed
            assert_eq!(s.matches('<').count(), s.matches("/>").count() + 2, "{name}");
        }
        assert!(svg("nope").is_none());
    }

    #[test]
    fn a_name_is_checked_when_the_configuration_is_read() {
        let item: crate::config::NavItem =
            toml::from_str("text = \"RSS\"\nhref = \"index.xml\"\nicon = \"feed\"").unwrap();
        assert_eq!(item.icon.as_deref(), Some("feed"));
        assert!(!item.label);
        let err = toml::from_str::<crate::config::NavItem>("text = \"x\"\nicon = \"rss\"")
            .unwrap_err()
            .to_string();
        assert!(err.contains("no icon `rss`") && err.contains("feed"), "{err}");
    }
}
