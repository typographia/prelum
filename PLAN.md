# PLAN — task research, designs, steps and workstreams

Status: planning snapshot **2026-12-21**, Prelum tip `0c95832` + latest
submodule remotes.  This file records the details discovered while planning;
implementation may adjust the order, but changes to architecture decisions go
through `ARCH-TODO.md` and checkbox progress goes in `TODO.md`.

Related files:

- `GOAL.md` — the three program goals (memory/performance, incremental
  architecture, TeX/LaTeX alignment).
- `ARCH-TODO.md` — binding architecture decisions (new §13–§18).
- `TODO.md` — live task queue (`PERF-*`, `INC-*`, `LATEX-*`, `PDF-*`,
  `XETEX-*`, `LUA-*`, `GATE-*` and legacy `A/B/C/D/E/F/G/H/J` IDs).

---

## 1. Current baseline (measured 2026-12-21)

### 1.1 Commands and results

| Command | Result |
|---|---|
| `tools/check-primitives.py` | tex.web **322/322**, e-TeX **72/72**, pdfTeX **429/546** (117 missing), XeTeX **494/494**, LuaTeX **26/173** (147 missing); 264 known gaps |
| `tools/trip-compare.py` / `tools/trip.py` | 197 reference complaints, port 121, agree **72** (floor 72), first divergence at 72 |
| `tools/etrip.py` | **FAIL** line 94: `.\trip q` vs `.\trip q (ligature |)` |
| `tools/plain-corpus.py` | 7 documents, **0 problems** |
| `tools/latex-format.py` | 791,469 bytes, reproducible; byte parity SKIPPED (reference version differs) |
| `tools/latex-corpus.py` | 6 documents, **0 problems** |
| `tools/pdftex-tests.py` | 1 passed, 3 known failures (`expanded`, `fileread`, `mapnumber`), 4 skipped (missing fixtures) |
| `tools/xetex-tests.py` | 1 passed, 3 known failures (`badbmp`, `bug73`, `ctrlsym`) |
| `tools/luatex-tests.py` | 0 passed, 1 known failure (`luaimage`) |
| `tools/latex-testfiles.py` | 1785 cases; **114 pass / 1671 known failures**; full run timed out >15 min; non-baseline 114 cases verified pass; all 818 XeTeX cases blocked by harness format bug |
| `cargo test --workspace --release --no-fail-fast` | **1896 passed / 8 failed** |
| `cargo test --release -p prelum-cli --features lua --test article --test plain` | article 2/2, plain 4/4 pass |
| Heavy pgf gates | not re-run today; `docs/16` record (2026-12-06): vectors 2355/2355, pixels 2353 pass/1 fail/1 skip, T3 44 pass/2 known/4 skip |

### 1.2 The 8 failing workspace tests (root causes identified)

| Test | File | Failure / likely root cause |
|---|---|---|
| `every_citation_still_names_the_module_it_written_against` | `crates/prelum-webmap/tests/webmap.rs` | stale `tex.lock` cites after source moves; bless after review |
| `rule_success_a_ligature_keeps_its_components` | `prelum-expand/tests/ligature.rs:415` | `cmr10 ffi` emits `Glyph{ch:14}` instead of `Ligature`: chained ligature state (`ligature_present`) lost in `prelum-font-tfm/src/word.rs` when `Step::Left` has `pass==0` |
| `rule_success_a_ligature_prints_its_components` | `prelum-expand/tests/showbox.rs:285` | same ligature-chain root cause (`(ligature fi)` missing) |
| `rule_success_a_hyphen_inside_a_ligature_resets_the_word` | `prelum-par/tests/hyphen.rs:208` | same; reconstituted `fi` lacks components |
| `rule_success_a_negative_amount_narrows_and_keeps_its_sign_in_the_name` | `prelum-expand/tests/letterspace.rs:66` | `round_xn_over_d` uses signed `n` with `x.abs()`, truncating negatives (`-32767` vs `-32768`) |
| `rule_success_the_line_is_trimmed_and_the_end_is_an_empty_line` | `prelum-expand/tests/io.rs:202` | new `max_print_line` wrapping changes transcript line; reconcile expectation/logic |
| `a_fraction_uses_the_math_axis_and_script_parameters` | `prelum-expand/tests/xetex_math_font.rs:64` | widths match, heights/depths wrong; triage math/font params/axis in `interp/math.rs`/`prelum-math` |
| `trip_dumps_at_line_92` | `prelum-expand/tests/interp.rs:862` | transcript header/`\show` ordering drift near line 60 |

The ligature family also explains `etrip.py` line 94.  Fix these first; they
touch shared typography/transcript paths used by most LaTeX testfiles.

---

## 2. Goal 3 — LaTeX2e compatibility harness and work breakdown

### 2.1 `tools/latex-testfiles.py` mechanics

- Reads bundle `build.lua`/`config-*.lua` for `testfiledir`, `testsuppdir`,
  `checkruns`, `checkengines`, `stdengine`, `checksearch`, `checkdeps`.
- Default bundles: `base`, `required/amsmath`, `required/graphics`,
  `required/tools`; base configs: `build`, `config-1run`, `config-ltcmd`,
  `config-lthooks`, `config-lthooks2`, `config-ltmarks`,
  `config-lttemplates`; required bundles use `build` unless `--config` given.
- Engine map: `pdftex -> pdftex`, `xetex -> xetex`, `etex -> pdftex`;
  **`luatex` is absent and skipped as unsupported** — must be added using the
  built-in Rust Lua implementation (§5).
- Builds one format (`latex.fmt`) via `build_format()` and reuses it for all
  cases.  **Defect P0-H1:** XeTeX cases invoke `--personality xetex` with a
  pdfTeX-personality format; CLI rejects it, so **818/818 XeTeX cases fail
  before writing a log**.  Fix: per-personality format paths/cache and
  separate builds (`--personality xetex -ini latex.ltx`; later
  `--personality luatex --lua`).
- Per case: copies support files, runs `.lvt` `checkruns` times (with `-T dvi`
  for pdftex/etex, `-T xdv` for xetex), compares normalized log with
  `<stem>.<engine>.tlg` or `<stem>.tlg`.
- `texref.normalize_transcript` currently normalizes fewer rules than l3build
  (see §2.3).  `tools/latex-testfiles.baseline` is CRLF, 1671 case IDs plus
  comments; `texref.judge` requires unlisted failures to fail and suggests
  stale entries for removal; `--record` writes LF and must not be used without
  preserving CRLF/review.
- Useful commands:

```sh
python3 tools/latex-testfiles.py --list
python3 tools/latex-testfiles.py --list --bundle base --config config-lthooks
python3 tools/latex-testfiles.py --no-build-format --jobs 4 \
  --bundle base --config build --file github-0049,tlb1571
python3 tools/latex-testfiles.py --no-build-format --jobs 8 \
  --bundle required/amsmath --config build --file amsldoc-1,tlb-binom-01
python3 tools/latex-testfiles.py --no-build-format --jobs 8 \
  --bundle base --config config-lthooks --file lthooks-001,filehook-001
python3 tools/latex-testfiles.py --no-build-format --jobs 8 \
  --bundle required/graphics --config build --file tlb-scale-001,github-0519
python3 -m unittest discover -s tools/tests -p 'test_*.py'
```

### 2.2 Case inventory and failure clusters

1785 cases total (935 pdfTeX, 818 XeTeX, 32 eTeX); 1671 baseline failures:

