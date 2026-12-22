//! The derived pages: what crosses pages, from the records alone (DESIGN,
//! "The graph"). The listings are a front page of the newest posts and
//! buckets by year; so are a category's and a tag's. The feed carries the
//! newest posts; the sitemap is a piece a year behind an index.

use std::collections::{BTreeMap, BTreeSet};

use panir::{Attr, Block, Header, Inline, Link, MetaValue, RawBlock, Target};
use quick_xml::escape::escape;

use crate::config::SiteConfig;
use crate::images::Card;
use crate::record::{encode, href, out_file, page_dir, relative};
use crate::{Document, Record};

/// Where a preview image is shown instead of the image, by its place (its
/// rung, DESIGN, "Images"), and what a listing's card shows of it.
pub(crate) type Previews<'a> = (&'a BTreeMap<String, String>, &'a BTreeMap<String, Card>);

/// A derived output: a page rendered with the site's template, or bytes.
pub(crate) enum Derived {
    Page(Document),
    Bytes(Vec<u8>),
}

/// Whether a page is a post the listings and the feed show (dated): listed,
/// shown, and the page itself, not its version in another language.
pub(crate) fn post(r: &Record) -> bool {
    r.listed && r.translation.is_empty() && !r.unlisted
}

/// The derived outputs of a site, by URL, from its records; and the
/// warnings (a post without a date is in no listing). `years` is the
/// site's (the feed's copyright); `previews`, where a preview image is
/// shown instead of the image, and its cards ([`Previews`]).
pub(crate) fn derive<'a>(
    records: impl Iterator<Item = &'a Record>,
    site: &SiteConfig,
    years: &str,
    previews: Previews,
    warnings: &mut Vec<String>,
) -> Vec<(String, Derived)> {
    let records: Vec<&Record> = records.collect();
    // a page once: not its versions in other languages
    let mut posts: Vec<&Record> = records.iter().copied().filter(|r| post(r)).collect();
    let undated = posts.len();
    posts.retain(|r| year(&r.date).is_some());
    if posts.len() < undated {
        warnings.push(format!(
            "{} posts have no date (YYYY-MM-DD…): in no listing",
            undated - posts.len()
        ));
    }
    // newest first; posts of a day by URL
    posts.sort_by(|a, b| b.date.cmp(&a.date).then(a.url.cmp(&b.url)));
    let k = site.newest;
    let own_front = (records.iter()).any(|r| r.url.is_empty() || r.url == "index.html");
    let mut out = Vec::new();
    if !posts.is_empty() {
        let older = (posts.len() > k).then(|| "archive/".to_string());
        let more = older.as_ref().map(|_| hook(Some("archive/"), false, &site.lang));
        // a site's own front page is in place of the listings'
        if !own_front {
            let front = head(
                "",
                &site.title,
                &posts,
                site,
                previews,
                older,
                more.into_iter().collect(),
            );
            out.push(script(front));
        }
        let years = by_year(&posts);
        let links = years.keys().rev().map(|y| (format!("{y}/"), y.to_string()));
        let blocks = vec![hook(Some(""), true, &site.lang), list(links)];
        out.push(script(article("archive/", "Archive", blocks)));
        for (y, posts) in &years {
            out.push(year_page(&format!("archive/{y}/"), y, posts));
        }
        let mut categories: BTreeMap<&str, Vec<&Record>> = BTreeMap::new();
        let mut tags: BTreeMap<&str, Vec<&Record>> = BTreeMap::new();
        let mut bad = 0;
        for p in &posts {
            if !p.category.is_empty() {
                categories.entry(&p.category).or_default().push(p);
            }
            for t in &p.tags {
                match segment(t) {
                    true => tags.entry(t).or_default().push(p),
                    false => bad += 1,
                }
            }
        }
        if bad > 0 {
            warnings.push(format!(
                "{bad} tags are empty, hold a `/` or start with `.`: left out"
            ));
        }
        for (kind, title, groups) in [("categories", "Categories", categories), ("tags", "Tags", tags)] {
            out.push(overview(&format!("{kind}/"), title, &groups, &site.lang));
            for (g, posts) in groups {
                out.extend(listing(&format!("{kind}/{g}/"), g, &posts, site, previews));
            }
        }
    }
    let base = match site.url.ends_with('/') {
        true => site.url.clone(),
        false => format!("{}/", site.url),
    };
    if site.feed && !posts.is_empty() {
        out.push((
            site.feed_file.clone(),
            Derived::Bytes(feed(&posts[..k.min(posts.len())], site, years, &base)),
        ));
    }
    if site.sitemap {
        out.extend(sitemap(&records, &base, !posts.is_empty() && !own_front));
    }
    out.extend(aliases(&records, &site.lang));
    out
}

