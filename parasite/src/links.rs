//! The link check (DESIGN, "The link check"): the links of the pages built
//! that lead nowhere in the site. Nothing is fetched.

use std::collections::{HashMap, HashSet};
use std::fs;
use std::path::PathBuf;

use html5gum::{Token, Tokenizer, naive_next_state};
use url::Url;

use crate::files::io;
use crate::media::decode;
use crate::serving::{Served, served};
use crate::{Checked, Error, Result, Site};

/// The host of a site whose config gives no `url`: no site's (RFC 2606).
const NOWHERE: &str = "http://site.invalid/";

/// What a page has to do with links, by its tags, read as a browser reads
/// any HTML.
#[derive(Debug, Default)]
struct Page {
    /// What a fragment can name.
    ids: HashSet<String>,
    /// Its links as written, each once.
    links: Vec<String>,
    /// Where its relative ones start, if it says so (`<base href>`).
    base: Option<String>,
}

impl Page {
    fn read(html: &str) -> Page {
        let (mut page, mut seen) = (Page::default(), HashSet::new());
        let mut tokens = Tokenizer::new(html);
        while let Some(Ok(token)) = tokens.next() {
            let Token::StartTag(tag) = token else { continue };
            // (what `<script>` and its like hold is no tag; `<noscript>`'s
            // is, for a reader without)
            if let Some(state) = naive_next_state(&tag.name).filter(|_| *tag.name != *b"noscript") {
                tokens.set_state(state);
            }
            for (name, value) in &tag.attributes {
                let value = String::from_utf8_lossy(value).into_owned();
                let links = match (&tag.name[..], &name[..]) {
                    (_, b"id") | (b"a", b"name") => {
                        page.ids.insert(value);
                        continue;
                    }
                    (b"base", b"href") => {
                        page.base.get_or_insert(value);
                        continue;
                    }
                    (_, b"href" | b"xlink:href" | b"src" | b"poster") | (b"object", b"data") => vec![value],
                    (_, b"srcset" | b"imagesrcset") => srcset(&value),
                    _ => continue,
                };
                let new = links.into_iter().filter(|l| seen.insert(l.clone()));
                page.links.extend(new);
            }
        }
        page
    }
}

/// The URLs of a `srcset`: each to a space, then its width up to a comma.
fn srcset(mut value: &str) -> Vec<String> {
    let mut urls = Vec::new();
    loop {
        value = value.trim_start_matches(|c: char| c.is_ascii_whitespace() || c == ',');
        if value.is_empty() {
            return urls;
        }
        let (url, rest) = value.split_at(
            value
                .find(|c: char| c.is_ascii_whitespace())
                .unwrap_or(value.len()),
        );
        let bare = url.trim_end_matches(',');
        urls.push(bare.into());
        value = match bare == url {
            true => rest.split_once(',').map_or("", |r| r.1),
            false => rest,
        };
    }
}