| Bundle/config | pdftex fail | xetex fail | etex fail | total |
|---|---:|---:|---:|---:|
| `base/build` | 529 | 601 | 0 | 1130 |
| `base/config-lthooks` | 83 | 0 | 0 | 83 |
| `base/config-ltcmd` | 17 | 18 | 0 | 35 |
| `base/config-lthooks2` | 26 | 0 | 0 | 26 |
| `base/config-ltmarks` | 13 | 0 | 0 | 13 |
| `base/config-lttemplates` | 9 | 0 | 0 | 9 |
| `base/config-1run` | 3 | 3 | 0 | 6 |
| `amsmath/build` | 38 | 43 | 0 | 81 |
| `graphics/build` | 0 | 32 | 19 | 51 |
| `tools/build` | 116 | 121 | 0 | 237 |
| **Total** | **834** | **818** | **19** | **1671** |

All 114 current passes are pdftex (101) + etex (13); zero XeTeX pass because of
the format bug.

**A. Harness format personality (818 cases, P0-H1).** One `latex.fmt` built
with pdftex personality; every xetex case fails with personality refusal.
Fix per-personality format build/selection and stale-cache invalidation.

**B. l3build normalization gaps (partial port immediately passes 112/824
existing non-XeTeX failure logs, P0-H2).** Largest gaps:

- `OMIT`/`TIMO` regions: 793/938 logs contain them; 255 baseline first diffs.
- `l.<num> ` → `l. ...` consuming the following space (l3build
  `gsub("^l%.%d+ ", "l. ...")`): 84 first diffs.
- `line ...` three dots vs current four (`line ....`).
- Register/box masking: `> \box<num>=` → `> \box...=`, `\countN`/`\skipN`/
  `\toksN`/`\writeN` → `...`.
- `.fd` continuation lines dropped; file/path traces, `(./`, `../`,
  `\special`, `.enc`, `ENV`-style paths; wrapped-line joining at
  `max_print_line`; caret/date/version normalization.
- Samples: `build:github-0186`, `build:github-0081`,
  `config-lthooks:lthooks-001`, `amsmath:build:github-0734`,
  `build:github-0022c`.

**C. Font discovery (56/824 logs, P0-H3).** `font_dirs()` only includes
directories with `REQUIRED_FONTS` (mostly cmr/cmex10 etc). 49 logs miss AMS
7/5/8 pt fonts (`cmex7`, `cmmib7`, `cmbsy7/5`, occasionally `cmex8` etc.) in
`texlive/.../amsfonts/cmextra` and `.../symbols`; 7 logs miss LM/EC/TS1 fonts
(`ec-lmr10`, `ec-lmss10`, ...) under `/usr/share/texmf/fonts/tfm/public/lm`.
Prefer generic `kpsewhich`/root discovery over growing `REQUIRED_FONTS`.
Blocks `amsldoc-1..6`, `github-0126`, `github-0263`, `github-amsmath-*`,
`tlb-binom-01`, `tools:github-0118-*`, `build:github-0444`, etc.

**D. `\tracingoutput`/`\showoutput` shipout dump (255 baseline cases expect
`Completed box being shipped out`; 276 `.lvt` use showoutput/tracingoutput;
P0 LATEX-01).** Counts: base 166, tools 48, amsmath 17, config-lthooks2 14,
config-lthooks 6, graphics 4. Engine stores `TracingOutput` in eqtb but
shipout emits no header/box dump. One hook in shipout/output path + existing
`show::Printer` unlocks a large fraction. Samples `build:github-0049`,
`tools:build:tlb1571`, `amsmath:build:amsldoc-1`.

**E. `\showstream` and newer LaTeX3/web2c primitives (22 first-diff
`\tex_showstream:D`; 29 `.lvt` use `\ShowHook`; P0 LATEX-02).** Missing
`showstream.ch` semantics (`\iow_show:n`, `\iow_now:Nn \tex_showstream:D`),
plus absent probes `\partokencontext`, `\partokenname`, `\tracingstacklevels`,
`\suppresslongerror`, `\suppressoutererror`, `\suppressmathparerror`,
`\suppressifcsnameerror`, `\suppressprimitiveerror`, `\ifcondition`. Add
`showstream.ch` (and merged web2c `.ch`) to `tools/check-primitives.py` so the
ledger sees them. Samples `github-0424`, `0944`, `0962b`, `1407-rollback`,
`ltcmdhooks-008/013/014/015`, `lthooks-029-*`.

**F. e-TeX multi-class marks (13 `config-ltmarks` cases, P0 LATEX-03).**
Engine keeps only class 0 (`eqtb.rs:2044` comment; `prim_topmarks` etc.
no-op except class 0; `scan_marks_class` returns empty for non-zero).
LaTeX `ltmarks` assigns dynamically (`\c__mark_class_foo_mark=\marks4`) and
uses `\topmarks`/`\firstmarks`/`\botmarks`/`\splitfirstmarks`/
`\splitbotmarks`. Need per-class storage in page builder/`\vsplit` and format
persistence; tests `config-ltmarks:xmarks-001..010`, `github-0836`,
`github-1359/1359b`.

**G. lthooks/ltcmd/lttemplates behavior/diagnostics.** After partial
normalization: remaining top diffs include `\tex_showstream:D`, file trace
`(l3backend-dvips.def`, `Code labels for sorting`, error context
`<inserted text>`/`<recently read> }`, ` ...` vs token context, `\NoValue`.
`config-lthooks:filehook-001` timed out after 10 s in a spot run — isolate
early (possible recursion/performance defect).

**H. Math/layout/transcript residuals.** `xetex_math_font` fraction
height/depth regression; `amsmath:github-1289` (0.0pt vs 1.94444pt),
`tlb-binom-01` (`\ht0` 23.5002pt vs 0.0pt after fonts fixed); `github-0524`
`\tracingassigns`; error wording/recovery (`github-0354/0587/1099`,
`ltcmd008/009`); UTF-8 filename `github-0519`; path search
`github-0414/0422`; `tlb-clubpenalty-001` trailing output.

**I. Verbatim/opt-in bundles.** `required/firstaid` 39 lvt (checkruns=2,
external packages via kpsewhich), `required/latex-lab` 420 lvt (pdftex+luatex,
tagging/mathML, config-*), `required/cyrillic` 1 lvt.  `babel` is not in
refs; system TeX Live has amsmath/graphicx/hyperref/fontspec/unicode-math/
babel/polyglossia/microtype/beamer/book/report/memoir and LM Math OTF.

**GATE-02 matrix (2026-12-21).**  `tools/gate02.py` is the opt-in reference
gate command: it runs the three bundle entries through
`tools/latex-testfiles.py --bundle ... --config ... --baseline
tools/gate02-baselines/<name>.baseline`, and wraps the remaining items with
the existing tools (`trip.py --dvi`, `pdf-oracle.py` ->
`pdf-svg-parity.py`, `luatex-tests.py`, `xdv-parity.py`, `package-matrix.py`,
`edit-replay.py`, `paragraph-fuzz.py`).  `--only`, `--list`, `--json`,
`--strict-skips`, `--limit` and `--cli` make partial runs explicit; skips are
visible and failures exit nonzero.  `latex-testfiles.py --baseline PATH`
keeps opt-in ledgers separate from the default `latex-testfiles.baseline`;
`latex-format.py` also runs `cyrillic/cyrlatex.ins`.  The gate remains open:
cached formats were stale during the survey (no full bundle run), opt-in
ledgers are unrecorded, `latex-testfiles.py` has no `luatex` engine mapping
yet, and J2/J7/J10-text/J11/J12/J14 still have real engine or fixture gaps
(see the GATE-02 status in `TODO.md`).