/// Quarto's `aliases`: a page at each, where no page is, sending the
/// reader to the page that names it. An alias is from the page's
/// directory, or from the root with `/`; a directory's (`a/`, `a`) is
/// its `index.html`; a fragment is dropped (the reader's own is kept).
fn aliases(records: &[&Record], lang: &str) -> Vec<(String, Derived)> {
    let taken: BTreeSet<String> = records.iter().map(|r| out_file(&r.url, "index.html")).collect();
    let mut out = BTreeMap::new();
    for r in records {
        for alias in &r.aliases {
            let path = alias.split('#').next().unwrap_or_default();
            let path = match path.rsplit('/').next().is_some_and(|n| n.contains('.')) {
                true => path.to_string(),
                false => format!("{}/index.html", path.trim_end_matches('/')),
            };
            let Some(at) = (match path.strip_prefix('/') {
                Some(p) => normal(p),
                None => normal(&format!("{}{path}", page_dir(&r.url))),
            }) else {
                continue;
            };
            if !taken.contains(&at) {
                let html = redirect(&relative(&at, &r.url), lang);
                out.entry(at).or_insert(Derived::Bytes(html));
            }
        }
    }
    out.into_iter().collect()
}

/// `a/./b/../c` → `a/c`; `None` above the root.
fn normal(path: &str) -> Option<String> {
    let mut parts = Vec::new();
    for c in path.split('/') {
        match c {
            "" | "." => {}
            ".." => {
                parts.pop()?;
            }
            c => parts.push(c),
        }
    }
    Some(parts.join("/"))
}

/// The year of a date `YYYY-MM-DD…` (or `YYYY`).
pub(crate) fn year(date: &str) -> Option<&str> {
    let y = date.get(..4)?;
    let ok = y.bytes().all(|b| b.is_ascii_digit()) && (date.len() == 4 || date[4..].starts_with('-'));
    ok.then_some(y)
}

/// `date` (`YYYY-MM-DD…`) as `format` says, in dayjs's tokens (`D MMMM
/// YYYY`: `20 October 2026`); `None` if it is not such a date.
pub(crate) fn format_date(date: &str, format: &str) -> Option<String> {
    let y = year(date)?;
    let m: usize = date.get(5..7)?.parse().ok()?;
    let d: usize = date.get(8..10)?.parse().ok()?;
    let name = month_name(m)?;
    // dayjs's ordinal day: 1st, 2nd, 3rd, 4th, 11th to 13th, 21st
    let th = match (d % 10, d / 10 == 1) {
        (1, false) => "st",
        (2, false) => "nd",
        (3, false) => "rd",
        _ => "th",
    };
    let tokens = [
        ("YYYY", y.to_string()),
        ("MMMM", name.into()),
        ("MMM", name[..3].into()),
        ("MM", format!("{m:02}")),
        ("M", m.to_string()),
        ("DD", format!("{d:02}")),
        ("Do", format!("{d}{th}")),
        ("D", d.to_string()),
    ];
    let mut out = String::new();
    let mut rest = format;
    while let Some(c) = rest.chars().next() {
        match tokens.iter().find(|t| rest.starts_with(t.0)) {
            Some((t, v)) => {
                out += v;
                rest = &rest[t.len()..];
            }
            None => {
                out.push(c);
                rest = &rest[c.len_utf8()..];
            }
        }
    }
    Some(out)
}

/// The years from the first to the last of `dates`: `2021`, `2021–2022`.
pub(crate) fn years<'a>(dates: impl Iterator<Item = &'a str>) -> String {
    let ys: Vec<&str> = dates.filter_map(year).collect();
    match (ys.iter().min(), ys.iter().max()) {
        (Some(a), Some(b)) if a != b => format!("{a}–{b}"),
        (Some(a), _) => a.to_string(),
        _ => String::new(),
    }
}

/// A name that is one URL segment of its own.
pub(crate) fn segment(name: &str) -> bool {
    !name.is_empty() && !name.starts_with('.') && !name.contains(['/', '\\'])
}

