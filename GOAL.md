# GOAL — Prelum program goals

This file is the top-level goal framework for the Prelum program.  The four
planning documents work together:

| File | Role |
|---|---|
| `GOAL.md` (this file) | Why the program exists and the three goals every task serves |
| `ARCH-TODO.md` | Architecture-level decisions/TODOs; a decision binds later work |
| `TODO.md` | Concrete, checkable tasks; progress is updated in place |
| `PLAN.md` | Task-specific research findings, design details, steps, workstreams |

The normative product specification remains `prelum-meta/docs/` (`00-goal.md`
through `16-compatibility-todo.md`); this file frames the current program and
does not replace the acceptance contract in `docs/02-acceptance.md`.

## One-sentence goal

Execute real LaTeX (and therefore real TikZ), emit SVG and DVI/XDV today and
PDF through a native writer, with an engine that is embeddable, deterministic,
incremental, memory-lean and aligned with the TeX/LaTeX ecosystem.

## Hard constraints (apply to every goal)

- **License:** Prelum is MIT OR Apache-2.0.  Adapted permissive code (Torcular,
  Papilot, etc.) keeps attribution; AGPL reference material (PhiTeX) is used
  only as a clean-room behavioural/architectural reference — no code, identifiers
  or data copied into Prelum.
- **Determinism:** bytes in, bytes out; same input and options produce the same
  output bytes; independent of clock, locale, environment, hash-map order and
  process state; repeated calls in one process are byte-identical.
- **Portability:** engine crates build for `wasm32-unknown-unknown` with no C
  toolchain and no threads; no `unsafe`; no globals; multiple engine instances
  may coexist in one process.
- **Engine/host split:** the deterministic core never touches the filesystem,
  clock, locale or environment; those facts arrive through provider traits or
  recorded values (`FileSource`/`FontSource`/`FileSink`/Lua replay).
- **Parity gates are the referee:** DVI/plain/article byte gates, SVG
  structural/pixel gates, transcript gates and shrinking ledgers in `tools/`;
  no test expectation is weakened to make a change pass.
- **No ad-hoc fixes:** a fix serving one document is a symptom of a missing
  decision; record the decision in `ARCH-TODO.md` and the gate in `TODO.md`.

## Goal 1 — Optimize memory footprint and processing performance

**Outcome.** Typical documents run within a small factor of the reference TeX
engines in wall time and memory, with regression budgets enforced by
deterministic counters and a bench harness; the engine stays comfortably
usable in wasm and in an editor session.

**Sub-goals / workstreams (IDs `PERF-*` in `TODO.md`):**

1. Measurement first: release profiling, deterministic counters, `size_of`
   assertions, peak-RSS tracking, wasm size tracking, baseline JSON.
2. Remove free overhead and hidden copies: TFM deep clone per word, paragraph
   list/node clones, global static SVG IDs, unconditional trace/env work,
   per-run token capture, release profile/LTO tuning.
3. Structural memory reductions: boxed large enum variants, compact Eqtb
   register storage, save-stack allocation removal, font/shaping/outline
   caches scoped per run/host.
4. Writer and Lua costs: streaming SVG/WOFF2 with subset caches and compression
   tuning; lazy Lua root indexing, compiled chunk cache, bounded state.
5. Platform: wasm32 check + size budget in CI; optional `rayon` paragraph
   layout only after pure paragraph extraction and only when measurement asks.

**Measured target examples (calibrated in `PLAN.md`):**

- 1,200-paragraph `doc.tex`: `-T dvi` release ≤ 0.8 s, `-T svg` ≤ 2.5 s,
  peak RSS ≤ 35–40 MB (from documented 1.2 s / 6.7 s / 52 MB).
- `\input expl3-code`: ≤ 80 MB / ≤ 0.35 s (no regression, target ~60 MB).
- `library-decorations/076`: ≤ 2.0 s and within ~2× the reference engine.
- wasm32 engine check green; binary size non-increasing without an explicit
  measured trade-off.

## Goal 2 — Incremental compilation architecture