**GATE-02 follow-up (2026-12-21).**  `latex-testfiles.py` maps `luatex` to
`--personality luatex --lua` with `latex-luatex.fmt`/header byte 2, probes the
CLI for `--features lua` (visible SKIP), and exposes `--luatex` for
mixed-engine configs; LuaTeX-only configs run by default.  Recursive
kpsewhich dependency resolution and the reference `pdfmanagement`/`tagpdf`/
`graphics-def`/`mwe` input dirs let opt-in bundles resolve external packages.
`lua-replay.py` and `gate02.py` report missing `--features lua` visibly and
keep deterministic JSON.  Opt-in baselines for firstaid (64 known failures /
66 cases) and cyrillic (1 known failure / 2 cases) were recorded from real
v15-format runs; latex-lab's full 337-case run timed out and remains
unrecorded, as does shaping.

**GATE-02 J7/latex-lab follow-up (2026-12-21).**  J7 with the pdf-enabled
release CLI still showed the same 197/173056 px (0.11384%) poppler difference
(ink boxes identical; mupdf passes at 41/173056 px), and the later release
rebuild without the `pdf` feature now makes the gate a visible SKIP.  The
bounded latex-lab subset (`--limit 5`) completed with 1 pass/4 known failures
and recorded `tools/gate02-baselines/latex-lab.baseline` (explicitly commented
as bounded); the full 337-case run remains unrecorded.  `latex-testfiles.py`
now resolves relative `--cli` paths.  J10 XDV parity passes both text and
rules after the engine XDV TFM fix.

**GATE-02 J12 shaping baseline (2026-12-21).**  The wired shaping corpus is
`corpus/packages/{fontspec,unicode-math,polyglossia}.tex`; reference shaping
samples under `refs/engines/retex/samples/m6` and `m3`, the retex fontspec
seed, and Tectonic OTF assets/outputs were identified but left unwired because
they need external fonts/OTF setup.  The full 6-case matrix ran with the
release CLI and cached v15 formats (`--no-build-format`): 0 passed, 3 xetex
failures (undefined control sequence), 3 luatex skips (reference lualatex
lacks `lmroman10-regular` metrics/luaotfload).  `tools/gate02-baselines/
shaping.baseline` records the 3 xetex known failures with provenance;
`gate02 --only j12-shaping --no-build-format` now passes with visible skips.

**GATE-02 J2 trip DVI triage (2026-12-21).**  The first DVI divergence is a
writer/plumbing bug, not a normalizer issue: `prelum-dvi` hardcoded DVI
magnification 1000 (trip sets `\mag 2000`) and ignored `\hoffset`/
`\voffset` in `Writer::page` (trip's first `down4` is 2pt high).  The writer
now has additive `DviParameters` APIs and a unit test; `prelum-cli` still
needs to pass eqtb's mag/offsets.  After those, trip DVI still diverges at
page -5000 from engine page-builder/insertion/error-recovery differences
(9 vs 16 pages, 3452 vs 7290 log lines, missing openout whatsit nodes and
different font allocations).

**GATE-02 J11 image corpus gate (2026-12-22).**  Added bounded
`tools/image-corpus.py` (9 cases) for the four pdfTeX image fixtures
(`jpgcopy`, `pdfimage`, `pdfobjfile`, `pdfreuse`) plus direct specials.  It
locates the reference fixtures/assets (local fixtures fallback), copies them
into work dirs, runs Prelum with `--input-dir`/`--font-dir`, and mirrors the
reference `.test` checks; missing fixtures/pdftex/`xdvipdfmx`/CLI `pdf`
feature are visible SKIPs while Prelum failures are never skipped.  Passing
probes: `special:psfile-eps` (deterministic embedded-PNG EPS wrapper; DVI
special preserved, PDF image XObject, SVG `--outlines` `<image>`) and
`special:xdv-image` (`pdf:image` special in XDV converted by `xdvipdfmx`).
Known failures recorded in `tools/gate02-baselines/images.baseline` (2 passed,
7 known): the four pdfTeX fixtures need missing image/PDF primitives, raw
PNG/JPEG `psfile` and top-level `epsfile=` emit no image, and
`\XeTeXpicfile` is not implemented yet.  Default text `-T svg` omits images
(`prelum-svg/src/lib.rs:801`); `--outlines` writes them.  Wired into
`gate02.py`; `gate02 --only j11-images` passes with the recorded ledger.

**GATE-02 J11 direct PNG/JPEG and epsfile follow-up (2026-12-22).**
`micro-gs` now accepts direct PNG/JPEG bytes in image file placement (magic
plus IHDR/SOF dimensions), using native pixel dimensions at 72 dpi when no
box or `rwi`/`rhi` is supplied, while preserving `interpolate=false`,
explicit box/`rwi`/`rhi`/CTM geometry, and EPS-wrapper behaviour; malformed
inputs are rejected without panics.  `prelum-scene` recognizes top-level
`epsfile=` alongside `psfile=` case-insensitively and keeps `ps:` parameter
handling.  Added 6 micro-gs unit tests and 6 scene image tests; release
tests, clippy `-D warnings`, wasm32 checks and `check-layers.py` pass.  The
tools image-corpus baseline was left untouched; after a CLI rebuild it
should be re-recorded to clear `special:psfile-raw` and
`special:epsfile-eps`.

**GATE-02 J11 PDF inclusion probe and baseline re-record (2026-12-22).**
`tools/image-corpus.py` now has 10 cases; new `special:psfile-pdf` places a
generated deterministic 12x8bp one-page PDF through
`\special{psfile="tiny.pdf" rwi=400 rhi=400}` and checks DVI special
preservation, PDF `/Subtype /Form` (or image XObject), and SVG `--outlines`
`<image>` with an `application/pdf;base64` data URI (decoded bytes equal the
source PDF).  Full run with `target/release/prelum`: 5 passed
(`special:psfile-eps`, `special:psfile-raw` PNG+JPEG, `special:psfile-pdf`,
`special:epsfile-eps`, `special:xdv-image`) and 5 known failures
(`pdftex:jpgcopy/pdfimage/pdfobjfile/pdfreuse` missing primitives,
`special:xetex-picfile` not implemented).  Shrink-only `--record` preserved
the 5-entry `tools/gate02-baselines/images.baseline` (no new failures, no
unrun entries dropped) and fixed its stale provenance comment to 10 cases /
5 passed / 5 known.  `gate02 --only j11-images --cli target/release/prelum`
PASSes (`1 passed, 0 skipped, 0 failed`; `image-corpus: 5 passed, 5 known
failures`).  Added tiny-PDF/Form/data-URI/failure-path tests in
`tools/tests/test_image_corpus.py` and j11 `--baseline-dir` forwarding in
`tools/tests/test_gate02.py` (31 targeted tests OK); `py_compile` and
`check-layers.py` clean.  Remaining: pdfTeX image/PDF primitives, XeTeX
`\XeTeXpicfile`/`\XeTeXpdffile` + XDV image path, pdfreuse rewrite/shell
mode, and pixel-level image comparison.

**GATE-02 J7 aligned fixture (2026-12-21).**  The earlier 100pt/5pt fixture
had fractional pixel edges and a 72bp offset; poppler/torcular/mupdf differed
only on 1px antialias edges (197/427/41 pixels of 173056).  `pdf-oracle.py`
now uses an origin-shifted 600bp (2500px at 300dpi) page whose rule edges are
multiples of 150bp (exact sp and 625px), with an hrule and two vrules of
distinct widths; the tolerance is unchanged.  All three renderers pass with
0 of 6,250,000 pixels differing.

### 2.3 Package/class prerequisite map

| Package/class | Engine prerequisites |
|---|---|
| amsmath | font dirs, showoutput, math layout/axis/display params, LuaTeX math for TU, XeTeX MATH for unicode-math |
| graphics | image inclusion PNG/JPEG/PDF/SVG, EPS/special driver, XeTeX native images + XDV opcode, UTF-8 filenames |
| tools | kernel/macro behavior, showoutput, error context, file I/O, ltmarks/hooks, multi-run aux |
| hyperref | PDF backend, destinations/links/annotations/outlines/metadata, PDF fonts/subsetting/ToUnicode, XeTeX dvipdfmx path |
| fontspec | OpenType features/scripts/languages, HarfBuzz parity, XeTeX/LuaTeX personality |
| unicode-math | MATH completeness (variants/assemblies/accents/kerns/families), XeTeX/LuaTeX math params |
| babel/polyglossia | UTF-8/inputenc, hyphenation languages, fontspec, bidi/interchartoks/UAX#14, LuaTeX direction |
| microtype | protrusion/expansion A7, pdf* font primitives; LuaTeX fontloader/callbacks |
| beamer/memoir/book/report | class corpus, PDF/links/outlines/images, output routines, marks/floats, XDV/dvipdfmx |

**Matrix gate (2026-12-21).**  The curated docs live in `corpus/packages/`
rather than `corpus/latex2e/` so the existing `latex-corpus.py` glob and
gate are not changed; `tools/package-matrix.py` selects pdftex/xetex/luatex
per doc (`% package-matrix: personalities=...`), locates packages/classes
and transitive inputs via kpsewhich, compares normalized transcripts
(marked `MATRIX-OUTPUT-BEGIN`/`END` regions by default, full log via
`--log-mode full`) and pixels (`tools/svg-pixels.py --reference-pdf`), and
records missing packages/classes, missing reference engines, and missing
rasterisers as visible `SKIP`s.  It supports `--jobs`, `--json PATH`
(`-` for stdout), `--baseline PATH`/`--record` (default
`corpus/packages/baseline.txt`, recorded 2026-12-22 with 31 known failures
for default `--compare both`; visible skips are not ledger entries), and
`--compare both|log|pixels`.  `--record` is shrink-only: it refuses to add
an unlisted failure to a non-empty ledger and preserves unrun entries.
Babel/polyglossia language options resolve their dynamic
`english.ldf`/`babel-english.tex`/locale inputs via kpsewhich so
`babel:pdftex` reaches log parity.  Prelum runs add `--outlines` so the SVG
rasteriser does not depend on embedded WOFF2 fonts, and font discovery adds
Type1/OpenType directories to `texref.tfm_font_dirs`.  Log-only survey
(2026-12-22, all personalities): 8 passed / 23 failed / 3 skipped; default
log+pixel: 0 passed / 31 failed / 3 skipped (reasons in TODO GATE-01).
**Matrix pixel triage (2026-12-22).**  Cross-checking Prelum PDF against the
reference PDF under the same reader (`pdftoppm -r 300
-hide-annotations`) gives zero differing ink pixels for amsmath, babel,
book, report, memoir and hyperref (memoir/hyperref PNGs byte-identical), so
those failures are resvg-vs-PDF-reader hinting and 1/64pt reference glyph
quantization on single-word pages, not layout or font geometry.  `hyperref`
additionally shows the reference PDF's cyan link-border annotation (Prelum
scene ignores `pdf:annot`; SVG cannot draw annotations).  Non-graphicx
article docs use tight Prelum pages against reference A4 because Prelum
formats leave `\pdfpagewidth`/`\pdfpageheight` zero; graphicx/memoir/
hyperref/beamer page sizes match.  `graphics`'s rotated rule was misplaced
left by 120.548bp by the scene/micro-gs `rule_rect`/`text_place` flip-matrix
path for raw `ps:` rotations (fixed in the rotatebox note below), and
`beamer` has genuine vertical class-layout offsets; both are recorded with
measurements in TODO GATE-01.
**Matrix rotatebox fix (2026-12-22).**  `micro_gs::Interpreter::text_place`
now distinguishes three spaces: a page-level raw `ps:` transform (no
`@beginspecial`, e.g. graphicx `rotatebox`) uses the page-relative point and
raw y-down CTM; an `@beginspecial` picture keeps its anchor and flipped
CTM; a PDF content transform keeps its F.M.F conjugation.  This fixes the
120.548bp horizontal error on `graphics.tex`'s rotated rule (SVG matrix now
`[0,-1,1,0,133.768358,134.764622]`, matching the reference ink box) and
rotated text under the same special.  Regression tests in micro-gs and
prelum-scene cover both page-level rotation and `@beginspecial`; clippy,
wasm32 and `check-layers.py` are clean.  The known `graphics:pdftex` pixel
id remains only because 5.00% of its 20x41 ink box is edge antialiasing
against the 0.05% threshold; page-size defaults, beamer layout, hyperref
annotations and xetex/luatex blockers remain as listed in TODO GATE-01.

