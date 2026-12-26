//! Notebooks (`.ipynb`), read by pandoc's reader as stored: nothing in
//! them is ever run. What pannb (`ickc/pannb`) did to them in the Python
//! generator, built in, and their images.

use std::borrow::Cow;
use std::collections::{BTreeMap, HashMap};
use std::ops::Range;

use base64::Engine as _;
use pandadown::{Extension, Extensions, SpanKind};
use panir::Block;
use serde::Deserialize;
use serde_json::value::RawValue;

use crate::{Document, Result};

/// The extensions of pandoc's `ipynb` that are on (`pandoc
/// --list-extensions=ipynb`), those of its Markdown cells.
const CELLS: Extensions = {
    use Extension::*;
    Extensions::of(&[
        AllSymbolsEscapable,
        AutoIdentifiers,
        AutolinkBareUris,
        BacktickCodeBlocks,
        FencedCodeBlocks,
        GfmAutoIdentifiers,
        IntrawordUnderscores,
        ListsWithoutPrecedingBlankline,
        PipeTables,
        RawHtml,
        ShortcutReferenceLinks,
        SpaceInAtxHeader,
        Strikeout,
        TaskLists,
        TexMathDollars,
    ])
    .pfm()
};

/// The most that [`one_document`] adds to a notebook, in bytes: about what
/// libpandoc.wasm can read at all (80 MB of Markdown). A long note used by
/// many cells is copied into each, here outside the sandbox's memory: 610 KB
/// made to do that were 1 GB.
const MOST: usize = 64 << 20;

/// What pandadown reads the cells with, for the reader `from` (`ipynb` and
/// its extensions); none for another reader, and for one that keeps the
/// cells as they are.
fn extensions(from: &str) -> Option<Extensions> {
    let mut rest = from
        .strip_prefix("pandoc:")
        .unwrap_or(from)
        .strip_prefix("ipynb")?;
    let mut extensions = CELLS;
    while let Some(on) = rest.chars().next() {
        let name = rest.strip_prefix(['+', '-'])?;
        let end = name.find(['+', '-']).unwrap_or(name.len());
        extensions = match (Extension::from_name(&name[..end]), on) {
            (Some(e), '+') => extensions.with(e),
            (Some(e), _) => extensions.without(e),
            (None, '+') if &name[..end] == "raw_markdown" => return None,
            (None, _) => extensions,
        };
        rest = &name[end..];
    }
    Some(extensions)
}

/// A notebook's text as far as [`one_document`] reads it: a cell's source
/// where it is in it, all else passed over.
#[derive(Deserialize)]
struct Cells<'a> {
    #[serde(borrow)]
    cells: Vec<Cell<'a>>,
}

#[derive(Deserialize)]
struct Cell<'a> {
    #[serde(borrow)]
    cell_type: Cow<'a, str>,
    #[serde(borrow)]
    source: &'a RawValue,
}

/// The text of a notebook's `source` or output: a string, or its lines.
fn text(value: &serde_json::Value) -> String {
    match value {
        serde_json::Value::Array(lines) => lines.iter().filter_map(|l| l.as_str()).collect(),
        v => v.as_str().unwrap_or_default().to_string(),
    }
}

/// The notebook `source` for the reader `from`, its Markdown cells one
/// document for footnotes and link references: pandoc reads each cell
/// alone, so each is given, at its end, the definitions it uses from other
/// cells (DESIGN, "Notebooks"). Of a label defined twice the last
/// definition holds, as in pandoc's Markdown. A notebook with nothing to
/// give, or more than [`MOST`], is returned as it is.
pub(crate) fn one_document<'a>(source: &'a [u8], from: &str) -> Cow<'a, [u8]> {
    // (without a definition in it, nothing is parsed)
    let defines = source.windows(2).any(|w| w == b"]:");
    let shared = || share(std::str::from_utf8(source).ok()?, extensions(from)?);
    match defines.then(shared).flatten() {
        Some(text) => Cow::Owned(text.into_bytes()),
        None => Cow::Borrowed(source),
    }
}

