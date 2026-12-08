$numbering.typ()$

$definitions.typ()$

$typst-template.typ()$

// a table's caption is above it (Quarto's tbl-cap-location); a table without a caption is
// no numbered float (pandoc writes every table as a figure): the table alone, which may
// break across pages, as Quarto writes it
#show figure.where(kind: table): set figure.caption(position: top)
#show figure.where(kind: table, caption: none): set block(breakable: true)
#show figure.where(kind: table, caption: none): it => {
  counter(figure.where(kind: table)).update(n => n - 1)
  it.body
}
$if(highlighting-definitions)$
// a code block as wide as the text, padded and rounded (Quarto's Skylighting block)
#let Skylighting = {
  let highlighted = Skylighting
  (..args) => {
    set block(width: 100%, inset: 8pt, radius: 2pt)
    highlighted(..args)
  }
}
$endif$

$for(header-includes)$
$header-includes$
$endfor$

$page.typ()$

$typst-show.typ()$

$for(include-before)$
$include-before$
$endfor$

$body$

$notes.typ()$

$biblio.typ()$

$for(include-after)$
$include-after$
$endfor$