---

## 3. Goal 1 — PDF output via Torcular reference (M8)

### 3.1 Torcular findings (`typographia/torcular-meta`, MIT OR Apache-2.0)

- Workspace: `crates/` 17 submodules (`torcular-syntax`, `content`,
  `layout`, `display`, `display-svg`, `render`, `write`, `docmodel`,
  `typeset`, `xfa`, `js`, `freetype`, `harfbuzz`, `gpu`, `cli`, `gui`, `web`);
  `vendor/` forks: lopdf, hayro (jpeg2000 only), tiny-skia, image, gif, tiff,
  fax, pdf417, datamatrix.  All MIT/Apache except `freetype`/`harfbuzz`
  C-backed/`unsafe` (avoid in Prelum).
- **`torcular-write` is an editor of existing PDFs, not a from-scratch PDF
  writer:** its API takes `PdfFile` (parsed existing PDF), supports full/
  incremental rewrite, overlays/translation/XFA/annotations/fills; it has no
  public page-tree builder, no Scene/DisplayList input (spec explicitly
  forbids DisplayList as source of truth), no general link/outline/metadata/
  transparency/shading/pattern writer, and `WriteOptions.compress_streams` is
  ignored.  Subsetting helpers are TrueType-only (`FontFile2`), hardcoded
  descriptor metrics, gid `u16`; `create_subset_font_with_glyphs` and
  `to_unicode_cmap` are useful isolated algorithms for M8c, with attribution.
- **Torcular `DisplayList` differs from Prelum `Scene`:** micro-points,
  y-up absolute page coords, per-page no PageBreak, `GlyphRun` lacks glyph ids
  and advances (`display-svg` ignores it), no annotations.  Converting
  `Scene -> DisplayList` is lossy and should not be the architecture.
- **Torcular `render`/CLI is the oracle:** existing release binary at
  `/home/nzinfo/src.typographia/torcular-meta/target/release/torcular`;
  `torcular render ours.pdf 1 --out a.png --dpi 300`; `text`/`layout`/`info`.
  Prelum `tools/svg-pixels.py` has a stale default `TORCULAR` path pointing at
  `src.pdfium/torcular/...` — fix or pass `TORCULAR=...` explicitly.
- **Dependency/licensing risks:** `torcular-write` pulls `torcular-content`
  (skrifa/rustybuzz/encoding/crypto/x509/images), `torcular-syntax` (lopdf with
  encryption/flate/brotli/etc.), network `ureq` non-wasm; torcular-meta
  submodules are dirty and local HEADs differ from published git pins;
  `torcular-typeset` pins older Prelum `prelum-box`/`prelum-par` commits
  (version skew risk).  No AGPL/GPL linked; no AGPL conflict; keep NOTICE
  attribution for adapted permissive code; do not copy Torcular bundled OFL/
  Adobe data.

