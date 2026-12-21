# prelum

The unified development workspace for Prelum: every crate is a git submodule,
and the root `Cargo.toml` patches each published git dependency to its local
submodule, so one checkout builds and tests everything.

The workspace keeps what the crates do not: the Allium specifications
(`spec/`), the translation rulebook (`migration/`), and the gates and
profilers (`tools/`).  The project documentation and the reference-source
lock live in [typographia/prelum-meta](https://github.com/typographia/prelum-meta).

```
crates/prelum-input/    L0: bytes -> tokens (catcodes, tokenizer, spans)
crates/prelum-expand/   L1: the eqtb, groups, macro expansion, the main loop,
                        registers, dimension scanning, paragraphs,
                        alignments, unboxing and the node printer
crates/prelum-font-tfm/ L2: TFM metrics and virtual fonts (`.vf`)
crates/prelum-font/     L2: the metrics trait over TFM and OpenType
crates/prelum-font-otf/ L2: OpenType metrics, MATH and XDV glyphs
crates/prelum-shape/    L3: native words set by the shaper
crates/prelum-type1/    L2: Type1 programs, eexec and charstring outlines
crates/prelum-lua/      M7: Lua for the LuaTeX personality (`piccolo`, all targets)
crates/prelum-box/      L2: nodes, dimensions and glue setting
crates/prelum-hyphen/   L2: hyphenation patterns and exceptions
crates/prelum-par/      M1: Knuth-Plass line breaking and the paragraph
crates/prelum-format/   M2: the state `\dump` writes and a load restores
crates/prelum-scene/    M1: a page as a flat list of drawing ops
crates/prelum-svg/      M1: the SVG writer, scene in and bytes out
crates/prelum-woff2/    M1: the embedded font, Type1 outlines as WOFF2
crates/prelum-cli/      the `prelum` binary
vendor/piccolo/         the Lua VM, with the one `PRELUM PATCH` (string metatable)
spec/                   Allium specifications, one per module
migration/RULEBOOK.md   how WEB-Pascal is translated; read before writing code
tools/                  spec coverage, gates and profilers
TODO.md                 the gap to a TeX/LaTeX family run, one item per gap
ARCH-TODO.md            the decisions those gaps share
```

```sh
git clone --recurse-submodules https://github.com/typographia/prelum.git
cd prelum
cargo test --workspace
cargo run -p prelum-cli --features lua -- a.tex --lua   # \directlua runs
allium check spec/lexer.allium                          # specification diagnostics
tools/gates.py                                          # every gate, one exit code
tools/pgf-vectors.py                                    # the vector gate
tools/pgf-pixels.py                                     # the pixel gate
tools/t3-pixels.py                                      # xetex against xelatex
tools/latex-testfiles.py                                # the LaTeX2e .lvt/.tlg suite
tools/pdftex-tests.py                                   # pdftexdir/tests + .test checks
tools/quick-gate.sh                                     # the fast loop
tools/profile.sh heap a.tex                             # heap flame graph (docs/09)
```

To update a crate, commit it in its own repository and bump the submodule:

```
git -C crates/prelum-box pull
git add crates/prelum-box
```

`git submodule update --remote` moves every submodule to its branch tip; the
umbrella's commit records the exact revisions, so tag the umbrella when a set
of revisions is known to work together.

The third-party reference tree (`refs/`) is not versioned anywhere: the meta
repository locks each checkout and `tools/refresh-refs.sh` recreates it beside
this one (`PRELUMS_REFS` points the script at another target).  Tests that read a reference font or pattern skip when it
is absent; the gates and the oracle tests need it.

Licensed under MIT OR Apache-2.0.