/// [`one_document`]'s notebook, if a cell of it lacks a definition. (One
/// that is no notebook is left to pandoc, which says why.)
fn share(notebook: &str, extensions: Extensions) -> Option<String> {
    let cells = serde_json::from_str::<Cells>(notebook).ok()?.cells;
    let cells: Vec<(&RawValue, String)> = (cells.iter())
        .filter(|c| c.cell_type == "markdown")
        .map(|c| Some((c.source, text(&serde_json::from_str(c.source.get()).ok()?))))
        .collect::<Option<_>>()?;
    // the cells one after another, each a fragment
    let mut options = pandadown::Options::new(extensions);
    let (mut all, mut line, mut starts) = (String::new(), 1, Vec::new());
    for (_, text) in &cells {
        starts.push(all.len());
        all += &text.replace("\r\n", "\n").replace('\r', "\n");
        all += "\n";
        let next = line + all[starts[starts.len() - 1]..].matches('\n').count();
        options.fragments.push((line, next - 1));
        line = next;
    }
    starts.push(all.len());
    // the definitions, and where each label is used, in order. (The text of
    // a link counts as a label, as it is one in `[text]` and `[text][]`; a
    // definition given in vain does nothing.)
    let (mut definitions, mut uses) = (HashMap::new(), Vec::new());
    let label = |text: &str| {
        text.split_whitespace()
            .collect::<Vec<_>>()
            .join(" ")
            .to_lowercase()
    };
    let kinds = |k| {
        use SpanKind::*;
        matches!(
            k,
            FootnoteDefinition | FootnoteReference | LinkDefinition | LinkLabel | LinkText
        )
    };
    for span in pandadown::source_spans_where(&all, &options, kinds) {
        let text = &all[span.range.clone()];
        let defined = text.split_once("]:").map_or("", |t| t.0);
        // (a note's label as it is, a link's in any case and spacing)
        match span.kind {
            SpanKind::FootnoteDefinition => {
                definitions.insert(defined.to_string(), span.range);
            }
            SpanKind::LinkDefinition => {
                definitions.insert(label(defined), span.range);
            }
            SpanKind::FootnoteReference => {
                uses.push((span.range.start, text.trim_end_matches(']').to_string()));
            }
            _ => uses.push((span.range.start, format!("[{}", label(text)))),
        }
    }
    let used = |r: &Range<usize>| {
        let at = |p| uses.partition_point(|u| u.0 < p);
        uses[at(r.start)..at(r.end)].iter().map(|u| &u.1)
    };
    let (mut out, mut done, mut added) = (String::new(), 0, 0);
    for ((raw, text), at) in cells.iter().zip(starts.windows(2)) {
        let cell = at[0]..at[1];
        let mut wanted: Vec<&String> = used(&cell).collect();
        let mut given = BTreeMap::new();
        while let Some(label) = wanted.pop() {
            if let Some(d) = definitions.get(label)
                && !cell.contains(&d.start)
                && given.insert(d.start, d).is_none()
            {
                // (a note's text has references of its own)
                wanted.extend(used(d));
            }
        }
        if !given.is_empty() {
            let given: String = (given.values())
                .map(|d| format!("\n\n{}", definition(&all, d)))
                .collect();
            added += given.len();
            if added > MOST {
                return None;
            }
            let from = raw.get().as_ptr() as usize - notebook.as_ptr() as usize;
            out += &notebook[done..from];
            out += &serde_json::Value::from(format!("{text}{given}\n")).to_string();
            done = from + raw.get().len();
        }
    }
    (done > 0).then(|| out + &notebook[done..])
}

/// The definition at `at` in `text`, taken out of the list or the quote it
/// is in: its later lines without what stands before its first.
fn definition(text: &str, at: &Range<usize>) -> String {
    let before = text[..at.start].rsplit('\n').next().unwrap_or_default();
    let mut depth = before.chars().count();
    // (up to three spaces are no list's)
    if depth < 4 && before.trim().is_empty() {
        depth = 0;
    }
    let mut lines = text[at.clone()].trim_end().split('\n');
    let mut out = lines.next().unwrap_or_default().to_string();
    for line in lines {
        let marks = line.chars().take(depth);
        let marks = marks.take_while(|c| matches!(c, ' ' | '\t' | '>')).count();
        out += "\n";
        out += &line[marks..];
    }
    out
}