### 3.2 Prelum `prelum-pdf` design (reuse-first, updated 2026-12-21)

**User directive:** reuse existing same-organization projects as much as
possible instead of rebuilding PDF infrastructure in Prelum.

Reuse map:
- `torcular-syntax` (facade over `typographia/lopdf` fork, cached rev
  `32d00380...`) for `Document`/`Object`/`Dictionary`/`Stream`, page tree,
  xref and full serialization (`SaveOptions`); replace the private
  `prelum-pdf/src/object.rs` serializer.
- `typographia/image` fork (or public `torcular-content` image decoders) for
  raster decoding where it supports the format; keep raw JPEG passthrough.
- Later M8b/M8c: reuse public `torcular-content`/`torcular-write` APIs for
  annotations, links, outlines, font subsetting/ToUnicode and image XObjects;
  if a needed helper is private, add/request a public API in the Torcular
  crate rather than copying it. Do not add heavy/non-wasm transitive deps to
  the default build (keep optional/feature-gated where needed).
- Keep `prelum-pdf` as the thin `Scene -> PDF` adapter, coordinate/font
  authority and `Fonts` seam (prelum-font*/prelum-type1). Torcular remains the
  independent oracle (`torcular render`, `layout`, `text`). Do not route
  through `DisplayList` (lossy) or link C-backed `torcular-freetype`/
  `torcular-harfbuzz`.

- New crate `prelum-pdf` behind CLI `--features pdf`, entry
  `prelum_pdf::write(scene: &Scene, fonts: &dyn Fonts, out: &mut dyn Write)
  -> Result<Report, Error>`; deterministic object order/metadata; no own
  xref/object serializer once `torcular-syntax` is wired.
- Font authority stays in `prelum-font*`/`prelum-type1`: `Fonts` trait gives
  width/encoding/code-space (`Tex` vs `GlyphId`)/program bytes/outlines and
  embeddability.  TFM metrics determine widths, never Torcular/skrifa hmtx.
- Geometry: convert sp → PDF bp once (`sp * 72 / (72.27 * 65536)`), top-left
  y-down scene to PDF y-up with one page flip `1 0 0 -1 0 H`; never flip
  per group.  Share Prelum `bp()` conventions/rounding (docs/E4).
- Scene mapping: `Rect`, `Path` (fill/stroke/dash/join/cap/miter/opacity/
  blend/mask), `Text` (font/encoding/widths/TJ matrix), `Image` (encoded bytes
  + mime → DCTDecode/Flate/JBIG/etc. + SMask), `Clip`, `Mask` (`/SMask
  /Luminosity` form-space `/BBox`), `Group` (Form XObject `/Group
  /Transparency`), `Shading` (`/Shading` Linear/Radial incl. affine),
  `Tiling` (pattern matrix), `PageBreak`.  `Op::Path` shading/tiling embedding
  and `Op::Mask` shapes are the known traps; preserve order/semantics.
- Deterministic `/ID` (or omitted), `/Info` producer, fixed/omitted dates,
  stable object ordering; double-run byte compare; compression optional
  (pure-Rust deflate) behind option.
- New scene opcode for destinations/links/annotations/outlines (ARCH-TODO
  §10, docs/08 G4) — add `Op::Link`/annotation metadata in `prelum-scene`
  first, then writers including SVG `<a>` for free.
- Stages:
  - **M8a geometry (PDF-01):** object/page tree/content stream; Rect/Path/
    Clip/Image/Shading/Tiling/PageBreak; text via Type1 outlines; `-T pdf`;
    gate `qpdf --check`, `torcular render` vs SVG 0.05% tolerance, multi-page,
    determinism.
  - **M8b fonts/transparency (PDF-02):** Type1 whole `/FontFile` + encoding
    differences + `/Widths`, TJ advance pinning; ExtGState alpha/blend; Form/
    Group `/Group`; Mask `/SMask`; shading/tiling; metadata.  Gate text
    chapters 0.05%, `pdftotext` content, transparency blocks.
  - **M8c rest (PDF-03/04/05):** Type1 subsetting, OpenType/CFF Type0
    `/Identity-H` + `/FontFile3` + `/ToUnicode` (adapt Torcular helpers with
    NOTICE), links/outlines/metadata, annotations, Flate/version controls,
    `\pdf*` 117 primitives wired, images/graphics primitives and image corpus.

### 3.3 PDF verification

```sh
cargo build --release -p prelum-cli --features pdf
cargo run -p prelum-cli --features pdf -- article.tex -T pdf -o /tmp/a.pdf
qpdf --check /tmp/a.pdf
pdftotext /tmp/a.pdf -
pdffonts /tmp/a.pdf
TORCULAR=/home/nzinfo/src.typographia/torcular-meta/target/release/torcular \
  target/release/torcular render /tmp/a.pdf 1 --out /tmp/a.png --dpi 300
python3 tools/svg-pixels.py ...   # after updating TORCULAR default
```

---

## 4. Goal 2 — Incremental architecture design (clean-room)

### 4.1 Clean-room protocol for PhiTeX (`/home/nzinfo/src.typographia/PhiTeX`)

- License boundary: PhiTeX is **AGPL-3.0-only**.  Prelum is MIT OR Apache-2.0.
  No PhiTeX source code, identifiers, tables, fixtures or generated data may
  be copied, linked or vendored.  All implementation must be independently
  written from concepts, interface requirements and TeX specifications.
- References consulted (document IDs only for process record): `AGENTS.md`
  architecture/rules; `docs/spec-layers.md`, `spec-edit-reruns.md`,
  `spec-edit-tail.md`, `spec-runstate.md`, `spec-persisted-graph.md`,
  `note-persisted-graph.md`, `spec-page-chain.md`, `spec-settle.md`,
  `spec-guard-reads.md`, `spec-redesign.md`, `spec-continuations.md`,
  `spec-deferred-reads.md`, `note-sequential-region.md`, `docs/ci.md`, plus
  crate headers/README summaries.  Do not copy text/code; record any specific
  numeric measurement borrowed in PLAN only as a target/inspiration, not code.
- Subagents implementing any `INC-*` task must not open PhiTeX source files for
  implementation; only `PLAN.md` summaries may be used by implementation
  agents.  Research agents may read reference docs and return concept notes.

### 4.2 Concepts retained (clean-room abstractions)

1. **Layers with explicit purity boundaries:** tokenize → expand (effectful
   serial state chain) → break paragraphs (pure, memoised) → break pages (one
   loop over reduced vertical profiles/items) → finish pages (effectful output
   routine with predicted/give-back state) → write/link (pure per-page records)
   → rounds (outer fixpoint over written files).
2. **Stable source units + edit splice:** text split into units with stable
   identities and opaque positions; edit yields removed/new unit splice; common
   prefix/suffix narrows re-analysis; comment-only edits hash equal; no stored
   line/byte offsets in cached records.
3. **Reduced vertical profile (`VProf`) + items (`pitems`):** page builder
   reads only height/depth/glue/kern/penalty/mark/insert/whatsit positions;
   paragraph line breaking is an independent pure child producing lines.
4. **Page records:** each page's layout output + font/glyph usage + source
   anchors + writer contributions; writers are pure over page records; page
   numbering/object numbering by prefix sums or deterministic fold; unchanged
   pages reused.