**Outcome.** Editing one paragraph of a long document recomputes work
proportional to the edit, not the document, while every incremental result is
byte-identical to a cold build.  The architecture is content-addressed and
layered rather than a patch on one-shot CLI execution.

**Sub-goals / workstreams (IDs `INC-*` in `TODO.md`):**

1. **Build orchestration / session layer:** source snapshots, content-addressed
   keys, build store, pass/fixed-point driver for `.aux`/`.toc`/`.bbl`,
   chapter/partial builds from a seed, clean fallback, warm/cold equivalence.
2. **Source slicing:** stable unit IDs and opaque positions, edit splice,
   paragraph splitter, content-defined cuts/chunks; no stored line numbers in
   records.
3. **Tier 1 pure-layout memoisation:** digest-keyed pure kernels — hyphenation,
   font metrics/shaping, paragraph line breaking, math layout, vertical profile
   and pure page breaking, page lowering, writers, font subsets — cached with
   comemo-style content-addressed keys (or an internal equivalent).
4. **Tier 2 region transaction cache:** closed paragraph-region execution with
   read-set recording, state delta/checkpoint, validation and equal-value
   cutoff; requires a `--verify-regions` cold-vs-warm differential mode.  This
   is the safe single-threaded analogue of clean-room PhiTeX ideas, not a port
   of PhiTeX's def-use graph.
5. **Delivery:** stable `Op` identity, serializable `Scene::diff`/`Patch`,
   per-page scene/writer cache, empty patch ⇒ identical bytes; optional
   content-addressed persistent store (host-provided, corruption falls back to
   cold).
6. **Verification:** J13 edit-replay gate; scripted edit histories equal cold
   output; cache-key/hidden-dependency tests (macros, catcodes, fonts, maps,
   time/random/Lua reads, engine version); wasm-clean.

**Explicit non-goals initially:** incremental floats/page-finishing/global
algorithms (re-run the algorithm, reuse measurements); whole-graph engine
persistence; lock-free def-use cells/scheduler.  Revisit only on measurement.

## Goal 3 — Align TeX / LaTeX ecosystem features and behaviour

**Outcome.** Prelum is a credible implementation for real LaTeX documents
across pdfLaTeX, XeLaTeX and LuaLaTeX paths: primitives, transcripts,
formats, packages, classes and outputs match the reference engines, measured
by shrinking ledgers.

**Sub-goals / workstreams (IDs `LATEX-*`, `PDF-*`, `XETEX-*`, `LUA-*`,
`GATE-*` in `TODO.md`):**

1. **Stabilise the baseline:** fix the 8 workspace test failures and e-Trip
   ligature divergence; refresh reviewable webmap locks; preserve baseline
   ledger line endings.
2. **LaTeX2e testfiles harness and burn-down:** per-personality formats
   (pdfTeX/etex, XeTeX, later LuaTeX); full l3build transcript normalization;
   generic TFM/font discovery; run and shrink the 1671-entry ledger
   (`tools/latex-testfiles.baseline`) cluster by cluster.
3. **Core engine parity:** `\tracingoutput`/`\showoutput` shipout box dumps,
   `\showstream` and newer LaTeX3/web2c primitives (with checker coverage),
   e-TeX multi-class marks, math/paragraph gaps (`\looseness`, `\parshape`
   line classes, artificial demerits), diagnostics/error context, file I/O.
4. **PDF output (M8):** `prelum-pdf` adapter over `prelum-scene` that reuses
   existing `typographia` projects wherever possible — `torcular-syntax`/
   `typographia/lopdf` for the object model/xref/serialization, `typographia`
   image/font/annotation helpers and future `torcular-content`/
   `torcular-write` public APIs for subsetting/ToUnicode/links/outlines.
   Keep only Scene→PDF geometry mapping, Prelum font authority and the `Fonts`
   seam local; deterministic metadata/IDs, transparency/shadings, `\pdf*`
   primitives, `-T pdf`; Torcular remains the independent pixel/text oracle.