fn by_year<'a>(posts: &[&'a Record]) -> BTreeMap<&'a str, Vec<&'a Record>> {
    let mut years: BTreeMap<&str, Vec<&Record>> = BTreeMap::new();
    for p in posts {
        years
            .entry(year(&p.date).unwrap_or_default())
            .or_default()
            .push(p);
    }
    years
}

/// A category's or a tag's pages: its newest posts, and when it has
/// more, links to a page a year (and those pages).
fn listing(
    url: &str,
    title: &str,
    posts: &[&Record],
    site: &SiteConfig,
    previews: Previews,
) -> Vec<(String, Derived)> {
    if posts.len() <= site.newest {
        return vec![head(url, title, posts, site, previews, None, vec![])];
    }
    let years = by_year(posts);
    let links = years.keys().rev().map(|y| (format!("{y}/"), y.to_string()));
    let body = vec![list(links), hook(Some(""), false, &site.lang)];
    let mut out = vec![script(head(url, title, posts, site, previews, None, body))];
    for (y, posts) in &years {
        out.push(year_page(&format!("{url}{y}/"), &format!("{title}, {y}"), posts));
    }
    out
}

fn s(x: &str) -> MetaValue {
    MetaValue::MetaString(x.into())
}

/// A listing's front page: its newest posts in the theme's listing
/// markup, the first of them as cards (`grid`), then `body`.
fn head(
    url: &str,
    title: &str,
    posts: &[&Record],
    site: &SiteConfig,
    previews: Previews,
    older: Option<String>,
    body: Vec<Block>,
) -> (String, Derived) {
    let shown = &posts[..site.newest.min(posts.len())];
    let item = |r: &&Record| {
        // the preview where it is in the output (or a URL elsewhere)
        let out = r.files.get(&r.image).map(|f| &f.0);
        let image = match out {
            Some(out) => relative(url, previews.0.get(out).unwrap_or(out)),
            None if r.image.contains("://") => r.image.clone(),
            None => String::new(),
        };
        let mut m = panir::MetaFields::new();
        // its card: `srcset`s, size and `sizes`, for a template's <img>
        if let Some(c) = out.and_then(|o| previews.1.get(o)) {
            let set = |set: &[(String, u32)]| {
                let all: Vec<String> = set
                    .iter()
                    .map(|(o, w)| format!("{} {w}w", relative(url, o).replace(',', "%2C")))
                    .collect();
                all.join(", ")
            };
            let fields = [
                ("image-srcset", set(&c.srcset)),
                ("image-avif", set(&c.avif)),
                (
                    "image-sizes",
                    if c.srcset.is_empty() {
                        String::new()
                    } else {
                        c.sizes.clone()
                    },
                ),
                ("image-width", c.width.to_string()),
                ("image-height", c.height.to_string()),
            ];
            for (key, v) in fields.into_iter().filter(|f| !f.1.is_empty()) {
                m.insert(key.into(), s(&v));
            }
        }
        for (key, v) in [
            ("url", relative(url, &r.url)),
            ("title", r.title.clone()),
            ("subtitle", r.subtitle.clone()),
            ("date", r.date.clone()),
            ("author", r.author.clone()),
            ("description", r.description.clone()),
            ("image", image),
        ] {
            if !v.is_empty() {
                m.insert(key.into(), s(&v));
            }
        }
        MetaValue::MetaMap(m)
    };
    let mut doc = Document::default();
    doc.meta.insert(
        "pagetitle".into(),
        s(if title.is_empty() { "Home" } else { title }),
    );
    doc.meta.insert("listing".into(), MetaValue::MetaBool(true));
    let (grid, index) = shown.split_at(site.grid.min(shown.len()));
    for (key, posts) in [("grid", grid), ("index", index)] {
        let items = posts.iter().map(item).collect();
        doc.meta.insert(key.into(), MetaValue::MetaList(items));
    }
    if let Some(o) = older {
        doc.meta.insert("older-url".into(), s(&relative(url, &o)));
    }
    doc.blocks = body;
    (url.into(), Derived::Page(doc))
}

/// The page loads the listing script (`assets/listing.js`, written for
/// every theme: a site's own template loads it with `listing-js`).
fn script((url, mut page): (String, Derived)) -> (String, Derived) {
    if let Derived::Page(doc) = &mut page {
        doc.meta.insert("listing-js".into(), MetaValue::MetaBool(true));
    }
    (url, page)
}