5. **Equal-value cutoff / product diff:** recompute a region only if an input
   read value differs; if its output/state delta equals previous, downstream
   keys still match and stop waking; no-op writes create no dependencies.
6. **Read tracking with coarse-to-fine validation:** values are keyed by what
   was actually read, not whole tables (avoid whole-`pdf:state`/whole-page
   coarse keys — measured dominant waste in PhiTeX census: writer-state 64%,
   page-state-so-far 21% of rerun causes).
7. **Rounds as fixed point:** files written and read back are accumulators/
   reports; per-pass output digest convergence; tools (BibTeX/MakeIndex/biber)
   are pure transforms over these reports; round 1 guesses from previous build.
8. **Persistence:** persist content-addressed results/format snapshots, not
   the whole mutable engine graph initially.  If ever added, key includes
   engine source/hash, encoding/format/schema, distribution identity, output
   options, `SOURCE_DATE_EPOCH`, main file/path; not thread count; load falls
   back cold on corruption.
9. **Measurement/gates:** cold vs warm equality after every scripted edit;
   determinism across schedules if parallelism; counters (runs, reruns,
   hits, page/layout calls); adversarial/corruption fallback tests.
10. **Deferred/page-dependent reads as future refinement:** symbols for page
    numbers/counters and per-key `.aux` readback only if profiling shows
    whole-file/round invalidation matters; not MVP.

### 4.3 Three-tier architecture

- **Tier 1 — pure layout memoisation (MVP):** interpreter still runs and
  updates `Eqtb`; digest-keyed pure functions skip hyphenation, font
  metrics/shaping, paragraph line breaking (`prelum-par`), math layout, pure
  page breaking, scene lowering and writers.  Cache key is exact digest of
  explicit inputs.  Must build wasm32, no globals, bounded cache/store host.
- **Tier 2 — region transaction cache:** closed region boundary = paragraph
  end at base group depth, no open conditional/macro input/aftergroup pending,
  main vertical list base level; otherwise extend/pull or mark opaque.  Record
  input digest, all Eqtb/state reads with value fingerprints, base-level state
  delta, output (nodes/profiles/writes/diagnostics).  Validate cached entry
  against current reads; execute on mismatch; compare output/delta and cutoff
  if equal.  `--verify-regions` cold/warm differential test is mandatory before
  enabling by default.  Hidden reads (internal caches) must be disabled or
  folded into the footprint; `Eqtb` access audits required.
- **Tier 3 — full incremental def-use graph / cross-process region persistence:**
  only if Tier 2 measurements show coarse state invalidation still misses too
  much.  Single-threaded deterministic design first; no PhiTeX lock-free
  scheduler/cells port unless explicitly re-decided.

### 4.4 What NOT to port from PhiTeX

- Full merged-less def-use engine (segments/cells/per-segment locks, reader
  fitting, relocation/claims/park/resume/placements, learned shapes, rope
  folds over segments) — thread-oriented, years of subtle invariants;
  unnecessary for single-threaded Prelum + optional rayon on independent
  paragraphs.
- Speculation window/frontier holds/first-read waits/deal blocks/quiet-point
  heuristics — multi-thread scheduling machinery; single-thread determinism is
  trivial.
- Persisted whole engine graph (25–100 MB records with value-id stability) —
  tightly coupled and risky; persist content-addressed assets instead.
- Relative counter/derived-name/symbol forcing rules, group cuts, page-layer
  conflict system, native output-routine spec tables, incremental floats/
  global page algorithms, trace-cache-beside-interpreter without validation.
- Page finisher prediction/parallel finishing.

### 4.5 Incremental crate/API plan

| Layer | Crate | Responsibility |
|---|---|---|
| S0 session | new `prelum-session`/`prelum-build` | files/options/providers/cache/rounds/edit entry; `compile`, `patch`, dirty pages |
| L0 source | `prelum-input` + new `prelum-source` | `UnitId`, opaque `Pos`, edit splice, hashes, paragraph splitter/chunks |
| L1 expand | `prelum-expand` | sequential interpreter; checkpoint/digest/read observer; region transaction API |
| L2 layout | `prelum-par`, `prelum-math`, `prelum-box`, `prelum-shape`, `prelum-hyphen` | pure digest-keyed kernels |
| L2b page break | new `prelum-page` (extract) | vertical profile reduction, pure page-builder loop, page records |
| L3 finish/lower | `prelum-expand` + `prelum-scene` | effectful output routine; pure lowering with stable op IDs |
| L4 writers | `prelum-svg`, `prelum-dvi`, later `prelum-pdf` | pure per-page writers, content-addressed font subsets |
| L5 rounds | `prelum-build` + tools | `document_state(aux_digest)` fixed point, pure BibTeX/MakeIndex transforms |
| cache | new `prelum-cache` (or module) | digest type, memo/cache trait, bounded memory, host persistent store, wasm-safe |

### 4.6 Incremental phased plan

| Phase | Tasks | Verification gate |
|---|---|---|
| 0 harness | INC-01 edit-replay/warm-cold runner; output hashes; counters | warm/cold bytes identical; baseline recorded |
| 1 source | INC-02 units/splice/slicing/chunks | cold outputs unchanged; unit tests |
| 2 pure layout | INC-03 digest-keyed kernels, font/metrics caches | warm==cold corpus; cache-off==cold; wasm32 |
| 3 page | INC-04 VProf + pure page break + records | DVI/SVG parity; `\pdfsavepos` same; unit equivalence |
| 4 scene patch | INC-05 stable ids, diff/patch, per-page writer cache | diff+apply reconstructs; empty patch⇒bytes equal; double-render cmp |
| 5 rounds | INC-06 document-state fixed point | pass counts ≤ baseline; warm adds no pass |
| 6 Tier 2 | INC-07 region transaction cache + `--verify-regions` | full corpus + edit sweeps cold==warm; corruption fallback; overhead bound |
| 7 persist | INC-08 content-addressed store | cross-process reuse; key invalidation; corruption fallback |
| 8 measurement-only refinements | per-key `.aux`, finisher cache, SyncTeX anchors, symbols | each with own differential gate |

---

## 5. Goal 3 — LuaTeX / LuaLaTeX with built-in Rust Lua

**Binding requirement:** LuaLaTeX mode must use the repository's Rust Lua
implementation (`prelum-lua` + `vendor/piccolo`, optional `lua` feature); no
system/external Lua subprocess or second backend (ARCH-TODO §16).

- Build: `cargo build -p prelum-cli --features lua`.
- Invocation: `./target/debug/prelum --personality luatex --lua ...`.
  `--lua` is required for `\directlua`; LuaTeX format build:
  `--personality luatex --lua -ini ...`.
- Current facts: `Personality::LuaTeX` exists (format byte 2), UTF-8,
  pdfTeX∪LuaTeX primitive mask, `\outputmode`; `prelum-lua` supports
  `tex.print/sprint/write/toks/setbox/getbox`, `texio`, `io` read sandbox,
  `os` record/replay, `require` roots, `string.gsub` etc; `\directlua` works.