5. **XeTeX completeness:** interchartoks/UAX #14, bidi, font features/MATH,
   native images, XDV/dvipdfmx parity, shaping parity; unlock the XeTeX
   testfile ledger once formats are per-personality.
6. **LuaTeX path via built-in Rust Lua:** `prelum-lua`/piccolo is the only Lua
   implementation used by lualatex mode (`--personality luatex --lua`,
   `--features lua`); implement node/token/pdf/callback surfaces and the
   missing LuaTeX primitive groups needed by LaTeX TU configs and tests.
7. **Ecosystem matrix:** packages/classes (amsmath, graphics, hyperref,
   fontspec, unicode-math, babel/polyglossia, microtype, book/report/beamer/
   memoir), log/transcript parity, opt-in LaTeX bundles (firstaid, latex-lab,
   cyrillic), image corpus, PDF/SyncTeX oracles.

## Current baseline snapshot (2026-12-21, tip `0c95832` + latest submodules)

- Workspace tests: 1896 passed / 8 failed; e-Trip gate fails at line 94
  (ligature annotation mismatch); trip complaint agreement 72/197 (floor 72).
- Primitives: tex.web 322/322, e-TeX 72/72, pdfTeX 429/546, XeTeX 494/494,
  LuaTeX 26/173.
- Formats/byte gates: `latex.ltx` format builds reproducibly (791,469 bytes;
  byte parity skipped due to reference version); plain corpus 7/7; LaTeX
  corpus 6/6; article 2/2 and plain 4/4 DVI parity tests pass.
- `latex-testfiles`: 114/1785 pass, 1671 known failures in the ledger; all
  818 XeTeX cases fail from a single-format personality bug in the harness.
- PDF output absent (`-T svg/dvi/xdv`); no incremental cache/memo/diff in code.
- Reference suite gates: pdftex-tests 1 pass/3 known/4 skip; xetex-tests
  1 pass/3 known; luatex-tests 0 pass/1 known.

## Progress snapshot (2026-12-22)

Verified slices since the baseline snapshot (see `TODO.md` for exact gates and
remaining items):

- **P0 / harness:** P0-W1/H1/H2/H3 closed (webmap locks reviewed/blessed;
  per-personality formats; l3build normalization; generic TFM discovery);
  LATEX-01/02/03 closed (`\tracingoutput`, `\showstream` + LaTeX3/web2c
  primitives with `.ch` checker, multi-class marks).  Trip frontier regression
  observed during active W3 edits is tracked for recheck.
- **Goal 1:** PERF-03 (shared TFM tables + per-size `ScaledMetrics`), PERF-07,
  PERF-09, PERF-10, PERF-11 closed; PERF-04 sweep 321/321 vector and
  320/321 pixel (+1 renderer disagreement skip) with residual Path/Saved
  clones tracked; PERF-05 measured release size/dependencies; PERF-12
  optional rayon parallel paragraph batching (5.83x on 1024 paragraphs,
  engine wiring pending); `tools/bench.py` has `--baseline`/`--timing`.
- **Goal 2:** INC-01/02/05 closed; deterministic `Memo`, `DocumentState`,
  `ContentStore`/`MemoryStore`, structured `KeyBuilder` foundations added /
  unit-tested; Tier-1 kernel wiring and persistent host store remain.
- **Goal 3:** `prelum-pdf` M8a/b/c (Torcular/lopdf reuse, Type1/OpenType
  embedding, Type1/CFF/TrueType subsetting, links/outlines via WriteOptions,
  compression/version; pixel gates); XeTeX font/shape/Type1 + OpenType MATH
  bridge + XDV classic-TFM parity (rules/text 0 pixel difference); built-in
  LuaTeX library surface (`prelum-lua`); corpus/gate tooling for package,
  opt-in bundle, and microtype matrices; GATE-02 j9/j10/j13/j14 subsets pass.
  LATEX-04/05 residuals, PDF-04/05, LuaTeX primitives, and full corpus
  burn-down remain open.