/// The images of a notebook's outputs, by the names pandoc's reader gives
/// them: the SHA-1 of their bytes and their type's extension.
pub(crate) fn images(source: &[u8]) -> BTreeMap<String, Vec<u8>> {
    let mut images = BTreeMap::new();
    let Ok(nb) = serde_json::from_slice::<serde_json::Value>(source) else {
        return images;
    };
    let outputs = nb["cells"].as_array().into_iter().flatten();
    let outputs = outputs.flat_map(|c| c["outputs"].as_array().into_iter().flatten());
    for data in outputs.filter_map(|o| o["data"].as_object()) {
        for (mime, value) in data {
            let text = text(value);
            let bytes = match mime.as_str() {
                "image/svg+xml" => Some(text.into_bytes()),
                "image/png" | "image/jpeg" | "image/gif" | "application/pdf" => {
                    let text: String = text.split_whitespace().collect();
                    base64::engine::general_purpose::STANDARD.decode(text).ok()
                }
                _ => None,
            };
            let ext = match mime.as_str() {
                "image/svg+xml" => "svg",
                "image/jpeg" => "jpg",
                "application/pdf" => "pdf",
                m => m.trim_start_matches("image/"),
            };
            if let Some(b) = bytes {
                images.insert(format!("{}.{ext}", sha1_smol::Sha1::from(&b).digest()), b);
            }
        }
    }
    images
}

/// pannb's `main`, or `keep_inputs` when `keep_inputs`, on the cells (the
/// top-level divs pandoc's reader makes): jupytext's front matter (a
/// first raw cell) is the document's metadata, over the reader's; a code cell's result
/// without an image that has a Markdown, HTML or LaTeX form is read from
/// that form, by `read(text, reader)`; the cells' Python code is dropped
/// unless `keep_inputs`; code cells lose their classes `cell` and `code`.
pub(crate) fn pannb(
    doc: &mut Document,
    ipynb: &crate::config::Ipynb,
    read: impl Fn(&str, &str) -> Result<Document>,
) -> Result<()> {
    let has = |a: &panir::Attr, cs: &[&str]| cs.iter().all(|c| a.classes.iter().any(|x| x == c));
    if let Some(Block::Div(d)) = doc.blocks.first()
        && let [Block::RawBlock(r)] = d.content.as_slice()
        && r.format == "ipynb"
    {
        let front = read(&r.text, "markdown")?;
        if !front.meta.is_empty() {
            // over the reader's (the notebook's own, and the site's
            // metadata file's)
            doc.meta.extend(front.meta);
            doc.blocks.remove(0);
        }
    }
    for block in &mut doc.blocks {
        let Block::Div(cell) = block else { continue };
        if !has(&cell.attr, &["cell", "code"]) {
            continue;
        }
        let mut content = Vec::new();
        for b in std::mem::take(&mut cell.content) {
            match b {
                Block::Div(o)
                    if has(&o.attr, &["output", "execute_result"])
                        || (ipynb.display && has(&o.attr, &["output", "display_data"])) =>
                {
                    match result(&o.content) {
                        Some((text, from)) => content.extend(read(text, from)?.blocks),
                        None => content.push(Block::Div(o)),
                    }
                }
                Block::CodeBlock(c) if !ipynb.keep_inputs && c.attr.classes == ["python"] => {}
                b => content.push(b),
            }
        }
        cell.content = content;
        cell.attr.classes.retain(|c| c != "cell" && c != "code");
    }
    Ok(())
}