- Missing: 147 primitives grouped: direction (`textdir`, `pagedir`, `mathdir`,
  `bodydir`, `pardir`, `boxdir`, `linedir`, `endlocalcontrol`), math params
  (`mathstyle`, `cramped*`, modes/families/penalties), hyphenation
  (`pre/posthyphenchar`, `automatichyphen*`, `hjcode`, ghosts), glyph/ligature
  control, token lists (`toksapp/pre`, `e`/`x`, `scanxtokens`, `begincsname`,
  `lastnamedcs`, `csstring`, `ifcondition`, suppress errors), box/page
  geometry, attributes/Lua hooks/resources (`attribute`, `attributedef`,
  `latelua`, `luadef`, `luafunction`, `saveboxresource` etc.), backend/feedback,
  discretionaries.  Lua side lacks `node`/`token`/`pdf` libraries, callbacks
  (`pre_linebreak_filter`, `hpack_filter`), resources/fontloader/FFI, nodes
  mirror (`node.new`/`copy_list`/`write`), `tex.shipout`, LuaTeX PDF output.
- `tools/latex-testfiles.py` needs `luatex` engine mapping and a per-format
  build; `tools/luatex-tests.py` runs `luaimage.tex` with
  `--personality luatex --lua`; `tools/lua-replay.py` is the determinism gate;
  `config-TU` and `required/latex-lab` are future targets.
- Implementation workstream W6 owns `crates/prelum-lua`, `vendor/piccolo`,
  Lua hooks/primitives in coordination with W3; keep `spec/lua.allium`
  contracts/tests green (recorded reports, no eqtb contact, machine read
  replay, wasm-clean).

---

## 6. Goal 1 — Memory/performance detailed findings and plan

### 6.1 Hot spots measured/identified

1. **TFM deep clone per word:** `prelum-expand/src/interp/lig.rs:26` clones
   `FontMetrics`, cloning all `Tfm` vectors
   (`prelum-font-tfm/src/lib.rs:147-170`); `Tfm::at` clones table
   (`:527-531`).  Major cause of 74% `Vec`-growth heap profile.
2. **`micro-gs` deep clones/cross-page reparse:** `lookup` returns cloned
   `Value` (`micro-gs/src/lib.rs:1921-1931`); `Value::Proc(Vec<Value>)`/
   `Name(String)` deep-cloned per call (`:1796-1825`); prologue parsed/joined
   each page (`scene/src/lib.rs:602-700`); env check `PRELUM_TRACE_PS` on every
   name (`micro-gs:1812`), `MS_DEBUG` checks.
3. **Expander allocations:** `Expander::call` clones `param_text`/`body` and
   allocates `out` (`expand.rs:1976-1999`); `push_back` allocates `vec![token]`
   (`:1715-1734`); `Lexer::push_level` new `TokenLevel`
   (`prelum-input/src/lexer.rs:319-360`); `scan_arguments` nested Vecs
   (`:2277-2590`); interner stores names twice (`token.rs:122-133`).
4. **Paragraph copies:** `with_parfillskip`/`hyphenate_words`/`build_lines`
   copy node lists multiple times (`prelum-par/lib.rs:513-522,1161-1245,
   1747-1815`); per-word scratch vectors (`:1344-1437`); per-break `dead Vec`
   + `retain` (`:765-937`).
5. **SVG/WOFF2 allocation/non-determinism:** `write_page` builds `all_ops`
   even in Text mode (`prelum-svg/lib.rs:368`); `codes()` scans all ops per
   font (`:205-223,302-314`); glyph dedup linear `Vec::contains` (`:516-565`);
   per-op `format!`/String (`:612-1455`); WOFF2 subset recomputed per
   page/font; Brotli quality 11 hardcoded (`prelum-woff2/woff2.rs:82-91`,
   ~70% text-doc CPU); `gradient_id`/`pattern_id` process-static `AtomicU32`
   (`prelum-svg/lib.rs:964-967,1009-1012`) breaks determinism/multi-instance.
6. **Fixed baseline Eqtb:** 32,768-entry vectors allocated at construction
   (`eqtb.rs:1745,2106-2320`) — several MB per Interpreter; `Save::Box` inline
   `Option<Node>` bloats every save entry; `supersede` scans save vector;
   group close allocates `undos`/`events` (`:3364-3389`).
7. **Large enums:** `Node` inline HList/VList/Word/Ligature
   (`prelum-box/lib.rs:621,745-812,1542,1684`); `Op::Path` inline
   `Option<Shading>`/`Option<Tiling>` (`prelum-scene:129-420`); `Level`/`Group`
   math payloads.
8. **Fonts/outlines:** `OtfFont::glyph_info` computes bounds via outline
   parse each call (`prelum-font-otf/metrics.rs:83-138`); cmap lookup scans
   subtables (`lib.rs:250-254`); `rustybuzz::Face` created per word
   (`prelum-shape/lib.rs:34-74`); Type1 charstring decoded per outline call;
   `Library::get` linear scan; CLI rereads font files each `\font`.
9. **Lua:** `Lua::with_roots` recursively indexes every file in all TeX Live
   input roots (`prelum-lua/native.rs:384-414`); `\directlua` snapshots/formats
   all 32,768 token registers each call (`expand.rs:1898-1910`); chunks
   recompiled each time (`native.rs:734-762`); double clones in
   `LuaHook::prime`.
10. **Host/determinism issues:** `chrono::Local` in `pdf_date`
    (`expand.rs:142-143`), `SystemTime::now` seed/time (`:4348`), Lua
    `Instant`/`SystemTime`; tokens log accumulates every token (`interp.rs:772,
    2693`); `push_group` unconditionally formats debug before env check
    (`interp.rs:3114`).

### 6.2 Measurement plan

- `tools/bench.py` JSON: case, median/min/max wall seconds, `ru_maxrss`,
  output sizes, counters.  Cases: 1,200-paragraph `doc.tex` (`-T dvi`/`-T svg`),
  `\input expl3-code`, `library-decorations/076`, one Lua `gd-*`,
  `article.tex`, one pgf block.
- Deterministic counters: expansion (steps/tokens/macro calls/back inputs/
  levels), eqtb (assigns/save pushes/pops/scans/max depths/macros), layout
  (paragraph nodes in/out, lines, hyphen words/points, nodes cloned), fonts
  (TFM/OTF parses/clones, shaped words, outline parses, glyph lookups),
  scene/writer (ops, bytes, glyph defs, WOFF2 subsets/bytes), Lua (chunks,
  heap `State::total_memory`, indexed paths).
- `size_of` assertions for `Node`, `Op`, `Save`, `Token`, `Spanned`, `Level`,
  `Font`, `Tfm`; peak RSS via `/usr/bin/time -v`/`wait4` in bench; update
  `tools/profile.sh` to release profile (`--release` + frame pointers +
  debuginfo) before benchmarking.
- Budgets (calibrate baseline B0 first; gate counters and relative limits):
  `doc.tex` DVI ≤0.8 s, SVG ≤2.5 s, RSS ≤35–40 MB; `expl3-code` ≤80 MB/≤0.35 s;
  `library-decorations/076` ≤2.0 s and ≤~2× reference; wasm32 check + size
  non-increasing; paragraph-fuzz mismatch not worse than 2/100.

### 6.3 PERF-04 gate tooling fixes (2026-12-22)

`tools/pgf-corpus.py` now has `display_only(opts)` for `code only`,
`multipage` and `execute code=false`; `setup code, multipage` is still
processed by the setup branch.  Regenerating bounded `library-rdf` gives
`2 documents, 22 skipped` (`015.tex`, `025.tex`; `026.tex` raw SVG listing is
gone) and `tools/pgf-vectors.py` passes `2/2` with worst 0.02 sp after
rebuilding `target/latex.fmt`.