impl Site {
    /// Every HTML file [`Site::check`] reads (`all`: [`Site::check_all`]),
    /// and each of its links into the site that leads nowhere: no such file
    /// in the output, no such `id` in the page it names, or a `file:` URL. A link to
    /// another host, or to a path of the site's own host that is not the
    /// site's, is not looked at.
    pub fn check_links(&self, all: bool) -> Result<Checked> {
        let site = Url::parse(&self.config.site.url).ok().filter(Url::has_host);
        let mut site = site.unwrap_or_else(|| Url::parse(NOWHERE).expect("a URL"));
        site.set_path(&self.base());
        let mut checked = Checked::default();
        // the pages, and later the static ones a fragment names, by file
        let mut ids: HashMap<PathBuf, HashSet<String>> = HashMap::new();
        let mut pages = Vec::new();
        for file in self.html_files(all)? {
            let path = self.output.join(&file);
            let page = Page::read(&fs::read_to_string(&path).map_err(io(&path))?);
            ids.insert(crate::paths::real(&path).map_err(io(&path))?, page.ids);
            pages.push((file, page.links, page.base));
            checked.files += 1;
        }
        // the file at each path of the site, asked for once
        let mut files: HashMap<String, Option<PathBuf>> = HashMap::new();
        for (file, links, base) in pages {
            let mut at = site.clone();
            (at.path_segments_mut()
                .map_err(|()| Error("url: not a web address".into()))?)
            .pop_if_empty()
            .extend(file.split('/'));
            let at = base.and_then(|b| at.join(&b).ok()).unwrap_or(at);
            for link in links {
                checked.links += 1;
                let mut fault = |why: String| checked.faults.push((file.clone(), format!("{link}: {why}")));
                let Ok(to) = at.join(&link) else {
                    fault("not a URL".into());
                    continue;
                };
                if to.scheme() == "file" {
                    fault("a file of one computer".into());
                    continue;
                }
                let host = |u: &Url| (u.host_str().map(str::to_string), u.port());
                if !matches!(to.scheme(), "http" | "https") || host(&to) != host(&site) {
                    continue;
                }
                let Some(path) = to.path().strip_prefix(site.path()) else {
                    continue;
                };
                let found = files.entry(path.into()).or_insert_with(|| self.file_at(path));
                let Some(target) = found else {
                    fault("no such file in the output".into());
                    continue;
                };
                let html = target.extension().is_some_and(|e| e == "html");
                let Some(id) = to.fragment().and_then(named).filter(|_| html) else {
                    continue;
                };
                if !ids.contains_key(target) {
                    let bytes = fs::read(&*target).map_err(io(target))?;
                    ids.insert(target.clone(), Page::read(&String::from_utf8_lossy(&bytes)).ids);
                }
                let there = &ids[target];
                if !there.contains(id) && !there.contains(&decode(id)) {
                    fault(format!("no such id in the page: {}", decode(id)));
                }
            }
        }
        Ok(checked)
    }

    /// The file a server sends for the URL's path `path` below the site's.
    fn file_at(&self, path: &str) -> Option<PathBuf> {
        match served(&self.output, self.trust, path)? {
            Served::File(f) => Some(f),
            Served::Folder => self.file_at(&format!("{path}/")),
        }
    }
}

/// The id a fragment names; none: the top of the page, a text to find
/// (`:~:text=`), or a script's own (`/2`, a slide of reveal.js).
fn named(fragment: &str) -> Option<&str> {
    let id = fragment.split(":~:").next().unwrap_or_default();
    let none = id.is_empty() || id.eq_ignore_ascii_case("top") || id.starts_with('/');
    (!none).then_some(id)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn what_a_page_links_to() {
        let page = Page::read(
            r##"<!DOCTYPE html><base href=/b/><base href="/c/">
            <!-- <a href="comment"> --><script src=s.js>"<a href='script'>"</script>
            <style>/* <a href="style"> */</style><title><a href="title"></title>
            <p ID="one"><a name=two href='a?x=1&amp;y=2#z'>a<b><a HREF="a?x=1&amp;y=2#z">
            <noscript><a href="noscript"></a></noscript>
            <img src="i.png" srcset="i-1.png 480w,i-2.png 2x , data:image/png;base64,AA== 3x,i-4.png,
              i-5.png" data-src="no"/>
            <svg><use xlink:href="#u"/></svg><video poster=p.jpg></video><object data="o.pdf"></object>
            <div data="no" href></div>"##,
        );
        assert_eq!(page.base.as_deref(), Some("/b/"));
        assert_eq!(page.ids, HashSet::from(["one", "two"].map(String::from)));
        let mut links = page.links.clone();
        links.sort();
        let mut expected = [
            "s.js",
            "a?x=1&y=2#z",
            "noscript",
            "i.png",
            "i-1.png",
            "i-2.png",
            "data:image/png;base64,AA==",
            "i-4.png",
            "i-5.png",
            "#u",
            "p.jpg",
            "o.pdf",
            "",
        ];
        expected.sort();
        assert_eq!(links, expected);
    }
}