/// What the listing script says, by the site's language: the filter's
/// placeholder, the button that shows a year (`%s`), the count of what
/// the filter leaves (`%1` of `%2`), and what it says while it loads.
fn words(lang: &str) -> [&'static str; 4] {
    let l = lang.to_ascii_lowercase();
    match l.as_str() {
        "zh-hant" | "zh-tw" | "zh-hk" | "zh-mo" | "zh" => ["篩選", "顯示 %s 年", "%1 / %2", "載入中…"],
        "zh-hans" | "zh-cn" | "zh-sg" => ["筛选", "显示 %s 年", "%1 / %2", "载入中…"],
        _ => ["Filter", "Show %s", "%1 of %2", "Loading…"],
    }
}

/// Where the listing script works (`assets/listing.js`): `years` is the
/// page whose list links the years (empty: the list beside it) to show
/// under the page's posts, a button at a time; `filter` adds a box that
/// narrows every post of the page, all years loaded for it. Without script
/// the page is its lists and its links.
fn hook(years: Option<&str>, filter: bool, lang: &str) -> Block {
    let [f, more, count, loading] = words(lang);
    let mut a = String::from(r#"<div class="listing-js""#);
    if let Some(y) = years {
        a += &format!(r#" data-years="{}""#, escape(y));
    }
    if filter {
        a += " data-filter=\"\"";
    }
    a += &format!(
        r#" data-l-filter="{}" data-l-more="{}" data-l-count="{}" data-l-loading="{}"></div>"#,
        escape(f),
        escape(more),
        escape(count),
        escape(loading)
    );
    Block::RawBlock(Box::new(RawBlock {
        format: "html".into(),
        text: a.into(),
    }))
}

/// A page of the theme's article markup, titled.
pub(crate) fn article(url: &str, title: &str, blocks: Vec<Block>) -> (String, Derived) {
    let mut doc = Document::default();
    doc.meta.insert("title".into(), s(title));
    doc.blocks = blocks;
    (url.into(), Derived::Page(doc))
}

/// A year's posts, newest first, under their months.
fn year_page(url: &str, title: &str, posts: &[&Record]) -> (String, Derived) {
    let mut blocks = Vec::new();
    let mut month = None;
    let mut items = Vec::new();
    for p in posts {
        let m = p.date.get(5..7).and_then(|m| m.parse::<usize>().ok());
        if m != month && !items.is_empty() {
            blocks.extend(month_list(url, month, std::mem::take(&mut items)));
        }
        month = m;
        items.push(entry(p));
    }
    blocks.extend(month_list(url, month, items));
    article(url, title, blocks)
}

/// A post as a list shows it: `(url, "date — title", q)`.
fn entry(p: &Record) -> (String, String, String) {
    let title = if p.title.is_empty() { &p.url } else { &p.title };
    // what a filter matches besides the line: the rest of the post's words
    let q = [&p.subtitle, &p.description, &p.category]
        .into_iter()
        .chain(&p.tags)
        .filter(|w| !w.is_empty())
        .map(String::as_str)
        .collect::<Vec<_>>()
        .join(" ");
    (p.url.clone(), format!("{} — {title}", p.date), q)
}

/// A taxonomy's overview (`categories/`, `tags/`): each term, a heading
/// linked to its page, and under it all its posts, newest first, as a
/// year's page lists them; a reader reaches every post from this one page.
/// It is keyed by its document as every derived page: a post added to a
/// term, or retitled, renders it again (one render, at any site size; its
/// bytes grow with the site, as the feed's).
fn overview(url: &str, title: &str, groups: &BTreeMap<&str, Vec<&Record>>, lang: &str) -> (String, Derived) {
    let mut blocks = vec![hook(None, true, lang)];
    for (g, posts) in groups {
        let link = Link {
            attr: Attr::default(),
            content: vec![Inline::Str((*g).into())],
            target: Target {
                url: href(&format!("{g}/")).into(),
                title: "".into(),
            },
        };
        blocks.push(Block::Header(Box::new(Header {
            level: 2,
            attr: Attr::default(),
            content: vec![Inline::Link(Box::new(link))],
        })));
        let items = posts.iter().map(|p| entry(p));
        blocks.push(list_q(items.map(|(to, text, q)| (relative(url, &to), text, q))));
    }
    script(article(url, title, blocks))
}

const MONTHS: [&str; 12] = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
];

fn month_name(m: usize) -> Option<&'static str> {
    MONTHS.get(m.checked_sub(1)?).copied()
}