/// pandoc's `--ipynb-output=best` as pandoc chooses for HTML, on a
/// notebook read with `all`: each output keeps its first form of the best
/// rank (its HTML, then an image, then any other but raw: the plain text;
/// LaTeX and Markdown last), its escapes left out. pandoc chooses by the
/// output format, and a read to JSON would be told `json`, for which the
/// plain text wins over the HTML; the read is one for every profile, and
/// the HTML ones are the site's.
pub(crate) fn best(doc: &mut Document) {
    struct B;
    impl panir::VisitMut for B {
        fn visit_block(&mut self, x: &mut Block) {
            let Block::Div(d) = x else {
                return panir::walk_block(self, x);
            };
            if d.attr.classes.first().is_none_or(|c| c != "output") {
                return panir::walk_block(self, x);
            }
            let rank = |b: &Block| match b {
                Block::RawBlock(r) if r.format == "html" => 1,
                Block::Para(i) if matches!(i.as_slice(), [panir::Inline::Image(_)]) => 2,
                Block::RawBlock(_) => 4,
                _ => 3,
            };
            let best = (0..d.content.len()).min_by_key(|&i| (rank(&d.content[i]), i));
            if let Some(i) = best {
                let mut kept = d.content.swap_remove(i);
                if let Block::CodeBlock(c) = &mut kept {
                    let text = crate::quarto::controls(c.text.as_bytes().into());
                    c.text = String::from_utf8_lossy(&text).into_owned().into();
                }
                d.content = vec![kept];
            }
        }
    }
    panir::VisitMut::visit_pandoc(&mut B, doc);
}

/// An output's text holding ANSI escapes (a program's colours, as a
/// terminal shows them; pandoc's reader keeps them with `output = "all"`,
/// else drops them): its colours and bold as spans of classes `ansi-red`…
/// and `ansi-bold` (the theme's, each pair tested for contrast), every
/// other escape left out.
pub(crate) fn ansi(doc: &mut Document) {
    struct A;
    impl panir::VisitMut for A {
        fn visit_block(&mut self, x: &mut Block) {
            if let Block::CodeBlock(c) = x
                && c.text.contains('\x1b')
            {
                let html = format!("<pre class=\"ansi\"><code>{}</code></pre>", ansi_html(&c.text));
                *x = Block::RawBlock(Box::new(panir::RawBlock {
                    format: "html".into(),
                    text: html.into(),
                }));
            }
            panir::walk_block(self, x);
        }
    }
    panir::VisitMut::visit_pandoc(&mut A, doc);
}

const COLOURS: [&str; 8] = [
    "black", "red", "green", "yellow", "blue", "magenta", "cyan", "white",
];

/// `text` as HTML, its escapes made spans or left out.
fn ansi_html(text: &str) -> String {
    let (mut out, mut colour, mut bold) = (String::new(), None, false);
    for (i, part) in text.split('\x1b').enumerate() {
        let mut rest = part;
        // a CSI sequence, `[` parameters and a final byte: SGR (`m`) read
        if i > 0
            && let Some(csi) = part.strip_prefix('[')
        {
            let end = csi.find(|c: char| c.is_ascii_alphabetic() || c == '@' || c == '~');
            let end = end.unwrap_or(csi.len());
            if csi[end..].starts_with('m') {
                for p in csi[..end].split(';') {
                    match p.parse::<u8>().unwrap_or(0) {
                        0 => (colour, bold) = (None, false),
                        1 => bold = true,
                        22 => bold = false,
                        n @ (30..=37 | 90..=97) => colour = Some(COLOURS[usize::from(n % 10)]),
                        39 => colour = None,
                        // 256 colours and RGB: their numbers are not codes
                        38 | 48 => break,
                        _ => {}
                    }
                }
            }
            rest = &csi[(end + 1).min(csi.len())..];
        }
        let text = rest
            .replace('&', "&amp;")
            .replace('<', "&lt;")
            .replace('>', "&gt;");
        let classes: Vec<String> = (colour.map(|c| format!("ansi-{c}")).into_iter())
            .chain(bold.then(|| "ansi-bold".to_string()))
            .collect();
        match classes.is_empty() || text.is_empty() {
            true => out += &text,
            false => out += &format!("<span class=\"{}\">{text}</span>", classes.join(" ")),
        }
    }
    out
}