## Progress snapshot (2026-12-22, later integration)

- **P0 restored:** the trip frontier regression (57 < 72) came from a zero
  paragraph line offset while wiring `\looseness`; the breaker now starts at
  `prev_graf + 1` (tex.web:17272), with a continued-line regression test, and
  `tools/trip.py` is back to 72/197 agreeing complaints. Webmap citation locks
  were re-blessed and pass.
- **LATEX:** LATEX-04 hook/ltcmd/lttemplates diagnostics landed (transcripts
  `config-ltcmd` 26/10, `config-lthooks` 63/36, `config-lthooks2` 12/16,
  `config-lttemplates` 8/1; `github-0424` passes). LATEX-07 e-Trip transcript
  parity is in progress past line 116.
- **PDF:** write options wired through the CLI (`--pdf-compress`,
  `--pdf-version`, `--pdf-title/author/subject/keywords/creator/language`);
  metadata/outline text strings outside printable ASCII use UTF-16BE BOM
  hex. J7 PDF/SVG oracle passes at 0/6,250,000 pixels under poppler, mupdf
  and torcular using a pixel-aligned rule fixture (tolerance unchanged).
- **Math:** OpenType MATH fractions, overbar/underbar, radical degree and
  operator limits consume the Metrics MATH bridge; 310 scoped tests pass.
- **Incremental/Perf:** INC-08 gained native `FileStore` (content-addressed)
  and `KeyedStore` (KeyBuilder-derived keys) CLI adapters with corruption
  fallback, atomic writes, deterministic prune and cross-instance tests;
  PERF-01 has a committed calibrated `tools/bench-baseline.json`; PERF-05 has
  `tools/sizes-baseline.json` (`--check` passes); PERF-02 writer determinism
  audit added double-render tests (expand-owned leftovers tracked).
- **Tooling:** `tools/gates.py` uses `sys.executable` and supports `--help`
  and `--only` subsets; J9 lua replay/corpus and J10 XDV parity pass; package
  matrix and shaping baselines recorded; P0-W2 closed (baseline shrunk
  1671→1580, final webmap bless, strict harness+layers subset passes).
  PDF/SVG parity matrix over multipage/paths/clip/opacity/blend/shading/images/
  Type1/XeTeX-OTF fixtures passes under poppler/mupdf/torcular (only a known
  tiling-pattern rasterizer edge ink-box difference remains, thresholds
  unchanged). Lua `os.date`/repeated machine reads now record/replay
  deterministically; paragraph-fuzz seeds 5–16 mismatches dropped 35→10 after
  fixing discretionary penalty clamping in `prelum-par` (remaining 10 are
  expand/box kern-subtype and null-discretionary); raw PNG/JPEG `psfile=`
  and top-level `epsfile=` now place images in micro-gs/scene; CLI
  `--fixed-point N` loops report files through `DocumentState`/`DocumentMemo`
  with pass-count diagnostics. PERF-04 full sweep completed over 96 chapters
  (2355/2355 blocks): vector 2210 pass/145 fail (144 Lua graphdrawing,
  library-rdf/026), pixel 2208 pass/1 fail (library-shadings/009)/146 skip.
  LATEX-07 advanced e-Trip to normalized line 610 after kern subtype/showbox
  work; tools/etrip.py now applies e-Trip widths and memory-stat filtering.
  Lua graphdrawing triage fixed package.config/math.atan2/ipairs+pairs
  three-value returns (143/144 blocks clean with temporary outputmode); full
  pgf corpus extraction/pixel gate fixes make library-rdf/026 and
  library-shadings/009 pass (tools 250 tests, strict harness+layers green).

## Definition of program progress

Every task has an ID in `TODO.md`, a gate/command in `PLAN.md`, and an owner
workstream.  A task is done only when its gate is green (or its ledger entry
is removed) and any architecture decision it changes is recorded in
`ARCH-TODO.md`.  Progress updates modify the checkboxes in `TODO.md` and add a
short note in `PLAN.md` when an implementation detail changes the plan.