/// A month's heading (none for a date without one) and the list of its
/// posts, `(url, text)`, on the page at `url`.
fn month_list(url: &str, month: Option<usize>, items: Vec<(String, String, String)>) -> Vec<Block> {
    let heading = month.and_then(month_name).map(|m| {
        let content = vec![Inline::Str(m.into())];
        Block::Header(Box::new(Header {
            level: 2,
            attr: Attr::default(),
            content,
        }))
    });
    let items = items
        .into_iter()
        .map(|(to, text, q)| (relative(url, &to), text, q));
    heading.into_iter().chain([list_q(items)]).collect()
}

/// A bullet list of links, each `(url, text)`.
fn list(items: impl Iterator<Item = (String, String)>) -> Block {
    list_q(items.map(|(u, t)| (u, t, String::new())))
}

/// A bullet list of links, each `(url, text, q)`: `q` is what a reader's
/// filter matches besides the text (`data-q`).
fn list_q(items: impl Iterator<Item = (String, String, String)>) -> Block {
    let item = |(url, text, q): (String, String, String)| {
        let mut attr = Attr::default();
        if !q.is_empty() {
            attr.attributes.push(("data-q".into(), q.into()));
        }
        let link = Link {
            attr,
            content: vec![Inline::Str(text.into())],
            target: Target {
                url: url.into(),
                title: "".into(),
            },
        };
        vec![Block::Plain(vec![Inline::Link(Box::new(link))])]
    };
    Block::BulletList(items.map(item).collect())
}

/// RSS 2.0 of `posts`: title, link, date and description, from the
/// records.
fn feed(posts: &[&Record], site: &SiteConfig, years: &str, base: &str) -> Vec<u8> {
    let description = if site.description.is_empty() {
        &site.title
    } else {
        &site.description
    };
    let mut x =
        String::from("<?xml version=\"1.0\" encoding=\"utf-8\"?>\n<rss version=\"2.0\">\n<channel>\n");
    x += &format!(
        "<title>{}</title>\n<link>{}</link>\n<description>{}</description>\n<language>{}</language>\n",
        escape(&site.title),
        escape(base),
        escape(description),
        escape(&site.lang)
    );
    if !site.copyright.is_empty() {
        let c = site.copyright.replace("{years}", years);
        x += &format!("<copyright>{}</copyright>\n", escape(&c));
    }
    for p in posts {
        let link = escape(format!("{base}{}", encode(&p.url))).into_owned();
        x += &format!(
            "<item>\n<title>{}</title>\n<link>{link}</link>\n<guid>{link}</guid>\n",
            escape(&p.title)
        );
        if let Some(d) = rfc822(&p.date) {
            x += &format!("<pubDate>{d}</pubDate>\n");
        }
        if !p.description.is_empty() {
            x += &format!("<description>{}</description>\n", escape(&p.description));
        }
        x += "</item>\n";
    }
    x += "</channel>\n</rss>\n";
    x.into_bytes()
}

/// `YYYY-MM-DD…` as RFC 822 wants it, at midnight UTC.
fn rfc822(date: &str) -> Option<String> {
    let (y, m, d) = (year(date)?, date.get(5..7)?, date.get(8..10)?);
    let month = month_name(m.parse().ok()?)?.get(..3)?;
    d.parse::<u8>().ok()?;
    Some(format!("{d} {month} {y} 00:00:00 +0000"))
}

/// A page sending the reader to `url` (relative to it) at once, with the
/// query and fragment the reader came with (by script; without, a
/// refresh, without them).
pub(crate) fn redirect(url: &str, lang: &str) -> Vec<u8> {
    let (u, l) = (escape(url), escape(lang));
    let head = format!("<title>{u}</title>\n<meta http-equiv=\"refresh\" content=\"0;URL='{u}'\" />");
    let script = "<script>location.replace(document.links[0].getAttribute('href') + location.search + location.hash)</script>";
    format!(
        "<!DOCTYPE html>\n<html xmlns=\"http://www.w3.org/1999/xhtml\" lang=\"{l}\" xml:lang=\"{l}\">\n<head>\n<meta charset=\"utf-8\" />\n{head}\n</head>\n<body>\n<p><a href=\"{u}\">{u}</a></p>\n{script}\n</body>\n</html>\n"
    )
    .into_bytes()
}

