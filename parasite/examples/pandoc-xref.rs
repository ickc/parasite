//! The program pandoc-xref, of the version para.site links: what the tests
//! compare the built-in filter with.

fn main() {
    panir::filter_with(pandoc_xref::xref);
}