`tools/svg-pixels.py` gained an explicit `--reader-ink-slack` (default 16 px,
`READER_INK_SLACK`) for second-reader `--reference-dvi`/`--reference-pdf`
comparisons: the reader ink box ignores pixels within the 8/255 pixel slack
(near-white fringes/254 backgrounds), edges may differ within the reader
slack (same slack for the moved-box check), and a visible
`[reader ink-box delta Npx <= slack 16px]` note is printed.  Primary
SVG-vs-SVG comparisons keep exact boxes/`ink_slack=1`; out-of-slack reader
boxes still fail before pixel comparison, and tolerances are unchanged
(`svg-pixels.py` 0.05%, `pgf-pixels.py` 1.5%).  `pgf-pixels.py` passes the
reader slack explicitly to DVI/PDF/spread calls.  Bounded `library-shadings/
009` now passes as a second reader (`pdflatex` PDF in poppler agrees at
0.21042%; direct poppler/mupdf/torcular readings 0.21042/0.20406/0.20756%,
poppler-vs-mupdf spread 0.09131%; dvips+gs remains rejected at a 97px ink-box
delta).  New tests: `test_pgf_corpus.py` (3), `test_pgf_pixels.py` (3),
extended `test_svg_pixels.py` (11); targeted 17 and full tools 250 tests
pass; `py_compile` and `check-layers.py` clean.  Full 2355-block sweep and
the remaining Lua/reference-disagreement cases are still open.

---

## 7. Parallel workstreams and subagent rules

Ownership matrix (also in `TODO.md`):

| Stream | Tasks | Owned files/areas | Coordination |
|---|---|---|---|
| W1 harness/tools | P0-H1/H2/H3, GATE-01/02 | `tools/latex-testfiles.py`, `tools/texref.py`, `tools/tests/*`, `tools/latex-corpus.py`, new matrix scripts, ledgers | ledger edits serialized through W8; no engine edits |
| W2 typography/word | P0-W1 typography fixes, LATEX-05 | `prelum-font-tfm/src/word.rs`, `prelum-box`, `prelum-par`, `prelum-hyphen` | Node::Ligature/Word API changes coordinate with W3/W4 |
| W3 expansion/interpreter | LATEX-01/02/03/04/06 | `prelum-expand/src/{eqtb,expand,interp,show,diag}.rs`, `interp/*`, `prelum-format` | serialize edits to `eqtb.rs`/`interp.rs`; one owner at a time |
| W4 math/fonts/XeTeX | XETEX-01, math/font/cache parts | `prelum-math`, `prelum-font-otf`, `prelum-shape`, `prelum-woff2`, math in `interp/math.rs` | coordinate math.rs with W3 |
| W5 PDF/output/images | PDF-01..05 | new `prelum-pdf`, `prelum-scene` link op, `prelum-type1`/fonts embedding, CLI output, image paths | `\pdf*` primitives in `prelum-expand` coordinate with W3 |
| W6 LuaTeX/Rust Lua | LUA-01 | `prelum-lua`, `vendor/piccolo`, Lua hooks/primitives, CLI feature wiring | use built-in Lua only; coordinate format build with W1 |
| W7 performance/incremental | PERF-01..12, INC-01..08 | profiling/bench tools, cache/session crates, pure layout/page extraction, scene diff | shared engine hooks coordinate with W3/W4; no parallel cache/runtime globals |
| W8 integration/verification | ledgers/locks, conflict resolution, final gates | shared baselines, `TODO.md`/`ARCH-TODO.md`/`PLAN.md` updates | sole owner of shared file/ledger commits |

Subagent protocol:

1. Research agents are read-only; implementation agents edit only assigned
   files.  No agent edits another stream's files or shared ledgers without W8.
2. Every task handoff reports: task ID, files changed, commands run/results,
   gate status, remaining risks/blocks.
3. Shared files: `prelum-expand/src/{eqtb,expand,interp,show}.rs`,
   `prelum-format/src/*`, `prelum-box/src/lib.rs`, `prelum-scene/src/lib.rs`,
   `prelum-cli/src/main.rs`, baselines/locks — serialize changes or stage
   patches reviewed by W8.
4. Clean-room: implementation agents must not read/copy PhiTeX source; use only
   PLAN summaries + TeX web/spec references.  Lua: only `prelum-lua`/piccolo.
5. A task is complete only with its gate output green or ledger shrink
   verified and `TODO.md` checkbox updated.

---

## 8. Verification matrix / definition of done

```sh
cargo test --workspace --release --no-fail-fast
cargo test --release -p prelum-cli --features lua --test article --test plain
python3 tools/gates.py --strict                 # skipped prerequisites fail
python3 tools/check-primitives.py
python3 tools/trip.py && python3 tools/etrip.py
python3 tools/latex-testfiles.py ...            # per-cluster subset; full nightly
python3 -m unittest discover -s tools/tests -p 'test_*.py'
python3 tools/paragraph-fuzz.py 5 100
cargo check --locked --target wasm32-unknown-unknown -p prelum-input ...  # PERF-05
TORCULAR=/home/nzinfo/src.typographia/torcular-meta/target/release/torcular \
  python3 tools/svg-pixels.py ...               # PDF pixel oracle after PDF-01
```

A task is done when: its checkbox in `TODO.md` is updated with evidence; the
relevant gate/ledger passes; no existing parity gate regresses; wasm/no-unsafe
constraints hold when engine code changed; architecture decisions changed are
recorded in `ARCH-TODO.md`; and PLAN.md notes deviations from the planned
steps.

---

## 9. PERF-05 binary and dependency size measurements (2026-12-21)

Isolated working-tree snapshot, x86_64 Linux, rustc/cargo 1.99.1,
`cargo build --release --locked -p prelum-cli --features lua`; sizes are
bytes, times are wall seconds from cold or rebuilt release profiles:

| Release setting | Bytes | Delta | Cold/build time |
|---|---:|---:|---:|
| default | 8,082,344 | baseline | 55.3 s (235 s user) |
| `STRIP=symbols` | 6,409,544 | -20.7% | 67.7 s |
| `CODEGEN_UNITS=1` | 6,799,064 | -15.9% | 46.6 s |
| `LTO=thin` | 8,107,096 | +0.3% | 51.6 s |
| `CODEGEN_UNITS=1` + `STRIP=symbols` | 5,916,728 | -26.8% | 55.1 s (193 s user) |
| `LTO=thin` + `CODEGEN_UNITS=1` + `STRIP=symbols` | 6,001,584 | -25.7% | 63.8 s |

Dependency count (`cargo metadata --format-version 1 --locked --all-features`)
is 169 packages: 24 workspace + 145 external; the CLI `--features lua` tree
has 73 package identities (72 names).  `tools/sizes.py` reports the release
CLI, per-crate wasm32 rlib sizes (hardlinked copies deduplicated by inode),
and these dependency counts deterministically (`--json`).  CI builds the
release CLI and runs `tools/sizes.py --check`: deterministic dependency-count
growth can fail; missing wasm rlibs are visible skips, and the machine/active
edit dependent CLI binary size is not in the baseline.  Keep root
`[profile.release]` unchanged so release profiling (`tools/profile.sh` with
debuginfo/frame pointers) and backtraces retain symbols; a tuned distribution
build uses
`CARGO_PROFILE_RELEASE_CODEGEN_UNITS=1 CARGO_PROFILE_RELEASE_STRIP=symbols cargo build --release --locked -p prelum-cli --features lua`.
Thin LTO alone or combined is a size/build-cost loss on this graph.  Follow-up:
`tools/sizes-baseline.json` pins 7 deduplicated release wasm32 rlibs
(2,983,662 B) and 169 dependency packages; `tools/sizes.py --check` enforces
the default 5% growth budget with visible SKIPs for missing artifacts, while
the release CLI binary stays outside the deterministic baseline (pinning is
still open).