/// The sitemap: a piece a year (by the pages' own dates; `undated` for
/// the rest) behind an index, `sitemap.xml`, so that one more page changes
/// one piece; and `robots.txt`, naming the index. Every version of a page
/// is in it, and the listings' front page when `front` (the site has
/// posts and no front page of its own), not `404.html`.
fn sitemap(records: &[&Record], base: &str, front: bool) -> Vec<(String, Derived)> {
    let mut pieces: BTreeMap<&str, Vec<String>> = BTreeMap::new();
    // the front page the listings make
    if front {
        pieces.entry("undated").or_default().push(String::new());
    }
    // not the page a server shows for a missing URL
    for r in records.iter().filter(|r| !r.unlisted && r.url != "404.html") {
        let file = crate::record::out_file(&r.url, "index.html");
        let converted = r.converted.iter().map(|l| crate::lang::versioned(&file, l));
        pieces
            .entry(year(&r.date).unwrap_or("undated"))
            .or_default()
            .extend([r.url.clone()].into_iter().chain(converted));
    }
    let mut out = Vec::new();
    let mut index = String::from(
        "<?xml version=\"1.0\" encoding=\"utf-8\"?>\n<sitemapindex xmlns=\"http://www.sitemaps.org/schemas/sitemap/0.9\">\n",
    );
    for (piece, mut urls) in pieces {
        urls.sort();
        let name = format!("sitemap-{piece}.xml");
        index += &format!(
            "<sitemap><loc>{}</loc></sitemap>\n",
            escape(format!("{base}{name}"))
        );
        let mut x = String::from(
            "<?xml version=\"1.0\" encoding=\"utf-8\"?>\n<urlset xmlns=\"http://www.sitemaps.org/schemas/sitemap/0.9\">\n",
        );
        for u in urls {
            x += &format!(
                "<url><loc>{}</loc></url>\n",
                escape(format!("{base}{}", encode(&u)))
            );
        }
        x += "</urlset>\n";
        out.push((name, Derived::Bytes(x.into_bytes())));
    }
    index += "</sitemapindex>\n";
    out.push(("sitemap.xml".into(), Derived::Bytes(index.into_bytes())));
    // naming it, for crawlers (the name crawlers look for first)
    let robots = format!("Sitemap: {base}sitemap.xml\n");
    out.push(("robots.txt".into(), Derived::Bytes(robots.into_bytes())));
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn dates() {
        assert_eq!(year("2021-07-28"), Some("2021"));
        assert_eq!(year("2021"), Some("2021"));
        assert_eq!(year("July 2021"), None);
        assert_eq!(years(["2022-01-01", "2021-07-28", ""].into_iter()), "2021–2022");
        assert_eq!(
            rfc822("2021-07-28").as_deref(),
            Some("28 Jul 2021 00:00:00 +0000")
        );
        assert!(!segment("../x") && !segment("") && segment("Notes-2024"));
        let f = |d: &str, f: &str| format_date(d, f);
        assert_eq!(
            f("2026-10-20T02:13", "D MMMM YYYY").as_deref(),
            Some("20 October 2026")
        );
        assert_eq!(
            f("2026-01-05", "YYYY-MM-DD, MMM D").as_deref(),
            Some("2026-01-05, Jan 5")
        );
        assert_eq!(f("October 2026", "D MMMM YYYY"), None);
        let ordinal = |d: &str| f(d, "MMMM Do, YYYY").unwrap();
        assert_eq!(ordinal("2026-11-25"), "November 25th, 2026");
        assert_eq!(ordinal("2026-11-01"), "November 1st, 2026");
        assert_eq!(ordinal("2026-11-12"), "November 12th, 2026");
        assert_eq!(ordinal("2026-11-22"), "November 22nd, 2026");
        assert_eq!(ordinal("2026-11-03"), "November 3rd, 2026");
    }

    #[test]
    fn redirects() {
        let page = |url: &str, aliases: &[&str]| Record {
            url: url.into(),
            aliases: aliases.iter().map(|a| a.to_string()).collect(),
            ..Record::default()
        };
        let a = page(
            "a/b/c.html",
            &["../c.html", "../../x/", "/y", "../b/d.html#s", "../../../z.html"],
        );
        let b = page("a/c.html", &["../q.html"]);
        let out = aliases(&[&a, &b], "en");
        let names: Vec<&str> = out.iter().map(|o| o.0.as_str()).collect();
        // a/c.html is a page: no alias there
        assert_eq!(names, ["a/b/d.html", "q.html", "x/index.html", "y/index.html"]);
        let Derived::Bytes(html) = &out[0].1 else { panic!() };
        let html = String::from_utf8_lossy(html);
        assert!(html.contains("href=\"../../a/b/c.html\""), "{html}");
    }
}