/// A result's text and the reader to read it with: its Markdown, HTML or
/// LaTeX form (in that order), unless it holds an image (a paragraph).
fn result(blocks: &[Block]) -> Option<(&str, &'static str)> {
    if blocks.iter().any(|b| matches!(b, Block::Para(_))) {
        return None;
    }
    let form = |f: &str| {
        blocks.iter().find_map(|b| match b {
            Block::RawBlock(r) if r.format == f => Some(r.text.as_str()),
            _ => None,
        })
    };
    [
        ("markdown", "markdown"),
        ("html", "html+raw_tex"),
        ("latex", "latex+raw_tex"),
    ]
    .into_iter()
    .find_map(|(f, reader)| form(f).map(|t| (t, reader)))
}

#[cfg(test)]
mod tests {
    #[test]
    fn ansi() {
        let text = "a \x1b[97mB\x1b[0m[x] \x1b[1;31mC\x1b[38;5;1md\x1b[0m <e>\x1b[2K";
        let html = super::ansi_html(text);
        assert_eq!(
            html,
            "a <span class=\"ansi-white\">B</span>[x] <span class=\"ansi-red ansi-bold\">C</span><span class=\"ansi-red ansi-bold\">d</span> &lt;e&gt;"
        );
    }
    /// A notebook of Markdown cells.
    fn notebook(cells: &[&str]) -> String {
        let cells = cells
            .iter()
            .map(|c| serde_json::json!({"cell_type": "markdown", "metadata": {}, "source": c}));
        let cells: Vec<_> = cells.collect();
        serde_json::json!({"nbformat": 4, "nbformat_minor": 4, "metadata": {}, "cells": cells}).to_string()
    }

    /// The blocks of a notebook's cells as pandoc reads them, one after
    /// another.
    #[cfg(feature = "libpandoc")]
    fn blocks(notebook: &str, from: &str) -> Vec<panir::Block> {
        use crate::engine::{Engine, Libpandoc, Reader};
        let pandoc = Libpandoc::new(vec![".".into()], [].into_iter(), Default::default()).unwrap();
        let text = super::one_document(notebook.as_bytes(), from);
        let doc = pandoc.read(&text, &Reader::plain(from), crate::Trust::Trusted);
        let cells = doc.unwrap().blocks.into_iter().flat_map(|b| match b {
            panir::Block::Div(d) => d.content,
            b => vec![b],
        });
        // (the comment `as_one_document` puts between cells)
        cells
            .filter(|b| !matches!(b, panir::Block::RawBlock(r) if r.text.trim() == "<!-- -->"))
            .collect()
    }

    /// The cells of a notebook read as their text joined is, by the same
    /// pandoc Markdown. (Between them a comment, so that one cell's list or
    /// indented code does not go on in the next: cells stay apart.)
    #[cfg(feature = "libpandoc")]
    #[test]
    fn as_one_document() {
        let books: &[&[&str]] = &[
            // defined after and before; every form; a note twice
            &[
                "Text[^a], [link][r], [r], [R][] and ![pic][img].",
                "Again[^a]. [Of  two\nwords][my   Ref]",
                "[^a]: The *note*.\n\n[r]: https://example.org/ \"T\"\n[My ref]: </a b>\n  'title'",
                "[img]: pic.png",
                "After: [r] and[^a].",
            ],
            // twice: the last holds, over a cell's own too
            &[
                "[r][] own[^a].\n\n[r]: /first\n\n[^a]: First.",
                "[r]: /second\n\n[^a]: Second.",
                "[r]: /third\n\n[^a]: Third.\n\nX[^a] [r].",
            ],
            // a note's own references, its paragraphs, code and heading
            &[
                "One[^long]. Two[^long].",
                "[^long]: See [r] and *more*\nlazily.\n\n    A paragraph.\n\n        code [r]\n\n    ```\n    fenced\n\n    [r]: /no\n    ```\n\n    - a list\n\n    ## In the note\n\nAfter it.",
                "[r]: /r",
            ],
            // definitions in a quote and in a list
            &[
                "A[^q] B[^l] [q] [l]",
                "> [^q]: Quoted\n> note\n>\n>     its second\n>\n> [q]: /q",
                "- item\n\n    [^l]: Listed\n\n        its second\n\n    [l]: /l\n\nEnd.",
                "  [^i]: Indented\n\n    its second",
                "C[^i]",
            ],
            // code defines nothing and uses nothing; nor does what is escaped
            &[
                "[r] A[^a] `[u]` \\[u]",
                "```\n[r]: /no\n[^a]: No.\n```\n\n    [r]: /no",
                "Para\n[r]: /no",
                "[u]: /u",
            ],
            // ends that could take in what is added
            &[
                "- item [r]\n- two[^a]",
                "> quote[^a]",
                "| a |\n|---|\n| [r] |",
                "    code\n\n[r]",
                "# Head [r]",
                "[r]\n---",
                "[r]: /r\n\n[^a]: A.",
            ],
            // links alone
            &["[r] [x][R]", "[r]: /first", "> [r]: <> 'T'", "[r]"],
            // a label's case: a link's in any, a note's as it is
            &["[LINK] N[^A]", "[link]: /l\n\n[^a]: Lower."],
        ];
        for from in [
            crate::IPYNB,
            "ipynb",
            "ipynb+footnotes-shortcut_reference_links",
            "pandoc:ipynb+footnotes+fenced_divs+link_attributes+citations",
        ] {
            // (with footnotes off pandoc takes `[^a]: Two words.` for a link
            // to `Two words.`, which pandadown does not)
            let notes = from.contains("+footnotes");
            for cells in books.iter().filter(|b| notes || !b.concat().contains("[^")) {
                let one = blocks(&notebook(&[&cells.join("\n\n<!-- -->\n\n")]), from);
                assert_eq!(blocks(&notebook(cells), from), one, "{from}: {cells:?}");
            }
        }
        // on purpose not as joined: a fence left open ends with its cell
        let open = notebook(&[
            "```\nopen",
            "[r] A[^a]",
            "```\n[r]: /no\n```",
            "[r]: /r\n\n[^a]: A.",
        ]);
        let open = format!("{:?}", blocks(&open, crate::IPYNB));
        assert!(open.contains("\"/r\"") && open.contains("Note("), "{open}");
    }

    /// Only the sources that lack a definition are changed, whatever their
    /// form, and nothing for a reader that would not read it.
    #[test]
    fn a_notebook_changed_only_where_it_lacks_a_definition() {
        let one = |text: &str, from: &str| {
            String::from_utf8(super::one_document(text.as_bytes(), from).into_owned()).unwrap()
        };
        let book = "{ \"cells\": [\n {\"cell_type\":\"markdown\", \"metadata\": {\"z\":1.50, \"a\":2}, \"source\": [\"A[^a]\\n\", \"[r]\"], \"attachments\": {}},\n {\"cell_type\":\"code\", \"source\":\"x[r]: 1\", \"outputs\":[{\"text\": \"[r]: /out\"}]},\n {\"source\": \"[^a]: \\u004eote.  Text\\r\\n\\r\\n[r]: /r\", \"cell_type\":\"markdown\"}], \"nbformat\":4 }";
        let given = book.replace(
            "[\"A[^a]\\n\", \"[r]\"]",
            "\"A[^a]\\n[r]\\n\\n[^a]: Note.  Text\\n\\n[r]: /r\\n\"",
        );
        assert_eq!(one(book, crate::IPYNB), given);
        // footnotes off: the link's alone
        let links = given.replace("[^a]: Note.  Text\\n\\n[r]", "[r]");
        assert_eq!(one(book, "ipynb"), links);
        for from in ["ipynb+raw_markdown", "markdown"] {
            assert_eq!(one(book, from), book, "{from}");
        }
        for same in [
            notebook(&["A[^a]\n\n[^a]: Here.", "[u] and [^u]", "[r]: /unused"]),
            "{\"cells\": \"]:\"}".into(),
            "not JSON ]:".into(),
        ] {
            assert_eq!(one(&same, crate::IPYNB), same);
        }
        // a note of 1.25 MB used in 50 cells, and in 60: more than MOST
        let long = format!("[^a]: {}", "word ".repeat(1 << 18));
        for (uses, given) in [(50, true), (60, false)] {
            let mut cells = vec!["x[^a]"; uses];
            cells.push(&long);
            let book = notebook(&cells);
            assert_eq!(one(&book, crate::IPYNB) != book, given, "{uses}");
        }
    }
}
