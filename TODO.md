# TODO — the gap to a TeX/LaTeX family run

Measured against the pinned references in `refs/` (`engines/texlive-source`,
`macros/latex2e`, `macros/pgf`) with `tools/check-primitives.py`,
`tools/pgf-vectors.py` and the transcript/spec gates.

Formatting: `- [x]` done or closed by a decision in `ARCH-TODO.md` (the line
says which); `- [ ]` open.  A work item names the gate that proves it, because
a gap without a gate is not yet a gap (ARCH-TODO §6, §9).

---

# Program TODO (2026-12) — three goals

Canonical framing: `GOAL.md`.  Architecture decisions: `ARCH-TODO.md` §13–§18.
Detailed findings, designs and commands: `PLAN.md`.  Checkboxes here are the
live work queue; detailed historical ledgers remain below this section.

Baseline measured 2026-12-21 (tip `0c95832` + latest submodules):
`cargo test --workspace --release` = **1896 passed / 8 failed**;
primitives tex 322/322, eTeX 72/72, pdfTeX 429/546, XeTeX 494/494, LuaTeX
26/173; `latex-testfiles` = **114 pass / 1671 known failures of 1785** (all
818 XeTeX cases fail from one harness format bug); `etrip.py` fails line 94;
trip agreement 72/197; plain 7/7, LaTeX corpus 6/6; no PDF output; no
incremental cache/diff code yet.

**Current status (2026-12-30, measured):** all reference ledgers are
empty and the third-wave LuaLaTeX/XeTeX `config-TU` slice is **green**:
base `config-TU` **38 passed / 0 known** (LuaTeX and XeTeX) together with
default `latex-testfiles` **1785 passed / 0 known**, `xetex-tests` 4 / 0,
`pdftex-tests` 4 / 0 (4 visible fixture skips), `luatex-tests` 1 / 0.
The third wave closed the remaining `config-TU` gaps: OpenType `name:`
family/style resolution and colour/`szss`/nominal-character/ligature
hyphenation semantics, LuaTeX `math_kern`/italic-correction subtypes,
`\pdfdest` whatsit descriptors, XeTeX native-glyph metric zone snapping
and dash-break word splitting, and transcript normalization of raw control
bytes.  Primitives: tex 322/322, eTeX 72/72, pdfTeX 546/546, XeTeX 494/494,
LuaTeX 173/173 (all reference command names implemented; semantic caveats in
LUA-01 status).  `prelum-expand`/`input`/`par`/`font-tfm`/`pdf`/`svg`, CLI
with `--features lua,pdf`, tools unit tests (279), obligations (1387/1387,
all 82 specs clean against the ledger), clippy and wasm checks are green.
Both reference transcript suites are **green**: `trip.py` reaches
`EndOfInput` with **88** complaints agreeing with `trip.log` (floor 88),
and `etrip.py` reports **3833 transcript lines match** `etrip.log`.
Every gate command is green (harness 279, layers 0 problems, plain corpus
7/7, latex-format reproducible, latex-corpus 6/6, lua-replay, primitives
0 known gaps, refspec, pdftex/xetex/luatex-tests, specs).  Workspace release
tests are **2641 passed / 0 failed**.
Opt-in bundles:
`required/cyrillic` **2 passed / 0 known** with an empty ledger and
`required/firstaid` **51 passed / 15 known** (ledger 52 -> 15); the full
`required/latex-lab` matrix still reports **255** new failures (was 283).  The GATE-03 focused log
matrix is **7 passed / 0 failed / 3 environment skips** (`microtype`,
`protrusion`, `graphics`, `hyperref`, with every LuaTeX case skipped for
the reference `lualatex`'s missing `luaotfload`).  `package-matrix
--compare log --lua` is
**22 passed / 0 failed / 12 environment skips** with its ledger empty: all
LuaTeX cases skip because the installed reference `lualatex` lacks
`luaotfload` and falls back to OT1, which cannot be compared with Prelum's
now working luaotfload TU output.  `unicode-math:xetex` matches the
reference log after XeTeX OpenType font-name feature parsing (`+ssty`)
and GSUB alternate substitution at style layout, and multi-caret `^^^^XXXX`
input reduction is implemented for Unicode personalities.  MATH constant 54
goes through XeTeX's `D2Fix` (`-364379`, verified against `xelatex`'s
`\fontdimen 64`), and shaping glyph offsets are derived from XeTeX's
quantized absolute glyph locations after the running pen instead of
quantizing each offset alone, eliminating one-sp drift.  The e-Trip round
restored web2c `log_openout` tracing (configurable, off in the e-Trip
harness), fixed show/error context line termination, and exposed
`\ignoreprimitiveerror` on XeTeX/LuaTeX.  The historical status blocks
below keep their measured counts; this paragraph is the current scoreboard.

## P0 — Stabilise the baseline and unlock measurement

- [x] **P0-W1 — Fix workspace regressions and e-Trip ligature mismatch.**
  Fix chained-ligature state loss in `prelum-font-tfm/src/word.rs` (affects
  `ligature.rs`, `showbox.rs`, `prelum-par/tests/hyphen.rs`, `etrip` line 94);
  fix negative `round_xn_over_d` in `prelum-expand/src/interp.rs`; triage
  `trip_dumps_at_line_92`, `io.rs` wrap, `xetex_math_font` fraction values;
  refresh `prelum-webmap` locks only after review.  Gate:
  `cargo test --workspace --release --no-fail-fast`, `python3 tools/etrip.py`,
  `python3 tools/trip.py`, `cargo test -p prelum-cli --features lua --test
  article --test plain`.
  *Status 2026-12-21:* workspace **1911 passed / 0 failed** after webmap lock
  review/bless; `trip.py` passes; e-Trip line 94 ligature mismatch fixed and
  the gate now proceeds to line 116 (normal/explicit kern subtype printing is
  the next broader e-Trip parity gap, tracked under `LATEX-07`).
  *Note 2026-12-22 (resolved):* the 57 < 72 frontier regression during active
  W3/LATEX-04 edits was caused by `\looseness` wiring passing a zero line
  offset: TeX starts `line_break` at `cur_line := prev_graf + 1`
  (tex.web:17272), so the trip paragraph resumed after a display used the
  wrong `\parshape` line and broke into two lines instead of one.  The
  paragraph breaker now accepts `start_line` (`break_*_from` APIs), expand
  passes `prev_graf + 1`, a regression test covers continued line numbers,
  and `tools/trip.py` is back to **72 complaints agree (floor 72)**.
- [x] **P0-W2 — Re-baseline ledgers/locks mechanically, preserving CRLF.**
  `tools/latex-testfiles.baseline` and webmap lock round-trip tests; never
  `--record` blindly over the ledger.  Gate: `tools/gates.py --strict` subset
  plus `tools/tests/test_texref.py`.
  *Status 2026-12-21:* `write_ledger` preserves existing header comments and
  line endings (CRLF/LF/CR); rewriting the real baseline is byte-identical;
  `--record` is now shrink-only: it removes passed entries, keeps unrun
  entries, and refuses to add a new failure (explicit seed only for an
  empty/missing ledger); CRLF/header/round-trip tests added (82 tools tests
  pass).  Webmap lock sorted/stable round-trip test added and citation lock
  re-blessed for marks/par/PDF citations (`tex.lock` +41, `pdftex.lock` +1).
  *Status 2026-12-22 (follow-up):* after LATEX-04/math/par edits settled,
  `PRELUM_BLESS=1 cargo test --release -p prelum-webmap --test webmap
  every_citation` re-blessed the citation locks (incremental diff since last
  note: `tex.lock` +11 lines, `xetex.lock` +5, `pdftex.lock` +1) and the normal
  test passes; `tools/gates.py` now invokes the running Python
  (`sys.executable`) and supports `--help` / `--only` subsets (3 tests);
  `python3 tools/gates.py --strict --only harness,layers` passes (harness 215
  tests + layers 0 problems).  Follow-up baseline shrink via bounded
  `--record` removed 91 passed entries (1671 -> 1580; ltcmd 25, lthooks 47,
  lthooks2 10, lttemplates 8, github-0424 1) with CRLF/header bytes and unrun
  entries preserved.  Item closed.
  *Status 2026-12-22 (baseline shrink):* shrank
  `tools/latex-testfiles.baseline` mechanically with per-config shrink-only
  `--record` (`--no-build-format --jobs 8 --timeout 15`, release CLI
  `target/release/prelum` not rebuilt): removed **91** passing entries,
  1671 -> 1580 entries, 0 added, and 0 non-target/unrun entries lost
  (byte diff is exactly 91 deletions; CRLF/header bytes preserved).  Removals:
  config-ltcmd 25, config-lthooks 46 + `lthooks-012` individually at
  `--timeout 90` (~60s speed test, 47 total), config-lthooks2 10,
  config-lttemplates 8, build:github-0424:pdftex 1.  Remaining target-config
  ledger entries: 64 (ltcmd 10, lthooks 36 including `filehook-001`, which
  still times out at 15s with no log, lthooks2 16, lttemplates 1,
  github-0424:xetex 1).  `python3 -W error -m py_compile
  tools/latex-testfiles.py` OK; full tools unittest 215 tests OK;
  `tools/check-layers.py` 0 problems.  Remaining: run the full `--strict`
  subset and investigate `filehook-001`.
- [x] **P0-H1 — Build per-personality LaTeX formats in the testfiles harness.**
  `tools/latex-testfiles.py` builds/selects `latex.fmt` for pdfTeX/etex and a
  separately built XeTeX format (`--personality xetex -ini latex.ltx`);
  later LuaTeX (`--personality luatex --lua`).  Unlocks all **818 XeTeX**
  cases.  Gate: `python3 tools/latex-testfiles.py --bundle base --config build
  --file github-0081 --jobs 1` gets a real transcript diff, not a personality
  error.
  *Status 2026-12-21:* implemented (`FORMAT_STEMS`, personality-byte header
  check, freshness, per-personality builds; XeTeX format built at
  `target/latex-testfiles/latex-xetex.fmt`); github-0081 XeTeX now writes a
  real log and reaches transcript comparison.
- [x] **P0-H2 — Complete l3build normalization in `tools/texref.py`.**
  OMIT/TIMO blocks; `l.N ` → `l. ...`; `line ...` dots; `> \boxN`, register
  allocation `\countN`/`\skipN`/`\toksN`/`\writeN`; `.fd` trace; path/trace
  normalization; wrapped-line joining; dates/versions.  Partial port would
  pass **112/824** existing non-XeTeX failure logs immediately.  Gate:
  `python3 -m unittest discover -s tools/tests -p 'test_*.py'` + spot runs
  `build:github-0081/0186`, `config-lthooks:lthooks-001`,
  `amsmath:build:github-0734`.
  *Status 2026-12-21:* implemented and unit-tested (57 tests); cached-log
  check 114 -> 242 passing with 0 regressions; lthooks-001 now passes.
  Residual engine trace spacing (`github-0022c`) is not normalization.
- [x] **P0-H3 — Generic TFM font discovery in test/corpus harnesses.**
  Include AMS `cmextra`/`symbols` (cmex7/cmmib7/cmbsy7/msam*/msbm*) and
  LM/EC TFM directories, preferably via `kpsewhich`/generic root scan instead
  of hand-listing.  Releases **56/824** logs blocked by missing fonts.  Gate:
  `python3 tools/latex-testfiles.py --no-build-format --bundle
  required/amsmath --config build --file amsldoc-1 --jobs 1` reaches the
  expected transcript; rerun `tlb-binom-01`.
  *Status 2026-12-21:* generic TFM-root scan added in `texref.tfm_font_dirs`
  (shared by latex-testfiles/latex-corpus); `amsldoc-1` no longer reports
  `cmex7` not loadable (remaining diff is box-width/show-output engine work).

## Goal 1 — Memory and performance (`PERF-*`)

- [ ] **PERF-01 — Benchmark + deterministic stats harness.**
  Add `tools/bench.py` (median wall time, peak RSS, output sizes, wasm size),
  release-mode profiling in `tools/profile.sh`, counters/stats surface in the
  engine/CLI (steps, macro calls, back inputs, save work, paragraph nodes
  cloned, TFM/glyph/outline parses, scene/SVG bytes, Lua memory), and
  `size_of` tests.  Cases: 1,200-paragraph `doc.tex` (`-T dvi`/`-T svg`),
  `\input expl3-code`, `library-decorations/076`, one Lua `gd-*`,
  `article.tex`.  Gate: committed baseline JSON + no regression >5%.
  *Status 2026-12-22:* `tools/bench.py` has schema-1 baseline loading/validation
  (`tools/bench-baseline.json`), engine metadata (hash `ca93260d…254b14`,
  7,218,872 bytes, `prelum 0.0.1`, CLI path/features caveat), `--timing` counters
  (steps/save/groups/assigns/scanned) and regression checks: `output_bytes`,
  `output_sha256` and counters exact; noisy `seconds.median`/`rss_kb` use
  per-metric tolerances (CLI `--tolerance`, `--seconds-tolerance`,
  `--rss-tolerance`, else baseline `tolerances`/`tolerance`, default 5%).
  Committed calibrated baseline (`--runs 5 --timing`, release CLI
  `target/release/prelum`, existing binary not rebuilt; host load ~34):
  generated-dvi 0.0337s/10,944kB RSS/85,308B, generated-svg
  0.2471s/21,692kB/9,330,039B, article-dvi 0.3573s/59,820kB/164B; deterministic
  SHA-256 `34300776…`/`dfa8c8d7…`/`b07471b3…`; counters steps=729/10234,
  assigns=6/32877, save=0, groups=0, scanned=0/925. Explicit baseline
  tolerances: `seconds.median` 0.35 (shared-host 5-run median spread reached
  ~44%), `rss_kb` 0.10; top-level default 0.05 documented in JSON.
  Verification: `python3 tools/bench.py --baseline tools/bench-baseline.json`
  exit 0 with no regressions (3 repeated default 5-run runs + `--timing`
  counters run exit 0); `py_compile` OK; full
  `python3 -m unittest discover -s tools/tests -p 'test_*.py'` 213 tests OK
  (17 in `test_bench.py`); `tools/check-layers.py` 0 layer problems.
  Remaining: extend counters beyond the expander timing line (macro calls,
  back inputs, paragraph nodes cloned, TFM/glyph/outline parses, scene/SVG
  bytes, Lua memory — expand-owned), cover remaining planned cases
  (`expl3-code`, `library-decorations/076`, Lua `gd-*`), and host timing is
  noisy under shared load.
- [x] **PERF-02 — Determinism/hot-path cleanup.**
  Replace static `AtomicU32` gradient/pattern ids in `prelum-svg` with
  per-writer ids; cache trace/debug env flags at construction; gate
  `format!("{group:?}")` in `push_group`; merge duplicate `absorb` checks;
  make `Interpreter::tokens` capture opt-in; remove/record host clock use
  (`chrono::Local`, `SystemTime::now`, `Instant`) per ARCH-TODO §4/§17.
  Gate: two renders in one process byte-identical (`cmp`), existing gates.
  *Status 2026-12-22 (partial trace/hot-path cleanup):* cached
  `PRELUM_TRACE_SCAN`/`PRELUM_TRACE_EXPANSION`/`PRELUM_TRACE_GROUPS`/
  `PRELUM_TIMING` behind `OnceLock` flags; scan diagnostics test the
  `scan_trace` field instead of re-reading the environment; group trace only
  formats `Group` debug text when group tracing is enabled; removed duplicate
  `trace_files()` immediately before `absorb()` (which already flushes).
  Verified: `prelum-expand` unit 7 + interp 112 + latex02 21 + tracing 23,
  clippy `-D warnings` for expand/format. Remaining: `Interpreter::tokens`
  capture opt-in, host clock use, and any further hot-path cleanup.
  *Status 2026-12-22 (token capture opt-in):* `Interpreter` now has a
  `capture_tokens: bool` defaulting to false; `tokens()` is empty until
  callers invoke `capture_tokens()`. Token tests in 14 suites opt in through
  their helpers; new `token_capture_is_opt_in` proves both states. The full
  `prelum-expand` release suite passes (all targets). Remaining: host clock
  use (`SystemTime::now`/`Instant`/`chrono::Local` audit/record) and any
  further hot-path cleanup.
  *Status 2026-12-22 (host-clock audit):* `pdf_date` now formats file times
  in explicit UTC (`+00'00'`), and `prelum-expand` drops chrono's `clock`
  feature so no local-time/C-clock API is compiled in; the timer base is a
  lazy `Option<Instant>` created only on `\pdfresettimer`/first
  `\pdfelapsedtime` read (fresh engine reads 0), and the `run()` timing mark
  is only created when `PRELUM_TIMING` is on, so normal runs create no
  `Instant`. Remaining host clock read: the lazy default seed for
  `\pdfuniformdeviate`/`\pdfsetrandomseed` when a document never sets a seed
  (an explicit primitive request; Lua clock reads are already recorded).
  Verified: `etex_files` 10 tests, clippy `-D warnings`, locked wasm32 check.
  *Status 2026-12-22 (final cleanup):* the default random table now seeds
  with zero when first used instead of reading the host clock (a host can
  still pick a stream through `\pdfsetrandomseed`; explicit-seed pdfTeX
  vectors are unchanged), and `unseeded_random_state_is_deterministic`
  checks repeatability plus the zero seed. No `AtomicU32` ids, clock reads
  in normal expansion/layout, or per-token env reads remain in the engine;
  pre-existing byte-identical repeat-render/digest tests gate determinism.
  Verified: `etex_files` 11 tests, `prelum-expand` full release suite,
  clippy `-D warnings`, locked wasm32 check; PERF-02 complete.
- [x] **PERF-03 — Remove TFM deep clone per word.**
  Share TFM metrics (`Arc<Tfm>`/shared header + size/letterspace overlay) in
  `prelum-font-tfm`/`prelum-expand`; stop cloning `FontMetrics` in
  `interp/lig.rs` and `Tfm::at`.  Target: `tfm_clones` ~0, `doc.tex` heap peak
  52 MB → ≤35–40 MB, DVI 1.2 s → ≤0.8 s (release-calibrated).  Gate: DVI byte
  tests, `\ifx` font tests, format version bump + format tests.
  *Status 2026-12-21:* `Tfm` now holds immutable tables in `Arc<Tables>` with
  `size`/`width_delta` overlays; `at`/`scaled`/`letterspaced(no_lig=false)`
  share tables, `no_lig` copies only on write; unit tests assert pointer
  sharing and original immutability; tfm/font/math/expand fonts+letterspace+
  ligature suites pass and wasm check passes.  Release bench:
  generated-dvi 0.048s median / 10.7MB RSS; article-dvi 0.255s / 69MB RSS.
  Gate evidence: expand fonts(39)/letterspace(4)/ligature(16)/interp(112),
  format(25), tfm/font/math suites pass; release generated-dvi RSS 10.3MB;
  serialized format shape is unchanged so no version bump was needed.
  Follow-up: per-size `ScaledMetrics` (width/height/depth/italic/kern/params)
  cached in `Tfm` (Arc-shared clones; `at` builds once) removes store_scaled
  from char_info/kern/param hot reads; tfm/font/expand font suites pass,
  clippy+wasm clean.
- [ ] **PERF-04 — Stop `micro-gs` deep clones and prologue reparse.**
  Shared/borrowed PostScript values (Rc/arena/interned names), cache parsed
  prologue programs by content, avoid per-page join/reparse; keep vector/pixel
  gates green.  Target: TikZ/multi-page `micro-gs` time/heap reduction;
  `ps_proc_clones` ≈ 0.
  *Status 2026-12-21:* `Value::Proc`/`Array` are `Rc<Vec<Value>>`, `Name`/
  `Str` and dictionary keys are `Rc<str>` interned in a bounded per-
  `Interpreter` table (4096 entries/256 KiB; parser emits `LiteralName`
  instead of text-prefixing every `/name`); dictionary aliasing/`put`/`def`/
  `restore` and immutable array/string semantics preserved by tests.  Parsed
  `feed`/`pdf_tiling` programs cached per interpreter (64 entries/512 KiB);
  prologues cached in a 4-entry/4 MiB table so the joined driver prologue
  and the fixed page preamble both survive page replay (the old one-slot
  cache alternated and missed); `State` shading/tiling/sampled/blend are
  shared, dead `clip_path` clone removed, `tiling_of` no longer clones the
  whole pattern dictionary.  `micro-gs` 42 tests + doc and `prelum-scene`
  24 tests pass; wasm check and `check-layers.py` (0 problems) pass.
  Gates: vector `base-patterns` 4/4 and `base-shadings` 14/14; pixel
  `base-patterns` 4/4 and `base-shadings` 14/14.  Bench (pre-PERF-04 HEAD
  → now): 64-page replay allocs 609,858→34,162 (-94.4%), bytes
  49.78→8.49 MB (-82.9%), ~68→~14 ms; 768 unique specials allocs
  31,715→7,722 (-75.7%), bytes 2.00→1.32 MB (-34.0%).  Remaining: full
  2355-block vector+pixel sweep not run (only those two chapters); no
  `ps_proc_clones` counter (structural: all `Value` clones are `Rc`/Copy);
  public `Path` still owns `Shading`/`Tiling` copied at paint and `Saved`
  path segments still clone.
  *Status 2026-12-22 (verification):* Using the existing release CLI (active
  agents rebuilt `target/release/prelum` during the run; the gate rebuilt
  `target/latex.fmt` as needed) ran a 321-block, 14-chapter subset in four
  shards covering all micro-gs-relevant chapters plus paths/points/
  transforms/nodes/scopes/pgfkeys: `base-shadings` 14, `base-transparency`
  12, `base-patterns` 4, `library-patterns` 8, `library-shadows` 14,
  `tikz-transparency` 35, `tutorial` 47, `base-paths` 26, `base-nodes` 12,
  `base-points` 23, `base-transformations` 38, `base-scopes` 19, `pgfkeys`
  39, `tutorial-nodes` 30.  Vector gate: 321/321 pass, 0 fail, 0 skip,
  worst 0.06 sp, 10m21s wall.  Pixel gate: 320/321 pass, 0 fail, 1 skip
  (`library-patterns/001`: reference readers disagree by 4.80% >
  1.5% tolerance, so the gate's own reference-disagreement rule skips it),
  17m01s wall.  No micro-gs regression found.  Two CLI renders each of
  `base-patterns/001` and `base-shadings/016` were byte-identical (SHA-256
  prefix 7cfef51b1f42de7b / d8d1664a7ffc6efd, same engine hash); in-process
  page determinism is covered by the micro-gs test.  Re-ran `cargo test
  --release -p micro-gs` (42 pass + doc), `cargo test --release -p
  prelum-scene` (24 pass), wasm32 check, `check-layers.py` (0 problems).
  Remaining gaps: the full 2355-block sweep was not completed (under shared
  load vectors measured ~5.5 s/block single-shard, implying ~1.2 h for 2355
  with four shards and ~2 h for the pixel pass at observed rate); no
  `ps_proc_clones` counter (all `Value` clones are structurally `Rc`/Copy);
  public `Path` still copies owned `Shading`/`Tiling` at paint and `Saved`
  path segments still clone.  Item remains open for the full gate.
  *Status 2026-12-22 (residual clones):* `Interpreter.segments` and
  `Saved.segments` are now shared `Rc<Vec<Segment>>` buffers with explicit
  copy-on-write helpers (`clear_segments`, `push_segment`, `take_segments`);
  `gsave`/`grestore`, `begin_transform`/`end_transform`, `@beginspecial`/
  `@endspecial` snapshots and tiling PaintProc path save/restore share
  storage until a path mutation copies it, while the public `Path` keeps its
  owned `Vec<Segment>`.  Added four focused tests (nested `gsave`/restore/
  `newpath` sharing and copy-on-write, paint consuming a shared path without
  touching the snapshot, `setcolor` restoring the current path around a
  tiling PaintProc, transform snapshots) — `micro-gs` 46 tests + doc pass,
  `prelum-scene` 24 pass, wasm32 check and `check-layers.py` (0 problems)
  pass; rebuilt CLI passes vector `base-patterns` 4/4 and pixel
  `base-patterns` 4/4.  Focused snapshot bench (300× 200-segment path, 8
  nested gsave/grestore): gsave-only 2,436→36 allocs, 13.51 MB→71.9 KB;
  gsave+mutate 2,705→905 allocs, 16.80 MB→5.05 MB (time ~9.5–11.2 ms both,
  noisy under shared load).  Existing replay fixture: multi 34,162→34,227
  allocs (+0.19%), 8,488,596→8,491,068 bytes (+0.03%); unique
  7,722→7,787 allocs, 1,317,608→1,320,080 bytes (one Rc per page snapshot
  clear, no long-path gsave in that fixture).  Remaining: full 2355-block
  sweep still unrun; no `ps_proc_clones` counter; public `Path` still owns
  `Vec<Segment>`/`Shading`/`Tiling` and copies them at the sink/paint
  boundary (API constraint), and form placement still clones stored paths.
  Item stays open.
  *Status 2026-12-22 (full 2355 sweep):* Copied the release CLI (lua+pdf) to
  `/tmp/deveco/prelum-sweep` (SHA-256 `83236260...fba468693`) and ran a
  private tool/root copy (`/tmp/deveco/perf04/`) so mid-run rebuilds could
  not mix engines; private `latex.fmt` built in 43.9 s.  Sweep completed:
  96/96 chapters and 2355/2355 blocks attempted in both vector and pixel
  passes (0 blocks left unrun).  8 shards over all 96 chapters: vector first
  pass 2210/2355 pass, 145 fail, 0 skip (wall 2183 s); Lua second pass over
  all 6 classified chapters (199 blocks, 320 s) gave 55 pass / 144 fail /
  0 skip, so none of the 144 failures cleared and final vector = 2210 pass /
  145 fail / 0 skip.  Pixel over all 2355: 2208 pass, 1 fail, 146 skip
  (1536 s):
  145 `SKIP (no drawing)` from the failed vector blocks plus the known
  `library-patterns/001` reference-disagreement skip (4.80% > 1.5%).  Vector
  failures: 144 `NEEDS (lua)` graphdrawing blocks in `tikz-graphs` 112,
  `gd-usage-tikz` 13, `main-body` 7, `gd-overview` 5, `gd-usage-pgf` 5,
  `gd-algorithm-layer` 2, all `! Missing number, treated as zero` (logs
  also show `Lua error: runtime error: operator error: could not index into
  a nil value`; same with real refs paths), plus `library-rdf/026 FAIL
  (corpus) ! You can't use macro parameter character #' in horizontal...`
  (pdflatex/lualatex also fail).  Pixel failure: `library-shadings/009`
  (Mandelbrot sampled shading) — all readers fail ink box: our ink
  1321x4720 vs poppler 1316x4710 / mupdf 1321x4814 / gs 1320x4815; 300 dpi
  ink top y=567 vs reference 519 (48 px ≈11.52 bp lower), left 619 vs 620,
  right/bottom equal; not the known renderer-disagreement skip.  Exact
  block lists/per-chapter JSON: `/tmp/deveco/perf04/vector-summary.json`,
  `pixel-summary.json`, logs/work beside it.  `check-layers.py` 0 problems;
  no repo crates/tools modified.  Checkbox stays `[ ]`: full gate fails on
  the 145 vector blocks and `library-shadings/009`, beyond the known
  `library-patterns/001` skip.
  *Status 2026-12-22 (failure triage):* Inspected the two non-Lua failures
  from `/tmp/deveco/perf04`; neither is a micro-gs/scene/svg bug and no
  crate/tool edits were made.  `library-shadings/009` (Mandelbrot function
  shading) is a pixel-gate false positive: dvisvgm's reference draws only
  the folio (`009.ref.svg` 809 B, 14x27 px) so `svg-pixels.py` returns
  SKIP 43; pgf-pixels then asks dvips+gs and pdflatex's PDF in
  poppler/mupdf/torcular, all of which draw the shading, but
  `svg-pixels.py` aborts at its ink-box precheck (`ink_slack=1`) before
  comparing pixels: at 600 dpi ours `1239,1135..2560,5855` (1321x4720),
  poppler 1316x4710, torcular 1321x4710, mupdf 1321x4814, gs 1320x4815
  (near-white gradient edges; mupdf also paints 254 background).  With the
  bbox check bypassed and the gate's 8/255 slack, differing pixels over the
  bbox are 13,117 (0.21037%) vs poppler, 12,939 (0.20752%) vs torcular,
  12,721 (0.20402%) vs mupdf, 77,337 (1.24035%) vs dvips+gs, and
  poppler-vs-mupdf spread 5,655 (0.09123%); all are <= pgf-pixels' 1.5%
  second-reader tolerance, so the expected verdict is PASS (second reader,
  e.g. printed page agrees 1.24035%), not FAIL.  `svg-pixels.py` printing
  no percentage on the bbox early exit makes pgf-pixels log "could not
  judge it" and fail the `spread=None` path.  The SVG embeds pgf's 101x101
  sample grid (`pgfsamplesx/y=101`, `dx/dy=1`, 100 bp patch) as a 101x101
  PNG over the 113.4 pt box clipped to 56.69 pt; dark-pixel counts match
  readers (ours 28,727; poppler 28,262; mupdf 28,405; torcular 28,365).
  `library-rdf/026` is a corpus/tool extraction defect: the manual block
  `\begin{codeexample}[multipage]` at
  `refs/macros/pgf/doc/generic/pgf/pgfmanual-en-library-rdf.tex:913` is a
  raw-SVG display listing; `multipage` sets `\code@executefalse`
  (`pgfmanual-en-macros.tex:1621`), but `tools/pgf-corpus.py` only skips
  `code only` (line 405), so line 115 of the extracted file puts
  `<g about="#pgf3"...>` in horizontal mode where `#` is a macro parameter
  char.  Engine, pdflatex and lualatex all fail identically (rc=1,
  `! You can't use 'macro parameter character #' in horizontal mode`,
  l.115), matching the `.corpus-fail` "none" verdict; expected
  classification is corpus/tool issue (skip `multipage` non-setup blocks
  or regenerate the corpus), not expand.  Verification:
  `cargo test --release -p micro-gs -p prelum-scene -p prelum-svg` =
  micro-gs 54+doc 1, scene 6+3+10+26=45, svg 1+3+4+1+5+18=32 all pass;
  `cargo clippy --release -p micro-gs -p prelum-scene -p prelum-svg
  --all-targets --no-deps -- -D warnings` clean; `cargo check --locked
  --target wasm32-unknown-unknown -p micro-gs -p prelum-scene -p prelum-svg`
  clean; `tools/check-layers.py` 0 problems.  No crate edits/tests added
  because no clear rendering bug; remaining gaps: pixel-gate false positive
  and corpus extractor remain unfixed (tools out of scope), so checkbox
  stays `[ ]`.
  *Status 2026-12-22 (tool fixes):* `tools/pgf-corpus.py` gained
  `display_only(opts)` recognizing `code only`, `multipage` and
  `execute code=false` as non-executing blocks (after the `setup code` branch,
  so `setup code, multipage` still accumulates definitions).  Regenerated
  bounded `library-rdf` in `/tmp/pgf-corpus-fixed`:
  `2 documents, 22 skipped` (was 3/21 with `026.tex`); files are `015.tex`
  and `025.tex`, no raw `<g about="#pgf3"...>` block and no `#` horizontal
  error.  `python3 tools/pgf-vectors.py /tmp/pgf-corpus-fixed --chapter
  library-rdf --work /tmp/pgf-vectors-fixed` rebuilt `target/latex.fmt`
  (binary was newer) and reported `2/2 pass, 0 fail, 0 skipped, worst 0.02
  sp`.  `tools/svg-pixels.py` gained an explicit `--reader-ink-slack`
  (default 16 px; `READER_INK_SLACK`) for `--reference-dvi`/`--reference-pdf`:
  reader ink boxes ignore pixels within the 8/255 pixel slack (so 254
  backgrounds/near-white fringes are not ink), allow edge disagreement up to
  the reader slack, keep the same slack for the moved-box check, and print a
  visible `[reader ink-box delta Npx <= slack 16px]` note; primary SVG-vs-SVG
  comparison still uses exact boxes and `ink_slack=1`, and out-of-slack
  reader boxes still fail before comparison.  `tools/pgf-pixels.py` passes
  `--reader-ink-slack 16` explicitly to its DVI/PDF/spread calls; its 1.5%
  second-reader tolerance and svg-pixels' 0.05% tolerance are unchanged.
  Bounded 009 verification on copied artifacts:
  `python3 tools/pgf-pixels.py /tmp/pgf-pixels-009/corpus --chapter
  library-shadings --work /tmp/pgf-pixels-009/work --no-cache` ->
  `library-shadings/009 PASS (second reader) — ... pdflatex's own PDF agrees
  (0.21042%)`, `1/1 pass, 0 fail, 0 skipped`; direct svg-pixels readings:
  poppler 13117/6233799 (0.21042%, delta 8), mupdf 12721 (0.20406%, delta 8),
  torcular 12939 (0.20756%, delta 12), poppler-vs-mupdf spread 5681
  (0.09131%, delta 5); dvips+gs remains rejected at ink-box delta 97px >16
  (strictness; not used).  Tests: new `tools/tests/test_pgf_corpus.py` (3),
  `tools/tests/test_pgf_pixels.py` (3), extended `test_svg_pixels.py` (11);
  targeted 17 tests OK, full tools discovery 250 tests OK, `py_compile`
  clean, `check-layers.py` 0 problems.  Remaining: full 2355-block sweep was
  not rerun with fixed tools (only bounded library-rdf and 009 artifacts);
  the 144 Lua graphdrawing vector failures and `library-patterns/001`
  reference-disagreement skip remain; other svg-pixels readers (t3/package
  matrix/gate03) inherit the reader ink slack default and need a full sweep;
  checkbox stays `[ ]`.
  *Status 2026-12-22 (Lua graphdrawing triage):* Reproduced the 144
  `NEEDS (lua)` blocks from `/tmp/deveco/perf04b` with the release CLI
  built `--features lua` (`gd-overview/001`, `tikz-graphs/001`,
  `gd-usage-pgf/001`, using `pgf-compare` input/font dirs, `--format
  target/latex.fmt`, `--lua`).  Root cause of the reported `Missing number,
  treated as zero` is tool/CLI personality: `pgf-vectors.py` passes only
  `--lua`, the CLI keeps `Personality::PdfTeX` (so `\outputmode`, a
  `[luatex]` `IntPar`, is undefined), and `target/latex.fmt` is a pdftex
  format; xcolor/graphics `\ifnum\outputmode>0` errors before graph drawing
  Lua runs.  With `\def\outputmode{0}` in the block (same DVI mode), a
  144-block DVI sweep with `--lua` ran cleanly for 143/144 (0 Lua errors,
  rc=0); `main-body/004` ran the graph but logs `Missing character ...
  nullfont` for `@REVERSESOLIDUS@prelumeofsentinelinternal...` (expand
  sentinel/boxing, not Lua).  Fixed three `prelum-lua` bugs exposed after
  the personality error: `package.config` was missing from `package`
  (`pgf_lookup_and_require` indexed nil), `math.atan2` was missing from
  `math` (`Path:pad`/`LayoutPipeline` called nil), and `ipairs`/`pairs`
  returned only two values (generic-for in `LayoutPipeline.decompose`
  passed a stale string register to `inext` as its integer control: `type
  error, expected i64, found string`; wrap both to return Lua's three
  values).  Verification: `cargo test --release -p prelum-lua --features
  lua` 3 unit + 46 lua + 16 luatex pass; default tests 2 pass; clippy clean
  with and without `lua`; `cargo check --locked --target
  wasm32-unknown-unknown -p prelum-lua` clean; `python3
  tools/check-layers.py` 0 problems.  Remaining outside `prelum-lua`:
  `pgf-vectors.py` should pass `--personality luatex` and build
  `latex-luatex.fmt` (or CLI `--lua` imply luatex); that format build still
  fails in `prelum-expand` on undefined `\attributedef`/`\attributezero`
  (minimal repro `\attributedef\attributezero=0`), and the CLI installs no
  Lua `Host` (`Lua::with_roots`), so `tex.hashtokens()` (`ltluatex.lua:135`)
  and `pdf.getcreationdate()` (`expl3-code.tex`) raise `prelum-lua: ...
  requires a host hook (none installed)`.
  *Status 2026-12-22 (proc-clone metric + shared forms):* Added additive
  `micro_gs::Stats { proc_clones, proc_shares }` with
  `Interpreter::stats()`/`proc_clone_count()`/`proc_share_count()`
  (`proc_clones` counts deep `Value::Proc` body copies, target 0;
  `proc_shares` counts `Rc` body shares in `run`, `lookup`/`def`/`get`,
  `dup`/`index`/`copy`/`forall` and tiling `PaintProc` lookup; cumulative
  across `new_page`).  Measured on focused tests: 1,024-token procedure
  defined and called 10x = 11 shares / 0 clones; 4-page replay =
  7,9,9,9 shares/page (first page has no `def` previous-value shares),
  0 clones; tiling PaintProc + `gsave`/`grestore` path save = 1 definition
  share + 1 PaintProc share, 0 clones, 0 new shares from the path save or
  fill.  Form storage (`defining`/`defined`) now keeps `Rc<Vec<Path>>`;
  `/SP` clones only the `Rc`, and additive default `Sink::path_ref`/
  `Sink::mask_ref` hooks let `prelum-scene::PathSink` convert borrowed paths
  directly (defaults still clone into `path`/`mask` for existing sinks).
  Scene `pdf:uxobj` placement extends the destination ops directly instead
  of cloning `Vec<Op>` first.  New tests (6 micro-gs: long-proc sharing,
  deep-copy counter, replay bounds, tiling+path save, borrowed group/mask
  form placement with shared pointers and untouched stored segments; 2 scene:
  replayed PS/PDF forms emit independent op segment buffers) ->
  `micro-gs` 68 unit + 1 doctest; `prelum-scene` 13 images + 3 layout + 10
  patch + 28 scene; all pass.  Clippy `--all-targets --no-deps -D warnings`
  clean; wasm32 check clean; `check-layers.py` 0 problems; focused vector
  gate with existing release CLI (`c5adf795...`, not rebuilt) `base-patterns`
  4/4 and `base-shadings` 14/14, worst 0.02/0.03 sp.  Remaining: public
  `Path` still owns `Vec<Segment>`/`Shading`/`Tiling`, so `paint` still
  clones shallow `Shading`/`Tiling` from `Rc` state and `clip` copies the
  current path into a public `Path`; `prelum-scene` still converts borrowed
  paths once into owned `Op` fields (`Vec<Segment>`/`Shading`/`Tiling`)
  because both crates' public fields are owned; full 2355-block sweep and
  Lua graphdrawing/pixel gates not rerun here.
- [ ] **PERF-05 — Release profile and binary/wasm size.**
  Measure `[profile.release]` LTO/codegen-units/strip options; add CI wasm32
  check for engine crates and wasm size budget; track dependency count.  Gate:
  `cargo check --locked --target wasm32-unknown-unknown ...`, release binary
  size non-increasing.
  *Status 2026-12-21:* CI step added for all engine crates (excluding CLI);
  check passes locally for input/expand/box/par/hyphen/math/font*/shape/type1/
  scene/svg/woff2/dvi/format/lua/micro-gs.
  *Status 2026-12-21 (size measurements):* isolated snapshot release CLI
  (`cargo build --release --locked -p prelum-cli --features lua`) =
  8,082,344 B, 55.3 s cold (235 s user); dependency graph
  (`cargo metadata --format-version 1 --locked --all-features`) = 169
  packages: 24 workspace + 145 external (CLI `--features lua` tree 73
  package identities / 72 names). Tuned variants on the same snapshot:
  `STRIP=symbols` 6,409,544 B (-20.7%, 67.7 s); `CODEGEN_UNITS=1`
  6,799,064 B (-15.9%, 46.6 s); `LTO=thin` 8,107,096 B (+0.3%, 51.6 s);
  `CODEGEN_UNITS=1 + STRIP=symbols` 5,916,728 B (-26.8%, 55.1 s cold /
  193 s user, no cold-build regression); all three 6,001,584 B (-25.7%,
  63.8 s). Thin LTO alone/combined adds size and build work; strip+cgu1 wins.
  Added `tools/sizes.py` (+9 tests, `--json`) for CLI/wasm-rlib/dependency
  reports and a non-failing CI release-CLI size report. Kept root
  `[profile.release]` unchanged for now (`strip` would remove symbols needed
  by `tools/profile.sh` release profiling/backtraces); reproducible tuned
  command: `CARGO_PROFILE_RELEASE_CODEGEN_UNITS=1
  CARGO_PROFILE_RELEASE_STRIP=symbols cargo build --release --locked
  -p prelum-cli --features lua`. Remaining: wasm rlib/wasm size baseline +
  budget (current wasm check emits `.rmeta` only), CI dependency-count
  baseline, and pinned release-CLI size baseline (shared target binary varies
  with active edits).
  *Status 2026-12-21 (wasm/dep baseline):* release wasm32 rlibs built for
  input/hyphen/font-tfm/box/par/math plus transitive prelum-font
  (`cargo build --release --locked --target wasm32-unknown-unknown
  -p prelum-input -p prelum-hyphen -p prelum-font-tfm -p prelum-box
  -p prelum-par -p prelum-math`; up to date, 0.04 s).  `tools/sizes.py`
  reports per-crate rlibs deduplicated by inode: 13 files -> 7 unique =
  2,983,662 B (box 378,236; font 55,936; font-tfm 274,390; hyphen 66,954;
  input 711,024; math 1,194,248; par 302,874; the six named leaf crates sum
  to 2,927,726 B).  Dependency counts from `cargo metadata --format-version 1
  --locked --all-features`: 169 total (24 workspace, 145 external).  Added
  committed `tools/sizes-baseline.json` (schema 1: per-crate rlibs, total,
  dependency counts), `--check` / `--baseline FILE` / `--tolerance FRACTION`
  (default 5%, nonzero exit on growth, visible SKIP for missing artifacts),
  and CI report step `--check` (deterministic dependency baseline checked;
  missing wasm rlibs visible skips; release CLI size not in baseline).
  Commands: `python3 tools/sizes.py --check` = baseline check ok (11 checks,
  0 skipped); 24 sizes tests pass.  Remaining gaps: pinned release-CLI binary
  baseline/size budget (shared target binary is feature/active-edit
  dependent, keep out of baseline) and CI wasm enforcement once a pinned
  release wasm build/baseline policy is agreed.
- [ ] **PERF-06 — Expander/lexer allocation reduction.**
  Dedicated single-token pushback, shared macro bodies/scratch argument
  buffers, lexer level reuse, single-arena interner names.  Gate: counters
  (`back_inputs`, allocations/token), trip/plain/article/fuzz parity.
  *Status 2026-12-21:* interner now shares one `Rc<[u8]>` per name between
  the dense name table and `multi` hash map (no duplicate multi-name bytes),
  with an `Rc::ptr_eq` unit test; full prelum-input suite + wasm check pass.
  Remaining: pushback/lexer/scratch work in expander (owned by active W3
  edits).
  *Status 2026-12-22 (single-token pushback):* `TokenLevel` now stores a
  one-token level inline (`single: Option<Spanned>`) with a `list` fallback;
  `Lexer::push_single_token`/`push_single_u_template` and
  `Expander::push_back`/`push_deferred` use it, avoiding the per-back-input
  one-element `Vec` allocation. Context snapshots materialize the list only
  when read, and held-token accounting uses the combined length. New
  `single_token_pushback_is_a_one_token_level` checks context frame, brace
  align state, exhaustion and pop; input lexer 51 tests, expander interp 113
  tests, clippy `-D warnings` pass. Remaining: lexer level reuse and
  macro/argument scratch buffers.
  *Status 2026-12-22 (shared macro storage):* `Macro::body` and
  `Macro::param_text` are now immutable `Rc<[...]>` slices; `call()` clones
  only the pointer (as do assignment snapshots and context metadata) instead
  of copying every macro body/parameter list on each expansion. `\ifx`
  equality still compares contents, and `Macro` derives clone/eq unchanged.
  New `macro_clones_share_body_and_parameter_storage` checks pointer
  sharing; interp 114, latex02 21, tracing 23, format 26; clippy and wasm
  checks pass. Remaining: lexer level reuse and argument scratch buffers.
  *Status 2026-12-22 (argument scratch buffers):* `Expander` now keeps
  `arg_buffers` across calls; `call()` takes/clears/recycles them around
  argument scanning. `scan_arguments`, `scan_undelimited`,
  `scan_delimited`/`_raw`, and `scan_group` write into caller-provided
  buffers (no per-argument `Vec` allocation), and `tidy_group` strips group
  braces in place with `copy_within`/`truncate`. Full `prelum-expand`
  release suite passes (all targets), clippy `-D warnings` and locked wasm32
  check pass; trip/plain/fuzz behavior unchanged. Remaining: lexer level
  reuse (level/Tokens buffer pool) and explicit allocation/token counters.
  *Status 2026-12-22 (token-list pool):* `Lexer` keeps at most 16 exhausted
  token-list buffers (capacity <= 4096) and hands them back through
  `take_token_buffer(capacity)`; popping a level recycles its list, and
  macro expansion asks the lexer for its output buffer, so repeated calls
  reuse allocations. `exhausted_token_lists_are_recycled` checks the pool;
  input lexer 52 tests, expander interp 114, clippy and locked wasm checks
  pass. Remaining: explicit `back_inputs`/allocation-per-token counters for
  the PERF-06 gate.
- [x] **PERF-07 — Paragraph breaker ownership and scratch reuse.**
  Owned-input `break_paragraph_owned`, lazy hyphenation clone, move nodes
  into lines instead of cloning, reuse scratch buffers; keep A11/A13/A14
  semantics.  Gate: `tools/paragraph-fuzz.py 5 100`, plain/article gates.
  *Status 2026-12-21:* implemented owned entry points, lazy hyphenation,
  O(n) dead compaction and moved nodes (`prelum-par`); 46 par + 23 expand par
  tests pass; paragraph-fuzz 2/100 matches baseline; synthetic allocations
  -86.7% first-pass / -32.6% hyphenation-pass.  Follow-up: `prelum-hyphen`
  gained `hyphenate_into` and `prelum-par`'s `HyphenScratch` now reuses its
  `hyf` buffer per word (35 par + 15 hyphen tests pass).
- [ ] **PERF-08 — Eqtb/Node/Op/Save data-layout compaction.**
  Box large enum payloads (`Node::HList/VList/Word`, `Op::Path` shading/tiling,
  `Save::Box`, group/math choice), level-track all saved slot types (avoid
  `supersede` scans), lazily/chunked allocate 32,768 register tables, reuse
  group undo/event buffers, Rc/CoW box register saves.  Gate: `size_of` tests,
  RSS/allocation counters, full parity suite; bump format version if layout
  changes.
  *Status 2026-12-21:* scoped scene slice: boxed `Op::Path` shading/tiling,
  `MaskShape::shading`, `Op::Rect::turn`, `Op::Text::matrix`,
  `Shading::Radial::affine` + additive `Op::shading/tiling/text_matrix` and
  `MaskShape::shading` accessors (`crates/prelum-scene/src/{lib,codec}.rs`,
  `crates/prelum-svg/src/lib.rs`, `crates/prelum-pdf/src/lib.rs`). Measured
  `size_of` before -> after: `Op` 344 -> 152, `Shading` 104 -> 56,
  `MaskShape` 160 -> 64, `Op::Text` payload 144 -> 96, `Op::Rect` payload
  96 -> 48; `Tiling` remains 104 (inline matrix). Codec/patch bytes unchanged
  (no schema bump): golden pinned digests for op encode/fingerprint,
  scene/page digest, patch encode/apply, SVG 3719/3818 B and PDF 2377 B in
  `prelum-scene/tests/layout.rs`, `prelum-svg/tests/golden.rs`,
  `prelum-pdf/tests/golden.rs`. Tests: `cargo test --release -p prelum-scene
  -p prelum-svg -p prelum-pdf` (122 pass), CLI `--features pdf` (13 pass),
  wasm32 check for scene/svg/pdf pass, `tools/check-layers.py` 0 problems;
  `cargo clippy ... -D warnings` only fails on pre-existing
  `prelum-scene/src/lib.rs:1840` (needless lifetimes/type complexity) and
  `prelum-svg/tests/cache.rs:237` (type complexity). Remaining PERF-08:
  non-scene Eqtb/Node/Save boxing, level-tracked saved slots, lazy/chunked
  register tables, group undo/event buffers, Rc/CoW register saves
  (active-agent crates); optional further Op/Tiling matrix compaction.
- [x] **PERF-09 — Per-run font/shaping/outline caches.**
  Parse TFM/OTF once and reuse, cache `glyph_info`/cmap/advance, cache
  `rustybuzz::Face`/shaped words, cache Type1 outlines and index `Library`;
  no process-global caches.  Gate: counters (`glyph_info`/`outline_parses`),
  xetex/TU docs time/RSS, shaping/pixel gates.
  *Status 2026-12-21:* per-instance bounded caches in `prelum-font-otf`
  (cmap/bounds/outline/glyph_info), per-font shaping plan/word cache and
  reusable buffer in `prelum-shape`, Type1 outline/path cache and sorted
  `Library` binary lookup; font/shape/type1 tests and wasm check pass.
  `tools/check-layers.py` updated for `prelum-pdf` and the CLI `pdf` feature.
- [x] **PERF-10 — Streaming SVG/WOFF2 and subset cache.**
  Avoid `all_ops` in Text mode, per-page font/glyph inventory, map-based
  dedup, streaming number/base64 writer, WOFF2 subset reuse across pages,
  evaluate Brotli quality vs size.  Target `doc.tex -T svg` 6.7 s → ≤2.5 s.
  Gate: SVG structural/pixel gates + WOFF2 decode validity.
  *Status 2026-12-21:* per-document `WriterState` WOFF2 face cache, per-page
  font/glyph inventory, BTreeSet dedup, streamed op formatting, base64 direct
  append, removed redundant outline calls; Brotli quality 11 kept for byte
  stability. New cache/determinism tests; svg/woff2 tests and dvisvgm-paths
  feature pass. Release bench `generated-svg` 0.77s (includes outlines).
- [x] **PERF-11 — Lua hot path.**
  Lazy root resolution (`require`/`kpse`/`io.open`), no full TeX Live tree
  indexing per run, lazy token-register snapshot, remove double clones,
  bounded compiled-chunk cache, report `State::total_memory`.  Gate:
  `lua-replay.py`, Lua tests, `--lua` sweep time/heap.
  *Status 2026-12-21:* `prelum-lua/roots.rs` lazy sandboxed root resolution
  (path + lazy `.lua` tail alias dirs, 512-name bounded cache, rejects unsafe
  names); `native.rs` exposes `total_memory`/`cached_chunks`, bounded LRU
  chunk cache (64 entries/1MiB, skips `_ENV`-mutating/explicit-env chunks),
  `prime_owned`; 3 unit + 43 integration tests pass with `--features lua`;
  wasm check (no features) passes; `tools/lua-replay.py` identical.  LuaTeX
  gd sweep blocked by stale format/current engine errors outside this task;
  wasm+features=lua blocked by pre-existing getrandom `js` feature.
- [ ] **PERF-12 — Optional rayon paragraph layout (only after PERF-07).**
  Extract pure paragraph job/result snapshot; feature off by default, never
  wasm; sequence warnings in source order; byte-identical feature on/off.
  Gate: corpus DVI/SVG byte compare + measured speedup; skip if no measured
  benefit.
  *Status 2026-12-22:* `prelum-par` adds owned `ParJob`/`ParResult`/
  `ParHyphenator` snapshots, `layout_paragraph`, `layout_paragraphs`, and
  `layout_paragraphs_parallel` (same sequential fallback/API without rayon).
  Optional non-default `rayon` feature is native-only (wasm32 target dep
  excluded + `compile_error!` if forced); default wasm check passes.
  Existing entry points unchanged; `ParJob::with_start_line` carries
  `\prevgraf + 1` for continued paragraphs; results and LR stacks preserve
  input order/index-for-index (the breaker emits no warnings/diagnostics, so
  none to reorder). Tests: 60 pass default and `--features rayon` (15 hyphen +
  38 par + 8 parallel), 42 with `--no-default-features`; shared fixture
  digest proves feature-off/on parity. Synthetic release bench (temp example,
  1024 paragraphs x 140 words, 20 cores): sequential median 0.1702s vs
  parallel 0.0292s, 5.83x (128 paragraphs 3.77x). Clippy clean with/without
  rayon/no-default; `check-layers.py` 0 problems. Checkbox left open: engine
  `prelum-expand`/CLI wiring and corpus DVI/SVG byte compare are outside
  `prelum-par` ownership, so the full corpus gate is not yet exercised.

## Goal 2 — Incremental architecture (`INC-*`)

- [x] **INC-01 — Edit-replay and warm/cold gate harness (J13).**
  Scripted edit histories over corpus (`trip`, plain, LaTeX corpus, selected
  pgf blocks), compare warm output bytes/SVG/DVI to cold, report hit/work
  counts and timings.  Gate fails on any byte diff; baseline recorded.
  *Status 2026-12-21:* `tools/edit-replay.py` added (edit specs/JSON, cold vs
  warm args, output/log sha256 equality, JSON report, `--check-final`);
  20 unit tests + 77 tools tests pass; default release run PASS (4 states,
  dvi/svg verified). Hit/work counters wait on incremental CLI.
- [x] **INC-02 — Source units, edit splice and paragraph slicing.**
  `UnitId`/opaque positions, content hashes, comment-only edit digest equal,
  paragraph splitter and content-defined cuts/chunks for long/INI texts; no
  stored line numbers in cached records.  Gate: unit tests + cold outputs
  unchanged.
  *Status 2026-12-21:* added `prelum-input/{digest,units,paragraph}.rs` with
  UnitId/Pos/Span/SourceUnits/Splice/undo/digests, lexical paragraph slicing,
  content-defined chunks; 81 tests pass; wasm check passes. Limitations:
  lexical (not catcode-aware) comment stripping/slicing documented in APIs.
- [ ] **INC-03 — Pure layout memoisation (Tier 1).**
  Digest-keyed entry points for hyphenation, font metrics/shaping, paragraph
  breaking (`prelum-par`), math layout, scene lowering, SVG/DVI writers and
  font subsets; comemo-style bounded host/per-run cache (wasm-clean; no
  globals/engine reads).  Gate: warm==cold corpus, cache-disabled==cold,
  hit-rate/edit-latency report.
  *Status 2026-12-21:* bounded deterministic `prelum_input::Memo`/`MemoStats`
  added (digest-keyed LRU with O(log n) tick-ordered eviction, logical clock,
  zero-capacity disable, preallocation, hit/miss/eviction counters and
  `hit_rate()`; 10 tests + wasm check pass).  Follow-up added
  `Memo::get_or_compute`, which always computes on a disabled (zero-capacity)
  cache so warm/cold parity cannot silently skip computation and now counts
  positive-capacity misses too (10 memo tests).  Remaining: wire digest-keyed
  kernels in par/math/scene/writers and emit warm/cold report.
  *Status 2026-12-22 (par/math Tier 1):* `prelum-par` gained
  `par_job_digest`/`ParMemo` keyed by a canonical length-prefixed SHA-256 of
  every node, param, shape, looseness, LR state, hyphenator table and caller
  context digest (12 tests: hits, edits, eviction, capacity-0 cold parity,
  semantic-key completeness); `prelum-math` gained `math_list_digest`/
  `formula_digest`/`MathMemo` over `mlist_to_hlist_with` with additive
  `MathFonts::cache_key` (`Option<Digest>`, default `None` => explicit cold
  fallback; 10 tests).  Both use bounded `prelum_input::Memo`, no globals or
  clocks; capacity-0 computes every call; `tools/check-layers.py` allows the
  new `prelum-input` edges.  Verified input/par/math release tests (42 test
  binaries), clippy/wasm, fuzz seeds 5/8/12/15 = 0/100, layer check 0.
  Remaining: scene/writers/font-subset kernels, engine `EqtbFonts` cache key,
  and CLI hit-rate/edit-latency report.
- [ ] **INC-04 — Vertical profile + pure page break + page records.**
  Extract `VProf` reduction and pure page-builder loop from `prelum-expand`,
  separate effectful output finishing; keep page list for DVI parity.  Gate:
  DVI/SVG parity, `\pdfsavepos` unchanged, unit equivalence with current
  page builder.
- [x] **INC-05 — Scene stable identity, diff/patch and per-page writer cache.**
  Stable op ids (`page + index + span` tiebreak), serializable
  `Scene::diff -> Patch` (insert/remove/update/replace page), empty patch ⇒
  identical bytes, per-page scene/SVG/DVI/font-subset memo.  Gate: diff+apply
  reconstructs new scene; double-render byte identity; warm==cold.
  *Status 2026-12-21:* `prelum-scene` gained `codec.rs` (versioned deterministic
  patch/scene/op codec), `patch.rs` (`OpId`/`Patch`/diff/apply/digests), and
  9 new patch tests; 24 existing scene tests + wasm check pass.  Follow-up:
  `PageMemo<V>` wraps `prelum_input::Memo<Rc<V>>` keyed by
  `Scene::page_digest`, reuses unchanged pages through `Rc`, recomputes on
  edit/zero capacity and reports stats (10 patch tests, scene 3+10+24 pass);
  writers still need to accept it at their call sites (INC-03/INC-08).
- [x] **INC-06 — Document-state rounds fixed point.**
  Model written files (`.aux`, `.toc`, `.bbl`, `.idx`) as report transforms;
  `document_state(aux_digest)` memo; stop when digest unchanged, bounded
  passes with explicit unsettled diagnostic.  Gate: pass counts ≤ baseline,
  warm adds no extra pass, transcript gates unchanged.
  *Status 2026-12-21:* added pure `prelum_input::DocumentState` (ordered
  written-file map + canonical SHA-256 digest) and `run_to_fixed_point` with
  `RoundStop::{Stable,Unsettled}` bounded passes; 4 tests + wasm check pass.
  *Status 2026-12-22:* added `DocumentMemo` (input digest -> completed
  `DocumentState`, LRU via `Memo`, zero-capacity computes cold, hit/miss
  stats) and `run_to_fixed_point_memo` (same round count as cold, replayed
  steps avoided on warm hits); tests; 7 document tests pass.
  *Status 2026-12-22 (CLI wiring):* opt-in `--fixed-point N` /
  `--fixed-point=N` (N > 0; `0` is usage exit 2; absent means the unchanged
  single-pass path).  Each pass builds a fresh interpreter (plain, `-ini`,
  or reloaded `--format`), runs the buffered source (stdin `-` read once,
  jobname `texput`; missing source exits 3 before any pass), and collects
  report files in the output directory (`.aux`, `.toc`, `.bbl`, `.idx`,
  `.lof`, `.lot`, `.out`, `.nav`, `.snm`, `.bcf`, `.glo`, `.gls`; UTF-8
  names sorted, raw bytes) into `DocumentState` before the first pass and
  after each EndOfInput pass; `DocumentMemo` is keyed by the input digest
  via `run_to_fixed_point_memo` with capacity N.  Seeding from the on-disk
  reports makes a settled warm run stop in 1 pass; a memo hit materializes
  the final logical state on disk.  `\dump`/fatal/unsupported stops after
  its pass.  Stderr reports `prelum: fixed point reached after K pass[es]`
  or, when the budget is exhausted, `prelum: fixed point not reached after
  K pass[es] (budget N)` and exits 1 (TYPESET); output and log are the
  final pass's and byte-match a settled single pass.  Added
  `crates/prelum-cli/tests/fixed_point.rs` (11 integration tests) covering
  incrementing `.aux` stability (4 cold passes, 1 warm pass), unsettled
  budget 3 diagnostic, memo-cycle state materialization, `.toc`/`.bbl`/
  `.idx` collection via `--fixed-point=N`, default single-pass unchanged,
  no-aux 1-pass, missing source/invalid budget, stdin reuse, output dir ==
  input dir source preservation, `-ini` dump parity, and `--format` reload
  per pass; existing `cli`/`plain`/`fontmap`/`parity`/`pdf` suites pass.  Remaining gaps: memo is per-invocation (cross-process reuse relies
  on on-disk reports; persistent cache waits on INC-08); only the known
  report extensions, not arbitrary `\openout` names, enter the state; no
  interactive terminal input (stdin is buffered once); dedicated full-corpus
  pass-count/transcript baseline tool gate not added (Rust synthetic
  pass-count gate covers the CLI).
- [ ] **INC-07 — Tier 2 region transaction cache (with differential gate).**
  Closed-region rules; exhaustive Eqtb read/write observer; state delta +
  checkpoint; validation and equal-value cutoff; `--verify-regions` runs cold
  and warm side by side.  Gate: `--verify-regions` over corpus + edit sweeps,
  corrupt-cache fallback test, recording-overhead bound.  Requires INC-03/04
  done first.
- [x] **INC-08 — Content-addressed persistent store (host-provided).**
  Store pure layout results/font metrics/format snapshots with keys including
  engine/schema/personality/options/date/machine reads; atomic write,
  corruption falls back cold; wasm host store test.  Gate: unchanged
  cross-process build reuses assets and writes identical bytes; key-change
  invalidation tests.
  *Status 2026-12-21:* added pure `prelum_input::{ContentStore, MemoryStore}`
  (content digest keys, verified load treating corrupt bytes as a miss,
  deterministic bounded eviction; 3 tests + wasm check pass) and
  `KeyBuilder` (domain-separated length-delimited schema/personality/options/
  digest key derivation; 3 tests).  Remaining: wire engine/schema/personality/
  options key derivation in callers, native/wasm host persistent adapter, and
  cross-process reuse/invalidation gates.
  *Status 2026-12-22:* added native `FileStore` in `prelum-cli`
  (`crates/prelum-cli/src/store.rs`) over a directory implementing
  `prelum_input::ContentStore`: 64-hex digest filenames, atomic
  temp+sync+rename writes, digest-verified reads treating
  missing/corrupt/unreadable entries as misses, deterministic count-bound
  eviction/`prune` by digest name, zero-bound no-write and invalid-directory
  errors; 7 tests cover round-trip, corruption fallback, replacement, eviction,
  reopen, zero/invalid dirs.  Remaining: wire the adapter to CLI key
  derivation/artifact writes, wasm host store test, and cross-process
  reuse/invalidation gates.
  *Status 2026-12-22 (keyed facade):* extended
  `crates/prelum-cli/src/store.rs` with `KeyedStore` wrapping `FileStore`:
  `open(dir, max_entries)`, `open_unbounded`, `new(FileStore)`,
  `put(key, bytes) -> Digest`, `get(key)`/`get_verified(key)`, `len`,
  `is_empty`, `prune(max_entries)`, `dir`, `max_entries`, `file_store`;
  `keyed-<key-hex>` files hold a deterministic 64-byte
  `[key-digest][payload-digest]` header plus payload, atomic
  temp+sync+rename writes, verified key/payload-digest reads, and deterministic
  key-name pruning. 6 new tests (13 total in the bin) cover
  schema/personality/options/date/machine invalidation, corruption/truncation/
  swapped-key fallback, deterministic replacement, cross-instance reuse,
  bounded prune with unrelated/temp files ignored, and zero/invalid dirs.
  Checks: CLI tests 13 pass; `cargo check --release -p prelum-cli` and
  `tools/check-layers.py` clean; prelum-input key/store tests 4+4 pass.  Clippy
  `-D warnings` is blocked only by preexisting `prelum-cli` bin
  `clippy::large_enum_variant` at `src/main.rs:1242` (`Program`); with that
  lint allowed, both packages are clean.  Remaining: wire
  `KeyedStore`/`KeyBuilder` into CLI/engine artifact read/write paths and add
  the wasm host store plus cross-process unchanged-build gate.
  *Status 2026-12-22 (cross-process gate):* added env-guarded re-exec helper
  `store::tests::keyed_store_child_process` and
  `keyed_and_content_entries_reuse_and_invalidate_across_processes`: a child
  process writes a `KeyedStore` base artifact and `FileStore` content entry;
  the parent reopens and verifies digests, deterministic filenames/records and
  unchanged bytes (no rewrite), checks all five changed
  schema/personality/options/date/machine keys miss then write separate
  records, and a second child verifies all entries; child exit/stdout and
  temp-dir cleanup are enforced. Results: CLI bin 14 pass + 1 ignored helper;
  prelum-input key/store 4+4 pass; `cargo check --release -p prelum-cli`,
  strict clippy `-D warnings --no-deps --all-targets`, and
  `tools/check-layers.py` (0) all clean. Remaining: wasm host store
  adapter/test and wiring `KeyedStore`/`KeyBuilder` into CLI/engine artifact
  read/write paths.
  *Status 2026-12-22 (host store + CLI artifact wiring):* added wasm-safe
  host-trait store to `prelum-input/src/store.rs`: `HostStorage` (`load`/
  `store`/`remove`/`keys`), `HostStore<H>` adapter (hex digest keys, verified
  reads, corruption miss/repair, deterministic digest-key count pruning
  ignoring unrelated host keys, zero-bound no-write, no rewrite of unchanged
  entries; no `std::fs`) and `MemoryHost` in-memory backend; 3 new store tests
  (7 total) run the adapter natively. CLI `store.rs` gained `KeyContext`
  (schema/engine/personality/options/date/machine via `KeyBuilder`),
  `REPORT_ARTIFACT_DOMAIN`, deterministic `DocumentState` artifact encode/
  decode with malformed-byte rejection, and `load_document_state`/
  `save_document_state` (skips writes when verified bytes match). CLI gained
  opt-in `--store-dir DIR`/`--store-dir=DIR` for fixed-point runs: keys use
  `ARTIFACT_SCHEMA=1`, format `VERSION`, `prelum_format::engine_hash()`,
  personality, semantic options digest, `SOURCE_DATE_EPOCH` (default 0),
  `PRELUM_MACHINE` (default OS-arch), and source/format/maps/replay/initial
  report digests; a hit materializes the cached report state as a first-pass
  guess (engine still runs/validates one pass), misses/corruption fall back
  cold, and only stable EndOfInput states are saved. New
  `crates/prelum-cli/tests/store_cache.rs` (3 tests): unchanged second process
  in a fresh output directory hits in 1 pass vs 4 cold, leaves the store
  snapshot (including inode) unchanged, and writes byte-identical
  SVG/log/aux; changed personality/options/date/machine miss (4 passes), write
  separate entries and then warm-hit in 1 pass without rewriting; corrupt
  artifact falls back cold and repairs the entry. 3 new bin unit tests cover
  all five key fields, artifact codec round-trip/malformed bytes, and
  separate-entry/no-rewrite saving. Verification: `cargo test --release -p
  prelum-input` all pass (incl. store 7); `cargo test --release -p prelum-cli
  --no-fail-fast`: bin 17 pass + 1 ignored, cli 14, fixed_point 11, fontmap 4,
  parity 1, pdf 1, plain 4, store_cache 3 pass; `article` 1 pass/1 fail
  (`a_latex_document_sets_the_same_page_as_pdflatex` math command 84 DVI dump
  diff from concurrent prelum-expand/par edits, not store code);
  `cargo check --release --target wasm32-unknown-unknown -p prelum-input -p
  prelum-cli` clean; strict clippy both crates clean; `check-layers.py` 0
  problems. Remaining gaps: engine Tier-1 pure-layout/font-metric/format
  snapshot persistence is not wired yet (kernels still per-run/filesystem,
  tracked with INC-03); CLI persists fixed-point report artifacts only, not
  rendered outputs or format snapshots; no concrete JS/WASI host backend is
  shipped (only the `HostStorage` trait, `MemoryHost` native test and wasm32
  compile check); font/input file contents beyond format/maps/replay are not
  hashed into keys (sound because cached reports are only a validating guess,
  but hit rate/invalidation is coarse).

## Goal 3 — TeX/LaTeX ecosystem alignment (`LATEX-*`, `PDF-*`, `XETEX-*`, `LUA-*`, `GATE-*`)

- [x] **LATEX-01 — `\tracingoutput` / `\showoutput` shipout box dump.**
  Emit `Completed box being shipped out [n]` and box dump on shipout when
  `\tracingoutput > 0`, matching TeX formatting.  Releases box-dump-dependent
  expectations in **255** baseline cases (base 166, tools 48, amsmath 17,
  lthooks2 14, lthooks 6, graphics 4).  Gate: `github-0049`, `tlb1571`,
  `amsldoc-1`, `cargo test -p prelum-expand`.
  *Status 2026-12-21:* implemented in `interp.rs` (`ship()`/`trace_shipout`)
  with 6 new tests; full prelum-expand suite passes; sample github-0049 and
  tlb1571 headers emitted (next diffs are kern spacing/glue-set engine).
- [ ] **LATEX-02 — `\showstream` + newer LaTeX3/web2c primitives.**
  Implement `showstream.ch` stream redirection (`\iow_show:n`, `\ShowHook`),
  add missing probes (`\partokencontext`, `\partokenname`,
  `\tracingstacklevels`, `\suppress*error`, `\ifcondition`), and teach
  `tools/check-primitives.py` to scan web2c `.ch`.  Releases **22** first-diff
  `\tex_showstream:D` cases + **29** lvt hook tests.  Gate: `github-0424`,
  `lthooks` subset, primitive checker.
  *Status 2026-12-21:* showstream/partokenname+context/tracingstacklevels/
  suppress* switches/ifcondition implemented in prelum-expand; format VERSION
  15 persists new integer params; 21 `latex02` tests + full expand/format
  suites pass; primitive checker scans `.ch` sources and `primitives.baseline`
  shrank by 6 (258 gaps; exits 0).  `github-0424`/hook transcripts now fail
  only on `<recently read> }` error context, tracked in LATEX-04.  Remaining:
  partokenname persistence in formats and full hook-test parity.
  *Status 2026-12-22 (partoken format persistence):* format VERSION 16 writes
  `Expander::partoken()` (`\partokenname`'s global setting) in scalars after
  the interaction mode and restores it after validating the control sequence
  against the loaded interner; `Expander::set_partoken` restores it on load.
  New `rule_success_partokenname_travels_in_the_format` dumps under INITEX
  with `\_par` and confirms a loaded engine emits `_par` at a blank line.
  Verified: `cargo test --release -p prelum-format` (26 pass), `-p
  prelum-expand --test latex02` (21 pass), `--test interp` (112 pass), clippy
  `-D warnings` for both crates. Remaining: full hook-test parity.
- [x] **LATEX-03 — Multi-class e-TeX marks.**
  Per-class mark storage/query (`\marks<n>`, `\topmarks`/`\firstmarks`/
  `\botmarks`/`\splitfirstmarks`/`\splitbotmarks`), page-builder and `\vsplit`
  behaviour, format round-trip.  Releases **13** `config-ltmarks` cases.
  Gate: `python3 tools/latex-testfiles.py --no-build-format --bundle base
  --config config-ltmarks --jobs 4`, `cargo test -p prelum-expand --test mark`.
  *Status 2026-12-21:* per-class mark state/page/fire-up/vsplit/query in
  `prelum-expand`, Mark class widened to u16, format version 14 persists
  non-zero classes/split marks; 11 mark tests + format 25 tests pass; 9/10
  xmarks transcripts match after ignoring unrelated shipout progress markers;
  showbox now prints `\marks<n>{...}` for non-zero classes.
- [ ] **LATEX-04 — Hook/ltcmd/lttemplates diagnostics and behaviour.**
  After LATEX-02/H2: `Code labels for sorting`, hook ordering, shipout targets,
  `filehook-001` timeout, inserted-token/error context, `\show` spacing/values.
  Gate: fresh `config-lthooks`, `config-lthooks2`, `config-ltcmd`,
  `config-lttemplates` subsets and ledger shrink.
  *Status 2026-12-22:* `show_context` uses a shadow context stack kept in step
  with the lexer (`<argument>` / macro-body split, `<to be read again>`
  backed-up tokens, `<inserted text>`, `<everypar>`/`<everymath>`/
  `<everydisplay>`/`<everycr>`/`<everyjob>`/`<output>`/`<template>`/`<mark>`,
  saved contexts survive file close); diagnostics carry `ParagraphEnded
  {name,runaway}`/`DelimiterNotFound {name}`/`CantUseTokenInMode` payloads and
  TeX help; macro calls abort on runaway `\par`; active-character `\meaning`
  and hmode `\halign` paragraph break fixed; expandable `\input` (TeX Live
  names, braced/quoted, trailing-blank `input_ln` trim, `\endinput`) and
  shipout page brackets / `! OK.` context / `max_print_line=9999` transcript
  widths. Added `tests/latex04.rs` (9 tests). Transcripts vs prior checkpoint:
  `config-ltcmd` 20/16 -> 26 passed/10 known (36 cases, ledger -25);
  `config-lthooks` 62/37 -> 63/36 (99 cases, ledger -47);
  `config-lthooks2` 12/16 (26 cases, ledger -10);
  `config-lttemplates` 8/1 (9 cases, ledger -8); `build:github-0424:pdftex`,
  `lthooks-029-deprecated-before`, `ltcmdhooks-008` pass (build ledger -1).
  Gates: `cargo test --release -p prelum-expand` (69 test targets green,
  including latex04 9), `cargo test --release -p prelum-format` (25), wasm32
  check, clippy `-p prelum-expand --all-targets --no-deps -D warnings`,
  `tools/check-primitives.py` (258 known gaps, nothing new). Ledger not edited
  (tools owned elsewhere): 91 passing entries available to shrink. Remaining:
  `l3backend-dvips` vs expected `../l3backend-pdftex.def`; `prelum-cli`
  `FileSource` hidden `.tex` lookup (`filehook-006/008`);
  `prelum-box::Node::Kern` has no normal/explicit/acc subtype (`ltcmd001` kern
  spacing); XeTeX missing-character diffs; active-char token identity in l3
  analysis (`github-0876`/`ltcmd003`); `\scantokens` extra-brace errors
  (`ltcmdhooks-002+`); structuredlog/hook ordering/shipout target residuals.
- [ ] **LATEX-05 — Math/paragraph parity residuals.**
  Triage `xetex_math_font` regression and `github-1289`; implement A13
  `\looseness`, A14 `\parshape` line classes, A11 artificial demerits,
  hyphenation reconstitution residuals.  Gate: targeted tests +
  `tools/paragraph-fuzz.py` seeds 5–16.
  *Status 2026-12-21:* `prelum-par` keeps TeX-style line-number-class
  active nodes (`PendingBreaks`/artificial demerits/looseness selection,
  per-line `Shape::at` widths); caller wiring `IntPar::Looseness` ->
  `break_lines_with_lr_looseness` is present.  Evidence: 37 par tests
  (incl. new artificial-demerits and looseness-after-artificial tests) +
  15 hyphen tests pass with defaults, 37 par with `--no-default-features`;
  `prelum-expand` par 24, etex_parshape 21 and xetex_math_font 2/2 pass;
  clippy clean; wasm32 check both feature sets clean; layer check 0.
  `prelum-math`: tested `mathsy_param`/`mathex_param` hooks; `clean_box`/
  `clean_box_items` unwrap lone unshifted HList/VList and simplify inner
  boxes; `rebox` handles VList and single-glyph italic-correction kern;
  fraction/\overline/\underline rules use running `NULL_DIMEN` width
  (`\showbox` `x*`); fixed `text-mode` `Params::text_direction`; 225 math
  tests + 2 doctests and 7 `text-mode` tests pass.  `xetex_math_font`
  regression verified green.  `github-1289` remaining normalized diffs are
  not math-crate: pdftex lacks mmode `\ ` normal-space glue, zero kern in
  `(3)` tag, vertical `\glue -1.94444`, and showbox `\kern` spacing/
  `display` markers (expand/showbox-owned, latter LATEX-07); xetex fails
  earlier loading `TU/lmr`/`lmroman10` OTF (nullfont, `\lineht@` 0.0pt vs
  1.94444pt, font/expand-owned).  `paragraph-fuzz.py 5..16 100`: seed 5
  stays 2/100; seeds 6–16 have 1–6/100 mismatches (line-break/kern/position
  drifts) still to triage.  Checkbox stays open for those expand/CLI/font
  residuals and fuzz triage.
  *Status 2026-12-24 (alignment tabskip):* an alignment column now records
  the tabskip in force after its templates as the glue following that
  column (tex.web:15382, 15422) instead of its leading glue; repeating the
  periodic preamble repeats each column's own after-skip, so aligned cells
  keep their inter-column spacing.  New `rule_success_a_leading_tab_starts_
  the_periodic_part_1`; `amsmath:github-1609` (pdftex/xetex),
  `tools:github-0100:xetex` and `tools:github-0131` (pdftex/xetex) pass and
  are removed from the ledger.  Full default sweep reports **1397 passed,
  388 known failures** (see the next status for the subsequent passes).
  *Status 2026-12-24 (display rows, italic correction and transcript masks):*
  `\/` now appends its kern even when the italic correction is zero and a
  zero kern in math mode (tex.web:21357); display alignments mark each row
  box as `dlist` (etex.ch:1792), so show_box prints `, display`; `\the\font`
  backs `\font` up before scanning a font identifier, leaving
  `<recently read> \font` in the context; and `texref` masks
  `> \boxN=void` and versions inside `vv1.0q` the way l3build does.  Full
  default sweep reports **1332 passed, 453 known failures** (37 entries
  removed).
  *Status 2026-12-24 (display boxes, lastskip and interaction transcript):*
  `finish_display` marks the formula and equation-number boxes as `dlist`
  (etex.ch:2666, 2693), not the combined line; `\mkern` keeps its explicit
  kern subtype after mu conversion (tex.web:14128); `\lastskip` at the
  outermost level restores its tail from pending page contributions;
  `\interactionmode` assigns without a line break (pdftex.web:37739); and
  `texref` drops l3build's DVI/PDF `.pro` and backend `\special` lines.
  Full default sweep reports **1397 passed, 388 known failures** (65
  entries removed since the previous commit).
  *Status 2026-12-22:* fixed `prelum-par::breaks_of` discretionary penalty
  range (tex.web:16406): positive penalty >= `\inf_penalty` (10000) inhibits
  the break, <= `\eject_penalty` clamps to a forced break; penalty nodes use
  the same clamp and `Break.forced` reflects a clamped discretionary.  New
  `an_infinite_discretionary_penalty_inhibits_the_break` and
  `a_discretionary_penalty_at_eject_penalty_is_forced` tests in
  `prelum-par/tests/par.rs` (both fail on the old code).  `paragraph-fuzz.py
  5..16 100` went from 35 mismatches to 10: before 5:2, 6:6, 7:1, 8:6, 9:2,
  10:1, 11:3, 12:5, 13:1, 14:2, 15:3, 16:3; after 5:1, 6:0, 7:0, 8:2, 9:1,
  10:0, 11:1, 12:3, 13:0, 14:0, 15:2, 16:0.  The remaining 10 are all
  expand/box-owned and every one becomes SAME with the offending feature
  removed: 9 are explicit `\kern1pt` (Node::Kern has no normal/explicit
  subtype, so par hyphenation treats explicit kerns as normal and hyphenates
  the following word): seed 5 doc11 cmd28 `setchar45` vs `setchar99`;
  seed 8 doc3 cmd13 `right3 328586` vs `262144`; seed 8 doc15 cmd53
  `right3 566349` vs `44363`; seed 9 doc5 cmd59 `right2 -18205` vs
  `w2 -18205` (same h; line break later cmd70 `setchar45` vs `setchar108`);
  seed 11 doc80 cmd210 `setchar102` vs `setchar14`; seed 12 doc0 cmd227
  `setchar45` vs `setchar105`; seed 12 doc11 cmd42 `x0 196608` vs `pop`;
  seed 12 doc72 cmd130 `setchar102` vs `setchar14`; seed 15 doc87 cmd117
  `right2 -18205` vs `w2 -18205` (same h; break differs later).  The tenth
  is seed 15 doc1 cmd115 `pop` vs `y0 786432`: TeX wrapup inserts a null
  discretionary after a ligature whose last component is the hyphen char
  (`---` emdash, tex.web:20182), while expand `interp/lig.rs` only does it
  for `Piece::Glyph`; adding `\discretionary{}{}{}` after `---` or removing
  `---` gives SAME.  Verification: 40 par tests default and
  `--no-default-features`, 15 hyphen, 53 box pass; clippy (`-D warnings`)
  both par feature sets clean; wasm32 check both clean; `check-layers.py` 0;
  `tools/trip.py` 72 complaints (floor 72); `py_compile` clean.
  *Status 2026-12-22 (fuzz gaps closed):* `prelum-box` added reserved-tag
  kern subtype helpers (`is_kern_tag`, `kern_tag_at`, `is_explicit_kern`,
  `is_normal_kern`); `prelum-par` now only merges normal kerns in hyphenated
  words, treats explicit kerns as breakpoints/pruned line starts, keeps
  accent/normal kerns, and lets normal kerns precede a glue breakpoint;
  `prelum-expand` emits a null discretionary after a ligature whose last
  component is the hyphen char in horizontal mode.  `paragraph-fuzz.py`
  seeds 5–16 × 100 documents now all report `0 of 100 documents differ`
  (previously 10); `trip` agreement rose 72 → 82 complaints, `etrip` 3833
  transcript lines.  Verified `cargo test --release --locked --workspace
  --no-fail-fast` (all 201 test binaries ok), clippy/wasm for touched crates.
  Remaining residuals are the previously noted expand/CLI/font transcript
  diffs, not paragraph line breaking.
- [ ] **LATEX-06 — Tracing/error/file I/O parity (A8/E4).**
  `\tracingassigns`, error wording/context/recovery, `\read` wrapping, UTF-8
  filenames (`github-0519`), input path semantics (`github-0414/0422`),
  missing trailing output (`tlb-clubpenalty`).  Gate: representative
  base/tools/graphics subsets; `cargo test -p prelum-expand`.
  *Status 2026-12-22 (output subdirectories):* the CLI `FileSink` now creates
  the parent directory of every written name, so `\filecontents` /
  `\openout` names such as `testpath/testcls.cls` work instead of reporting
  "I can't write". New `a_document_creates_a_subdirectory_for_openout`.
  `latex-testfiles --bundle base --file github-0414,github-0422` now passes
  `github-0414:pdftex`; the ledger shrank by one. Remaining: 0414 xetex is
  blocked on the `\@@data@glyphtounicode` everyjob gap (GATE-03), 0422
  transcript still differs, and 0519/clubpenalty subsets remain.
  *Status 2026-12-23 (`\read` blank/EOF line):* `Expander::read_line` gave an
  empty byte source for a blank line or the appended end-of-file line, so the
  lexer never appended the endline character and stored an empty macro
  instead of `\par`.  LaTeX's `load-unicode-data.tex` stops on
  `\ifx\unicodedataline\storedpar`; the empty macro made `\parseunicodedataI`
  scan the rest of `latex.ltx` (including the filehook pop tokens) as an
  argument, producing the two-phase XeTeX format and empty file-name stack.
  Empty reads now go through one empty line (`\par`); regression tests in
  `crates/prelum-expand/tests/io.rs`.  A fresh `latex-xetex.fmt` build has
  zero errors and no file-name stack pop; `build:github-0422:xetex` now passes
  and was removed from `tools/latex-testfiles.baseline`.
  *Status 2026-12-23 (XeTeX format config and native font dirs):* the
  format build ranked the generated dummy `fonttext.cfg` ahead of the test
  support copy in `support/`, so the XeTeX format declared `TU/lmr` and later
  tried to load `lmroman10-regular` without an OTF search path.  Format
  inputs now put support directories first (`extra_first=True`), letting
  `support/fonttext.cfg` define the test's OT1/TU substitution and omit the
  `TU/lmr` default check, while `latex-testfiles` adds the standard
  `fonts/opentype` trees to `--font-dir` for native fonts.  `build:github-0414:xetex`
  now passes; removed from the ledger (along with `github-0422:xetex`).
  Remaining targeted failure: `build:github-0422:pdftex` transcript.  With
  `--pdflatex-format on` it passes (reference `pdflatex` loads
  `pdftexconfig.tex`, so `l3backend-pdftex.def` is loaded and the test removes
  it; the default bare-latex format loads `l3backend-dvips.def` instead,
  which remains in `\listfiles`).  `auto` still leaves base bundles on bare
  latex until the pdfTeX map/file primitives needed by `pdfoutput=1` are in
  place.
  *Status 2026-12-23 (synthetic EOF marker):* the lexer now emits a tracked
  source's synthetic EOF marker as the internal control sequence before
  applying catcodes, instead of tokenizing `\prelumeofsentinelinternal` as
  text.  `\SHOWFILE` (which sets `everyeof=\noexpand` and backslash catcode
  12) no longer leaks the marker into `\message`; `build:github-0424:pdftex`
  and `build:github-0424:xetex` pass and the xetex ledger entry was removed.
  New regression test `rule_success_the_synthetic_eof_marker_is_hidden_after_sanitizing`.
  *Status 2026-12-23 (`\string` of an active CS):* `\string` printed the
  escape before an active character control sequence, so `utf8.def` read
  `u8:` names as `u8:^^c3\^^a4` and `\MakeLowercase` reported invalid UTF-8
  bytes under pdfTeX.  Active control sequences now print as the character
  itself (`sprint_cs` parity); `build:github-0177:pdftex` and `xetex` pass and
  the xetex ledger entry was removed.
  *Status 2026-12-24 (full base sweep):* `latex-testfiles --bundle base
  --no-build-format --record` ran all 1393 base cases with no new failures:
  **891 passed, 502 known failures**, and 536 stale ledger entries were
  removed.  The remaining failures are the transcript/feature gaps below,
  not the old input/font/TU setup.
  *Status 2026-12-24 (full default sweep):* the complete default bundle/config
  set (1785 cases) now reports **1089 passed, 696 known failures**; the
  shrink-order fix removed four further entries after the earlier 159-entry
  ledger shrink.  The time-sensitive `github-1078` hook benchmark
  is within its 0.01 threshold on an unloaded run but is a flaky gate under
  heavy parallel load.
  *Status 2026-12-24 (showbox display/language):* every display formula's
  hlist now carries e-TeX's `dlist` marker even without TeX-XeT, so
  `\showbox` prints `, display`; language tags print as
  `\setlanguage<lang> (hyphenmin <l>,<r>)` instead of leaking the internal
  `\tag...`.  New showbox regression tests; `graphics:mathcolor-03`
  etex/xetex now pass and were removed from the ledger.  `mathcolor-01/02`
  still differ at a math italic-correction kern inside a colored box.
  *Status 2026-12-24 (shrink glue order):* `prelum-box::setting` now picks
  the highest shrink order present (filll, fill, fil, normal), as
  `tex.web:13126` does, instead of normal first.  Updated `spec/box.allium`
  and the order test; full base gate now reports **900 passed, 493 known**,
  removing 9 ledger entries, and `graphics:github-0178:etex` also passes.
  *Status 2026-12-24 (transcript strings, accents and filenames):* the
  accent body now applies `clean_box`'s trivial-box simplification, dropping
  a lone glyph's italic-correction kern while keeping the packed width;
  `graphics:mathcolor-01/02` pass (4 entries removed).  `\write-1` (the
  log-only pseudo-stream) no longer resets the terminal offset, so the next
  `\message` separates itself as TeX does; `braces-compat-01`,
  `filehook-013-apdf155` and `github-0776b` pass.  XeTeX image failures now
  use XeTeX's `Unable to load picture or PDF file '...'` diagnostic and help;
  `github-0178:xetex` and `utf8-filenames-002:xetex` pass.  Internal token
  strings (`\detokenize`, `\meaning`, `\string` and primitive filenames)
  preserve raw bytes/Unicode scalars, CLI file lookup falls back to raw
  Latin-1 paths, error context decodes UTF-8 under XeTeX, and XeTeX missing
  characters print `("HEX)`/`(U+....)`; `github-0519` and
  `utf8-filenames-001` pass for etex and xetex.  Full default sweep now
  reports **1114 passed, 671 known failures** (25 entries removed since the
  previous sweep); the graphics bundle is 63 passed with only
  `tlb-clubpenalty-001:xetex` known.
  *Status 2026-12-24 (lastskip glue spec and explicit math kern):*
  `scan_glue` now recognizes `\lastskip` as a whole glue specification, so
  LaTeX's output routine keeps the stretch order, removes the trailing `\vfil`,
  and reinserts `\vskip -\dp` before it; `mlist_to_hlist` keeps explicit
  `\kern` items tagged with `KERN_TAG_EXPLICIT` (`\kern0pt` prints
  `\kern 0.0`).  Full default sweep now reports **1238 passed, 547 known
  failures** and removed 124 ledger entries (including both engines of
  `amsmath:github-0126` and the output-box glue-set cluster).
  *Status 2026-12-24 (relax before boxes and ligature boundary):*
  `scan_box` now skips `\relax` tokens as TeX does, so a rollback that turns
  `\color@vbox` into `\relax` no longer breaks float boxes;
  `tlb-fltrace-000` passes.  A ligature/kern instruction no longer counts as
  a boundary hit in `set_word`, fixing the `(ligature '')` transcript;
  `tlb-utf8-dec-cp1252-2017:pdftex` passes.  Full default sweep reports
  **1265 passed, 520 known failures**, removing 27 ledger entries.
  *Status 2026-12-24 (indent in horizontal mode):* `\indent` inside an
  hbox now follows `indent_in_hmode`, appending a null box of width
  `\parindent` and resetting the space factor (also `\noindent` in math
  mode is covered by the same dispatch);   `build:github-0271` passes for
  pdftex and xetex.  Full default sweep reports **1277 passed, 508 known
  failures** (12 entries removed).
  *Status 2026-12-24 (transcript marker parity):* `compare_log` now follows
  l3build's log normalization: lines before the exact `START-TEST-LOG` line
  are discarded, and a log without the marker compares as an empty
  transcript, so compile-only tests with a zero-byte `.tlg` pass.  Added a
  unit test for both empty and non-empty expectations and removed 13 ledger
  entries (`tlb-filecontents-001`, `tlb2649`, `tlb3104`, `github-0379`,
  `github-1770`, `tlb-binom-02`, `github-0173`).  Full default sweep reports
  **1290 passed, 495 known failures**.
- [x] **LATEX-07 — e-Trip transcript parity after ligature fix.**
  After line 94, the next gaps are kern subtype display
  (normal vs explicit: `\kern3.0` vs `\kern 3.0`, requiring a `Node::Kern`
  subtype), `\marks` bad-register diagnostics, and the remaining
  show/transcript differences (currently 2473 vs 3836 normalized lines,
  2341 differing positions).  Gate: `python3 tools/etrip.py`; track line
  frontier as fixes land.
  *Status 2026-12-22:* e-Trip frontier advanced from normalized line 116 to
  **line 610** (lines 1-609 match with
  `max_print_line=72 half_error_line=32 error_line=64 python3 tools/etrip.py
  --cli target/release/prelum`; the widths come from `etrip/texmf.cnf` and
  the tool does not set them itself).  Fixed in `prelum-expand`: kern
  subtype printing via reserved Tag markers (normal font kern `\kern3.0`,
  explicit/accent `\kern 3.0`, accent suffix ` (for accent)`, accent kerns
  tagged, discretionary lists accept kern tags); display math `, display`
  marker and TeXXeT `\beginM`/`\endM` + kerns from
  `\predisplaydirection`; `\lastnodetype` for math lists (noads = 15,
  empty = -1); `\inputlineno` inside `\write` isolation; `\tracingifs`
  entry/delimiter lines; e-TeX `reassigning` no-save and tracingrestores
  stop-at-zero; Bad register/interaction wording and help; group metadata
  stack with `\tracinggroups`, `\currentgrouptype` codes (adjusted hbox,
  insert/vadjust, vcenter, math choice/left/shift) and annotated
  `\showgroups` (box context/packaging, branch counters, alignment state);
  output routine consumes its opening brace in `scan_left_brace` instead of
  opening an extra simple group; `\protected`/`\unexpanded` through
  `\bgroup` and scan_tokens brace rules; tracingmacros ordering and
  `tracingonline` no longer clearing the log copy; deferred
  `\openout`/`\write`/`\closeout` whatsits shown and run in ship order.
  Gates: `python3 tools/trip.py --cli target/release/prelum` -> 72
  complaints agree (floor 72); `cargo test --release -p prelum-expand` 70
  targets pass (new `tests/latex07.rs` 10 tests; discretionary/lastbox/lists
  tests account for kern Tag metadata and e-TeX reassigning; io tests use
  `\immediate` where they expect direct stream effects); clippy
  `-D warnings` clean; wasm32 check clean; `tools/check-primitives.py` 258
  known gaps nothing new.  Remaining gap at the gate: normalized line 610 is
  `Memory usage before: 52&185; after: 36&179; still untouched: 1671` from
  `tracingstats=4` ship-out accounting, which `tools/etrip.py`'s NOISE list
  does not filter (unlike upstream `etriptest.test`, which treats memory
  stats as diff noise); prelum does not emulate TeX allocator counters, so
  the gate stops there without a tools/ edit.  Ignoring memory-stat lines,
  the next genuine mismatch is at `(etrip.out)` vs
  `(./etrip.out) ( Warning: ...)`: relative opened-file display lacks `./`,
  `\tracingnesting` different-file group/conditional warnings are missing,
  and the `\scantokens`/`\tracingscantokens`/`\readline`/`\everyeof`
  section after line 604 diverges (file-ended-in-definition and warning
  context recovery).  Follow-up (tools): `tools/etrip.py` now sets the
  e-Trip `max_print_line=72/half_error_line=32/error_line=64` environment
  widths, resolves `--cli` to an absolute path, and filters upstream
  `Memory usage before:` noise like `etriptest.test` (2 tests); the gate now
  stops at normalized line 610 `(etrip.out)` vs `(./etrip.out) (`.  Checkbox
  stays open for those and later sections (`\marks` sparse arrays
  diagnostics, etc.).  No lock edits; no commits.
  *Status 2026-12-22 (e-Trip transcript parity complete):* Front-line
  frontier: **complete (3833/3833 normalized lines, 0 remaining e-Trip
  gaps)**.  `python3 tools/etrip.py --cli target/release/prelum` reports
  `ok   etrip: 3833 transcript lines match etrip.log`.  Fixed the remaining
  sections: e-TeX saved hyphenation codes (`\savinghyphcodes`) for pattern
  words and `\hyphenation` exceptions, ini trie transition, transparent
  empty ligatures, boundary-ligature pre-break text, and retained
  discretionary nodes; saved discards and LR/RL hyphenation with direction
  marker breakpoints; penalty arrays (`\ETC.` tracing display,
  `\interlinepenalties` reset in `normal_paragraph`, paragraph-global line
  numbering); deferred page contributions with TeX build_page triggers,
  contribution ordering and kern Tag preservation through `\vsplit`/page
  discards; showbox/showlists recent contributions.  Updated stale test
  expectations (`io`/`latex02`/`latex04` `./` file traces, void `\wd`,
  showlists spacefactor, unbox recent contribution).  Gates: release build,
  e-Trip full transcript match (3833 lines), trip 72 complaints agree (floor
  72), `cargo test --release -p prelum-par` and `-p prelum-expand` pass,
  clippy `-D warnings` clean, wasm32 check clean,
  `check-primitives.py` 258 known gaps nothing new, `check-layers.py` 0
  problems.  Checkbox stays open per LATEX-07 convention; no commits.
- [ ] **PDF-01 — `prelum-pdf` M8a geometry/object layer (reuse-first).**
  New crate over `prelum-scene`: use `torcular-syntax`/`typographia/lopdf`
  for object model/xref/serialization (no private object layer), same-org
  image fork/decoders where applicable; keep only Scene→PDF mapping, sp→bp +
  single page flip, Rect/Path/Clip/Image/Shading/Tiling/PageBreak, outline
  text via `Glyphs`, `-T pdf` CLI feature.  Gate: `qpdf --check`, double-run
  byte identity, `torcular render` vs SVG at 0.05% tolerance (fix stale
  `TORCULAR` path in `tools/svg-pixels.py`), multi-page doc.
  *Status 2026-12-21:* M8a implemented and refactored to reuse-first:
  `object.rs` is a thin helper over `torcular-syntax` (no private serializer/
  xref); PNG decode uses `typographia/image` (pure-Rust feature set), JPEG is
  raw DCT passthrough; `README.md` records the reuse map. 6 unit + 19
  integration + CLI pdf tests pass, wasm check passes, external pdfinfo/mutool/
  pdftoppm/Torcular smoke tests pass.  `tools/pdf-svg-parity.py` added (SVG vs
  PDF pixel gate at 0.05%/8-255 with torcular/poppler/mupdf, visible SKIP,
  JSON report, unit tests; fixed `svg-pixels.py` `first_page` TypeError).
  Shape fixture: poppler and mupdf give 0 differing pixels; torcular renderer
  differs on 165 edge pixels (0.0318% of page pixels, within the 0.05% gate;
  1px antialias/edge offset) while PDF ink matches, so the ladder passes.
  Text fixture note: host resvg 0.50 does not render the embedded WOFF2
  `@font-face` (blank SVG pixmap), and Inkscape's limited font-face support
  shifts metrics 2–3px, so text-page parity emits a visible SKIP pending a
  WOFF2-capable SVG rasteriser or installed font.  Remaining: run the parity
  gate over the fixture set (including text/font pages) and qpdf check (qpdf
  not installed locally); tiling/multi-page smoke covered.
  *PDF parity matrix (2026-12-22):* bounded matrix in
  `/tmp/deveco/pdf-parity-matrix` using private CLI copy
  `/tmp/deveco/prelum-pdf-parity` and `tools/pdf-svg-parity.py --page N`
  (0.05%/8-of-255 unchanged): `multipage` pages 1–2 pass 0/3125000
  differing pixels on poppler/mupdf/torcular; `oracle` baseline passes
  0/6250000 on all three via `tools/pdf-oracle.py`. Fixtures
  `/tmp/deveco/pdf-parity-matrix/fixtures/*.tex`, outputs
  `/tmp/deveco/pdf-parity-matrix/out/<fixture>/`, JSON reports
  `/tmp/deveco/pdf-parity-matrix/reports/<fixture>-page<N>-<renderer>.json`,
  summary `/tmp/deveco/pdf-parity-matrix/summary.{json,txt}`.
- [ ] **PDF-02 — M8b fonts, transparency, metadata.**
  Type1 whole-program `/FontFile` + `/Encoding` + `/Widths`, TJ pinning,
  ExtGState `/ca`/`/CA`/`/BM`, Form/Group `/Group`, `Mask` `/SMask`, shading/
  tiling patterns, `/Info`/`/ID` deterministic/omitted.  Gate: text chapters
  0.05%, `pdftotext` returns document text, transparency blocks.
  *Status 2026-12-22:* M8b implemented in `prelum-pdf` and the CLI `pdf`
  feature.  `Fonts::type1_program` exposes whole Type 1 programs (PFB/PFA);
  `src/font.rs` makes the headerless clear+binary `/FontFile` stream
  (`Length1`/`Length2`, like pdfTeX), descriptor metadata and TFM-derived
  `/Widths`; `/Encoding` differences follow the program/effective encoding;
  text emits `BT`/`Tf`/`Tm`/`TJ` with per-glyph advance/offset pinning and
  falls back to outlines for virtual/OpenType/unencoded runs.  `/Info`
  (constant Producer), omitted `/ID`, no dates.  10 unit + 29 integration +
  3 CLI pdf tests pass in release; wasm32 check and `check-layers.py` pass.
  External: `pdftotext` returns `A B fi`, `pdffonts` shows embedded Type 1
  `CMR10` (whole program, no subset), mutool/Ghostscript/torcular render; the
  text fixture's text region matches pdftex's PDF at 0/12803 differing pixels
  (600 dpi, poppler and mupdf); opacity/blend and fading fixtures match
  pdflatex's PDF at 0.006%/0.14% (poppler) and 0.003%/0.00% (mupdf) over the
  ink box.
  Remaining: run the full text-chapter and `tikz-transparency/019-027`
  corpus gates once the pgf corpus is generated; qpdf unavailable locally.
  *PDF parity matrix (2026-12-22):* `path-stroke` (poppler/torcular 0,
  mupdf 0.03678%), `clip` (0.01998% all), `opacity` (0 all), `blend`
  (0 all), `shading` (0 all), `images` PNG+JPEG (0 all) and `type1-text`
  (`--outlines` SVG vs embedded Type 1 subset `RLRHHD+CMR10` with
  `--pdf-compress=on --pdf-version=1.4 --pdf-title=... --pdf-author=...`:
  0.02494%/0.02102%/0.02378%) pass; fixtures/reports under
  `/tmp/deveco/pdf-parity-matrix/{fixtures,reports}/...`.
  Failure recorded: `pattern` tiling fixture fails all three renderers on
  ink-box edges (`SVG (0,0,2499,2499)` vs poppler `(0,0,1875,2499)` and
  mupdf/torcular `(0,625,1874,2499)`; reports
  `/tmp/deveco/pdf-parity-matrix/reports/pattern-page1-<renderer>.json`,
  diff artifacts in `.../pattern-page1-<renderer>-artifacts/`). Tile
  geometry/black-pixel count matches (1,562,500 px, same sampled grid);
  the failure is resvg page-border antialias fringe plus poppler/mupdf
  pattern-edge antialiasing, not a PDF pattern-matrix bug; thresholds
  unchanged.
  *Status 2026-12-22 (pdfTeX coordinate alignment):* Removed the
  top-down page flip from `prelum-pdf`; content is now emitted in PDF's
  bottom-up page space with pdfTeX's 3-decimal page boxes and 4-decimal font
  sizes.  `prelum-scene` quantizes absolute PDF literal origins to
  `\pdfdecimaldigits` (3) before emitting deltas; `prelum-cli` feeds TFM
  widths so Type 1 `/Widths` covers undrawn codes in `FirstChar..LastChar`.
  Result: same-renderer PDF-vs-PDF pixel comparison is **0 differing pixels**
  for all 10 pdfTeX package-matrix documents including beamer (was 53 px),
  and pdftex `--compare log` is 10/10.  Added `pdf_whatsit` origin
  regression and `type1_widths_fill_unused_codes_from_tfm_metrics`; updated
  PDF golden digest/expectations.  Remaining: xetex/luatex/microtype format
  blockers and SVG-vs-PDF hinting delta in default matrix pixel mode.
- [ ] **PDF-03 — M8c subsetting/Type0/links/outlines/compression.**
  Type1 subsetting, OpenType/CFF `/Type0`+`/Identity-H`+`/FontFile3`,
  `/ToUnicode` (adapt Torcular helpers with NOTICE attribution), `Op::Link`/
  annotation scene opcode, outlines, optional Flate, PDF version controls.
  Gate: `pdffonts`, `qpdf --json` `/Annots`/`/Dest`/`/Outlines`/`/Info`,
  subset size check.
  *Status 2026-12-22:* M8c PDF behaviour implemented in `prelum-pdf` plus
  CLI wiring: `src/subset.rs` keeps only `.notdef` + used Type 1
  CharStrings, rewrites `/FontName`/`/Encoding`, re-encrypts eexec,
  updates `Length1`/`Length2` and uses a deterministic six-letter
  `<TAG>+Name` subset tag (whole-program fallback when unsafe);
  `src/opentype.rs` reads sfnt metadata and writes `/ToUnicode` CMaps;
  `src/sfnt.rs` adds glyph-id-preserving CFF and TrueType subsetting
  (`<TAG>+Name` deterministic tag on Type0/CIDFont/FontDescriptor;
  `.notdef` + used glyphs kept, unused CFF CharStrings become `endchar`,
  unused `glyf`/`loca` entries become empty, composite components are
  pulled into the kept set; CFF Top DICT rebuilt with updated offsets,
  charset/Encoding/Private/local Subrs preserved, global Subrs/strings
  untouched; required sfnt tables kept, `cmap`/layout tables dropped,
  table checksums and `head.checkSumAdjustment` rebuilt). Whole-program
  fallback when OS/2 `fsType` bit 8 forbids subsetting, CFF is CID-keyed
  (ROS/FDArray/FDSelect), or the program shape is unsafe; CFF stays in an
  OpenType container (`/FontFile3 /Subtype /OpenType`, no bare
  `/CIDFontType0C`). `Fonts::{open_type_program, open_type_glyph_id,
  open_type_glyph_name}` drive Type 0 embedding — CFF `/CIDFontType0` +
  `/FontFile3 /OpenType`, TrueType `/CIDFontType2` + `/FontFile2` +
  `/CIDToGIDMap /Identity`, `/Identity-H`, `/W` from layout advances,
  `/ToUnicode` from provider glyph names.
  `write_with`/`WriteOptions` adds deterministic Flate, version control
  (1.0–1.7, 2.0), info metadata, `/Lang`, link annotations (`/Annots`,
  `/Subtype /Link`, `/Border`, `/Rect`, `/A /URI` or `/Dest`) and nested
  outlines (`/Outlines` tree with `/Dest`); annotations/outlines use this
  additive API instead of a scene `Op` because `prelum-svg` matches `Op`
  exhaustively. Verified: 17 unit + 38 integration tests pass in release
  (`cargo test --release --locked -p prelum-pdf`), wasm32 check passes,
  `check-layers.py` 0 problems; the `prelum-font-otf` dev-dependency
  parses each subset and matches the original outlines, advances and
  glyph names (including subr-using CFF glyphs and TrueType composite
  components); measured subsets: `lmmono12-regular.otf` 63012 → 28112
  bytes (44.6%), Fonetika TTF 7456 → 2428 bytes (32.6%), composite Roboto
  TTF 22116 → 2448 bytes (11.1%); `pdftotext`/`pdffonts`/`mutool`/`pdfinfo`
  checks pass (`BHZWIA+LMMono12-Regular CID Type 0C (OT) Identity-H yes
  yes yes` → `ABfi`; `XRFWZK+FonetikaDaniaIwonaeRegular CID TrueType
  Identity-H yes yes yes` → `ABfi`; Type 1 `RLRHHD+CMR10` → `A B fi`);
  `tools/pdf-svg-parity.py` shape fixture 0/517713 differing pixels on
  poppler, mupdf and torcular. The CLI `-T pdf` path now exposes the
  `WriteOptions` controls: `--pdf-compress=on|off`/`--no-compress-pdf`,
  `--pdf-version=1.4|1.7|2.0`, `--pdf-title`/`--pdf-author`/`--pdf-subject`/
  `--pdf-keywords`/`--pdf-creator` and `--pdf-language` (defaults compressed,
  1.7; invalid values are usage errors); `cargo test --release -p prelum-cli
  --features pdf` and `check-layers.py` pass. Remaining: scene/CLI authoring of
  links/outlines (`Op::Link` needs coordinated prelum-scene/prelum-svg
  work), CLI xetex pdf test still expects the untagged
  `/BaseFont /LMMono12-Regular` (needs the subset-tag assertion, out of
  scope here), CID-keyed CFF / bare `/CIDFontType0C` subsetting
  (whole-program fallback), full corpus gates, and qpdf `--json`
  verification (qpdf not installed locally; tests self-skip).
  *PDF parity matrix + tooling (2026-12-22):* `xetex-otf`
  (`lmmono12-regular.otf` CFF Type 0 subset `OUJIUL+LMMono12-Regular`) vs
  `--outlines` SVG passes poppler 0.02355%, mupdf 0.02368%, torcular
  0.02794%; `type1-text` exercises PDF-03 compression,
  `--pdf-version=1.4`, `/Info` Title/Author (header `%PDF-1.4`,
  `FlateDecode` streams, `pdffonts` Type 1 subset). `tools/pdf-svg-parity.py`
  gained optional `--page N` (multi-page comparison via per-page renderer
  commands) and JSON output for visible SKIP (`--json` written on missing
  input/renderer skip, exit 43); `tools/tests/test_pdf_svg_parity.py`
  covers page extraction/commands/skip JSON. `python3 -m py_compile` and
  `python3 -m unittest tools/tests/test_pdf_svg_parity.py
  tools/tests/test_pdf_oracle.py` pass (12 tests); `check-layers.py` 0
  problems. Full matrix results/paths recorded in PDF-01/PDF-02 statuses.
- [ ] **PDF-04 — Implement missing `\pdf*` primitive groups (117).**
  Wire PDF/image/graphics/text/font/link/annotation primitives to `prelum-pdf`
  and scene; shrink `tools/primitives.baseline`; gate with
  `tools/pdftex-tests.py` + per-primitive comparison to pdflatex.
  *Status 2026-12-22 (matrix PDF primitives + scene whatsit pipeline):*
  Implemented the 31 baseline primitives the pdftex matrix docs call:
  `\pdfsave`, `\pdfrestore`, `\pdfsetmatrix`, `\pdfliteral`, `\pdfcolorstack`,
  `\pdfcolorstackinit`, `\pdfdest`, `\pdfstartlink`, `\pdfendlink`,
  `\pdfannot`, `\pdfoutline`, `\pdfcatalog`, `\pdfinfo`, `\pdfobj`,
  `\pdfximage`, `\pdfrefximage`, `\pdflastobj`, `\pdflastannot`,
  `\pdflastlink`, `\pdfretval`, `\pdflastximage`, `\pdflastximagepages`,
  `\pdflastximagecolordepth`, `\pdffontexpand`, `\pdfnoligatures`,
  `\pdffontsize`, `\pdflinkmargin`, `\pdfdestmargin`, `\pdfpagesattr`,
  `\pdfpageattr`, `\pdfpageresources` (last four as masked DimenPar/ToksPar);
  `tools/primitives.baseline` shrank by 31 to 207 known gaps, checker ok.
  `prelum-box::pdf_whatsit` carries internal PDF save/restore/matrix/literal/
  colorstack whatsits in `Node::Special` under a private NUL prefix so no new
  `Node` variant reaches non-owned walkers; `prelum-expand` records PDF state
  (`PdfState`: objects/catalog/info/ximage/font expansion/no-ligature maps)
  and emits `DiagnosticKind::PdfBackend` errors; `prelum-scene` runs a
  separate `pdf_gs` interpreter with PDF origin/CTM/no-ligature/color-stack
  state and applies it to text/rule/color ops; `prelum-pdf` rounds colour
  components to the shortest decimal that round-trips 8-bit values.  Remaining:
  catalog/info/objects/outline/link/annot data is recorded only, not written
  into PDF objects/annotations; `\pdfximage` records metadata only (no image
  embedding); `\pdffontexpand`/`\pdfnoligatures` recorded not applied;
  xform/refobj/fontattr/includechars/copyfont/xformname/ximagebbox and other
  baseline names remain; PDF `/Widths` for unused codes in FirstChar..LastChar
  still use Type1 program widths (reference uses TFM widths, rounded to one
  decimal) and reference coordinate/stroke quantization differs slightly.
  Regression tests: `crates/prelum-expand/tests/pdf_primitives.rs` (10 tests:
  colorstack numbering/modes, `\pdffontsize`, object reserve/use/retval,
  ximage geometry, font expansion clamping and error, no-ligatures, catalog/
  info, margin dimens, whatsit building);
  `crates/prelum-scene/tests/pdf_whatsit.rs` (3 tests: setmatrix/restore on
  text, literal colour + colorstack push/pop on text colour, path colour).
  Verified: `cargo test --release -p prelum-box -p prelum-expand
  -p prelum-scene -p prelum-pdf`, clippy `--all-targets --no-deps -- -D
  warnings`, locked wasm32 check, `python3 tools/check-layers.py` (0),
  `python3 tools/check-primitives.py` (207 known gaps, nothing new).
  *Status 2026-12-22 (baseline shrink):* `check-primitives --bless` found
  `pdfinfoomitdate`, `pdfsuppressptexinfo` and `pdftrailerid` implemented but
  still listed; the baseline shrank by three to **200 known gaps** and the
  checker now reports `ok: 200 known gaps, nothing new`.
  *Status 2026-12-24 (font-map primitives):* `\pdfmapfile` and
  `\pdfmapline` now scan their token list, add file/line entries to
  `PdfState.map_lines`, and the CLI merges those lines into the PDF/SVG font
  map after the run.  `tools/primitives.baseline` shrank to **198 known gaps**;
  `pdf_map_commands_record_file_and_line_entries` covers file and `+` line
  forms.
  *Status 2026-12-30 (parameter, escape and extension primitives):*
  closed 51 of the 65 remaining names, shrinking `tools/primitives.baseline`
  from 65 to **14 known gaps** (pdftexdir 516/546 implemented).  Added:
  pdfTeX's PDF configuration integers (gamma/image gamma/hicolor/apply
  gamma, draftmode, unique resname, pagebox/inclusion options, tracing,
  gen-to-unicode, inclusion copy font, warning suppressors, omit
  charset/infodict/procset, ptex-underscore, movechars) with pdftex.web
  defaults (gamma 1000, imagegamma 2200, hicolor 1) and the
  `pdfoptionpdfminorversion` alias of `pdfminorversion`; dimension parameters
  (`pdfpxdimen` = `one_bp` 65782, line-height overrides default
  `ignore_depth`, `pdfthreadmargin`); the `pdfpkmode` token parameter; the
  four byte converters (`pdfescapehex`/`name`/`string`/`unescapehex`,
  `utils.c` spelling on 8-bit bytes); `pdfinsertht`; state directives
  (`pdfnames`, `pdftrailer`, `pdffontattr`, `pdfincludechars`,
  `pdfglyphtounicode`, `pdfnobuiltintounicode`, `pdfspacefont`); and the PDF
  marker whatsits (`pdfinterwordspaceon/off`, `pdffakespace`,
  `pdfrunninglinkoff/on`, `pdfsnaprefpoint`, `pdfsnapycomp` clamped 0..1000,
  `pdfendthread`) through `PdfWhat::Extension`, printed by `\showbox` and
  ignored by the scene walker.  Tests: `tests/pdf_params.rs`
  defaults/restore/alias/pkmode and `tests/pdf_primitives.rs` escapes,
  insert height, directives and markers.  Verified `cargo test -p prelum-box
  -p prelum-scene -p prelum-expand` (1519 passed), clippy/wasm,
  `check-primitives.py` (14 gaps, nothing new), `pdftex-tests.py` 4/0
  (+4 fixture skips), default latex-testfiles 1785/0 and config-TU 38/0.
  Remaining 14: xform/refobj/thread families, pdffontname/pdffontobjnum/
  pdfpageref/pdfxformname/pdfximagebbox, pdfsnapy, pdfcopyfont and
  pdftexbanner (all closed by the next status entry).
  *Status 2026-12-30 (final 14 pdfTeX primitives):* closed every remaining
  pdfTeX name: `tools/primitives.baseline` is now empty and
  `check-primitives.py` reports pdftexdir **546/546**, 0 known gaps overall.
  Added `pdffontname`/`pdffontobjnum` (shared lazy font-object table),
  `pdfpageref`, `pdfxformname`, `pdfximagebbox` (PDF page box recorded in
  `PdfXImage.bbox`), `pdftexbanner`, `pdflastxform`, `pdfcopyfont` (aliases
  LuaTeX's `\copyfont` handler), `pdfxform`/`pdfrefxform` (forms stored in
  `box_resources` with `xform_names`; `PDF_REFXFORM_TAG` prints
  `\pdfrefxform(h+d)xw` in `\showbox` and makes the scene draw the form),
  `pdfrefobj`, `pdfsnapy` (glue-carrying extension marker), and
  `pdfthread`/`pdfstartthread` (num/name identifiers); `PdfWhat` gains
  `RefObj` and `Thread`, ignored by the scene walker.  Tests: six new
  `tests/pdf_primitives.rs` cases and a scene form-rendering case.  Also
  fixed the harness format cache to key on input-dir order
  (`format_inputs_stamp`), because config-TU and other configs share
  `latex.fmt` and a TU-built format made non-TU bundles fail spuriously:
  `tools/tests/test_latex_testfiles.py` gained
  `test_format_inputs_match_tracks_input_order` (279 tools tests).
  Verified: workspace tests green, default latex-testfiles 1785/0,
  config-TU (with `--luatex`) 38/0, firstaid 51/15, cyrillic 2/0,
  latex-lab 255 new failures, pdftex-tests 4/0 (+4 fixture skips),
  clippy/wasm/layers clean.
- [ ] **PDF-05 — Graphics/image engine path (B4/C6/J11).**
  PNG/JPEG/PDF inclusion, EPS/PS driver messages, UTF-8 filenames,
  `\XeTeXpicfile`/`\XeTeXpdffile` + XDV image opcode, image corpus gate.
  *Status 2026-12-22 (direct PNG/JPEG psfile + epsfile):* In `micro-gs`,
  image file placement now accepts direct PNG/JPEG bytes (magic + IHDR/SOF
  dimension parsing) alongside Photoshop-style EPS wrappers.  Direct images
  use native pixel dimensions at 72 dpi (one pixel = one big point) when no
  box or `rwi`/`rhi` is given, keep `interpolate=false`, and preserve explicit
  box/`rwi`/`rhi`/CTM geometry; EPS wrapper geometry is unchanged.  Malformed
  headers and invalid ASCII85/Magick dimensions are rejected safely without
  panics.  In `prelum-scene`, the direct special parser now recognizes both
  `psfile=` and `epsfile=` case-insensitively while `ps:` parameter handling
  still extracts both names.  Added 6 micro-gs unit tests and 6 scene image
  tests (`crates/prelum-scene/tests/images.rs`) for raw PNG/JPEG, native
  dimensions, explicit box/scale/transform, EPS wrappers, top-level epsfile,
  and malformed files.  `cargo test --release -p micro-gs -p prelum-scene`
  passes (54 micro-gs unit + 6 scene images + 3 layout + 10 patch + 26 scene
  + 1 doctest), clippy `--all-targets --no-deps -- -D warnings` clean,
  wasm32 check clean for both crates, `check-layers.py` 0 problems.
  `tools/image-corpus.py`/`images.baseline` were left untouched per scope;
  after rebuilding the CLI, re-record expected to clear
  `special:psfile-raw` and `special:epsfile-eps` (leaving 4 pdfTeX primitive
  fixtures + `special:xetex-picfile` = 5 known failures and 4 passing probes).
  Remaining: pdfTeX image/PDF primitives (`\pdfximage` etc.), XeTeX native
  image primitives, and pixel-level image corpus checks.
  *Status 2026-12-22 (PDF page inclusion in `prelum-pdf`):* Added
  `crates/prelum-pdf/src/pdf_image.rs`: `image::is_pdf` / `pdf_image::is_pdf`
  detect `application/pdf`, `application/x-pdf`, or `%PDF-` magic within the
  first 1024 bytes (magic takes precedence over other mimes), and
  `Renderer::draw_image` routes those bytes to
  `pdf_image::embed_page(&mut Document, &[u8]) -> Result<ObjectId, Error>`.
  The source is loaded with `torcular_syntax::LazyDocument::open_bytes` plus
  page `page_document` closure; page 1 only is extracted. Encrypted sources
  (including empty-password and password-required cases) return
  `Error::UnsupportedImage { mime: "application/pdf" }`; malformed/empty/no-page
  PDFs, invalid boxes, bad content streams/filters, or missing referenced
  objects return `Error::InvalidImage` without panicking, and content decode
  is bounded by `DEFAULT_MAX_DECOMPRESSED_SIZE`. The Form uses the source
  MediaBox/CropBox (CropBox intersected with MediaBox when both are valid) as
  `/BBox` plus a `/Matrix` normalizing that box to the unit square, copies
  inherited `/Resources`, `/Group`, nested XObjects/patterns/shadings/fonts/
  ExtGState/streams via a deterministic key-sorted deep copy that renumbers
  source objects above the destination `max_id` (avoiding collisions and
  preserving stream filters/raw data), and is emitted at the existing
  `Op::Image` placement CTM as `/X1 Do` while incrementing
  `Report::images`. Repeated inclusions duplicate deterministically; no
  cross-inclusion sharing cache. Added unit detection test plus 3 integration
  tests in `crates/prelum-pdf/tests/pdf.rs`:
  `pdf_pages_are_included_as_form_xobjects_with_resources` (compressed source
  containing rules/path/shading/image/text; asserts `/Subtype /Form`,
  `/FormType 1`, `/BBox [0 0 50 50]`, `/Matrix`, `/XObject`, nested
  `/Subtype /Image`, `/Font`, `/Shading`, `/ExtGState`, byte determinism,
  fallback magic with `application/octet-stream`, compressed destination
  determinism, qpdf check, pdftotext `AB`, pdftoppm PNG),
  `pdf_inclusion_selects_the_first_page_of_a_multi_page_source` (50x50 page 1
  chosen over 100x100 page 2; pdftotext `A`),
  `malformed_and_encrypted_pdfs_are_errors` (empty/malformed/no-page input is
  `InvalidImage`, encrypted input is `UnsupportedImage`/`InvalidImage`).
  Verified `cargo test --release -p prelum-pdf` (18 unit + 1 golden + 42
  integration pass), clippy `--all-targets --no-deps -- -D warnings` clean,
  `cargo check --locked --target wasm32-unknown-unknown -p prelum-pdf` clean,
  and `python3 tools/check-layers.py` 0 problems. Remaining gaps: no
  `Op::Image` page-selection convention so non-first pages are not selectable;
  source `/Rotate` and `/UserUnit` are not applied; annotations/AcroForm and
  tagged structure are not copied; no dedupe cache for repeated PDFs;
  `\XeTeXpdffile`/`\XeTeXpicfile` XDV and pdfTeX `\pdfximage` primitive paths
  plus the image corpus gate remain outside this crate scope.
  *Status 2026-12-22 (bounded PDF psfile/epsfile placement):* Added
  `crates/micro-gs/src/pdf.rs` with `pdf::page_dimensions(&[u8]) -> Option<(f64, f64)>`:
  a bounded no-dependency PDF reader (1024-byte `%PDF-` header window, object
  cap 65536, value depth 32, container cap 4096, node budget 65536, page-tree
  depth 64/page cap 4096) that selects page 1 through Catalog/Pages/Kids,
  parses page or inherited MediaBox/CropBox including indirect references,
  intersects both boxes when present, and falls back to 72x72bp for a valid
  PDF whose box cannot be parsed (for example objects hidden in compressed
  object streams).  Obvious malformed input, no-page documents, and encrypted
  PDFs (`/Encrypt` in trailer/xref stream) are rejected gracefully without
  panics; no declared lengths drive allocations.  In `micro-gs`, `Raster`
  dimensions are now `f64` big points; `raw_raster`/`image_info` detect direct
  `%PDF-` bytes after PNG/JPEG and emit the original bytes with mime
  `application/pdf`, `direct=true`, and `interpolate=false`.  Existing
  `place_file` and `setspecial` paths preserve explicit box/`rwi`/`rhi`/CTM
  geometry.  In `prelum-scene`, `src/codec.rs` now accepts `application/pdf`
  in `Op::encode`/`Op::decode`, and top-level case-insensitive
  `psfile=`/`EPSFILE=` already route through `special_file`/`place_file`.
  Added 5 micro-gs tests (raw PDF dimensions/bytes, inherited MediaBox plus
  CropBox, explicit rwi/rhi and box+scale, 72bp fallback, malformed/encrypted)
  and 7 scene image tests (`crates/prelum-scene/tests/images.rs`: top-level
  psfile PDF, top-level EPSFILE PDF with CropBox, explicit rwi/rhi, `ps:`
  explicit box+scale, 72bp fallback, codec roundtrip, malformed/encrypted).
  Verified `cargo test --release -p micro-gs -p prelum-scene` passes (59
  micro-gs unit + 13 scene images + 3 layout + 10 patch + 26 scene + 1
  doctest), clippy `--all-targets --no-deps -- -D warnings` clean, wasm32
  check clean for both crates, `check-layers.py` 0 problems.  Embedding of
  this `Op::Image` is covered by existing `prelum-pdf` PDF tests; no
  cross-crate test was added because `prelum-pdf` depends on `prelum-scene`.
  Remaining gaps: pdfTeX image/PDF primitives (`\pdfximage`,
  `\pdfrefximage`, `\pdfobj`, ...), XeTeX `\XeTeXpicfile`/`\XeTeXpdffile`
  and XDV page/image opcode or `Op::Image` page selection (page 1 only; no
  non-first-page convention), compressed object-stream MediaBox parsing in
  micro-gs (currently 72x72 fallback), and `/Rotate`/`/UserUnit` handling.
  Tools/`images.baseline` and CLI were left untouched per scope; rebuilding
  and re-recording the J11 corpus remains to clear the raw/epsfile probes.
  *Status 2026-12-22 (J11 PDF probe and baseline re-record):* Extended
  `tools/image-corpus.py` to 10 cases with `special:psfile-pdf`, using a
  generated deterministic one-page 12x8bp PDF (`tiny_pdf()`, no external
  fixture) placed by `\special{psfile="tiny.pdf" rwi=400 rhi=400}`.  The
  probe checks DVI keeps the `psfile=` special, `-T pdf` embeds a
  `/Subtype /Form` XObject (or image XObject), and `-T svg --outlines`
  contains `<image>` with `data:application/pdf;base64,` (decoded bytes equal
  `tiny.pdf`).  With `target/release/prelum` (lua+pdf), full
  `python3 tools/image-corpus.py --cli target/release/prelum` reports
  `5 passed, 5 known failures`: passing `special:psfile-eps`,
  `special:psfile-raw` (PNG and JPEG each produce `/Subtype/Image`),
  `special:psfile-pdf`, `special:epsfile-eps`, and `special:xdv-image`;
  remaining known failures are `pdftex:jpgcopy`, `pdftex:pdfimage`,
  `pdftex:pdfobjfile`, `pdftex:pdfreuse` (missing pdfTeX primitives) and
  `special:xetex-picfile` (`\XeTeXpicfile` not implemented).  The ledger
  already held only those 5 entries; shrink-only `--record`
  (`--work /tmp/j11-record --record`) confirmed `5 passed, 5 known failures
  recorded` with no entries added or dropped, and the provenance comment was
  corrected from the stale 9-case/7-known figures to 10 cases / 5 passed /
  5 known.  `python3 tools/gate02.py --only j11-images --cli
  target/release/prelum` PASSes (`1 passed, 0 skipped, 0 failed`; `ok
  image-corpus: 5 passed, 5 known failures`).  Tests: extended
  `tools/tests/test_image_corpus.py` (tiny PDF validity/determinism,
  Form/image and application/pdf data-URI markers, passing and failing
  `psfile-pdf` target paths) and added j11 `--baseline-dir` forwarding in
  `tools/tests/test_gate02.py`; 31 targeted tests OK, `py_compile` clean,
  `check-layers.py` 0 problems.  Remaining gaps: pdfTeX image/PDF primitives
  and `special:xetex-picfile` / `\XeTeXpdffile` native XDV path stay open;
  pdfreuse rewrite/shell-escape mode and pixel-level image comparison remain
  unexercised.
  *Status 2026-12-22 (page rotation and UserUnit):* `prelum-pdf`
  `pdf_image::embed_page` now honours inherited `/Rotate` (clockwise,
  multiples of 90 normalized modulo 360) and `/UserUnit` (inherited positive
  scale for page dimensions in 1/72-inch units). The form `/Matrix` applies
  the display rotation and normalization to the unit square (including
  non-zero box origins and 90/270 swaps); `/BBox` and form content are
  scaled for non-unit `/UserUnit` (a `U 0 0 U 0 0 cm` prefix), keeping
  `UserUnit=1` output byte-identical and making the form's displayed size
  match a viewer. Malformed `/Rotate` (wrong type, non-multiple of 90,
  non-integral) is ignored as 0; malformed `/UserUnit` (non-numeric,
  non-finite, non-positive, outside `[1e-6, 1e6]`, or overflowing the scaled
  box) is ignored as 1.0; dangling attribute references remain
  `InvalidImage`. `micro-gs::pdf::page_dimensions` now parses inherited
  `/Rotate` and `/UserUnit` (including indirect values through the existing
  bounded number dereferencer), scales the box, swaps width/height for
  90/270, ignores malformed/absurd values, keeps the 72x72 fallback when no
  valid box exists, and leaves node/depth/page limits unchanged. Added
  three micro-gs unit tests (rotate 0/90/180/270 plus -90/450 normalization,
  UserUnit 2 scaling, inherited/indirect/override values, malformed and
  fallback cases) and three `prelum-pdf` integration tests using source PDFs
  with an asymmetric black corner rule: structural `/BBox`/`/Matrix`
  assertions for `/Rotate` 0/90/180/270 with `/UserUnit` 1 and 2, byte
  determinism, nine pdftoppm 72-dpi pixel checks asserting the ink lands in
  the expected corner at the expected displayed size, a shifted non-zero
  MediaBox origin (`[10 20 110 70]`) rotation/scale check,
  inherited/indirect equivalence, modulo-360 normalization, and
  malformed-value fallback equality to the unrotated unit form. Verified
  `cargo test --release -p prelum-pdf` (18 unit + 1 golden + 45 integration
  pass), `cargo test --release -p micro-gs -p prelum-scene` (62 micro-gs
  unit + 1 doctest, 13
  scene images + 3 layout + 10 patch + 26 scene pass), clippy
  `--all-targets --no-deps -- -D warnings` clean on both crates, wasm32
  check clean for both, `python3 tools/check-layers.py` 0 problems, and
  targeted `python3 tools/image-corpus.py --only special:psfile-pdf --cli
  target/release/prelum` passed (1 passed, 0 known failures; existing CLI
  binary). Remaining gaps: non-first page selection/`\XeTeXpdffile`/
  `\pdfximage` primitive paths, annotations/AcroForm/tagged structure and a
  dedupe cache for included pages, compressed object-stream MediaBox in
  micro-gs (still 72x72 fallback), and pixel-level image corpus comparison
  remain open.
  *Status 2026-12-22 (compressed object-stream page boxes in micro-gs):* Added
  dependency-free bounded pure-Rust zlib/DEFLATE decoder in
  `crates/micro-gs/src/inflate.rs` (stored, fixed Huffman and dynamic Huffman
  blocks; zlib header/FCHECK and Adler-32 validation; preset-dictionary
  rejection; 1 MiB decompressed cap; block/truncation/oversubscribed-code
  guards) with deterministic Python-zlib fixtures (stored/fixed/dynamic,
  malformed/truncated/bad checksum/reserved block/bad stored length, output
  cap incl. 1 MiB stored bomb). Extended `crates/micro-gs/src/pdf.rs` to
  follow `/Type /XRef` streams from `startxref`, trailer `/XRefStm` and
  bounded `/Prev` chains, parse `/W`/`/Size`/`/Index` rows and type-2
  compressed entries, and load `/Type /ObjStm` (`/N` `/First`) with
  `/Filter /FlateDecode` plus simple `/DecodeParms` predictors (TIFF 2 and
  8-bit 1-color PNG 10-15); decompressed object streams are stored once and
  resolved by the existing bounded reader, including indirect references,
  inherited MediaBox/CropBox/Rotate/UserUnit, encrypted-xref detection and
  compressed objects in trailerless fallback. Caps: 16 xref streams, 256
  object streams, 4 MiB total object-stream bytes, 1 MiB per stream plus
  existing object/depth/budget/page caps; malformed/unsupported filters or
  predictors, bad object-stream headers, and encrypted inputs fall back to
  72x72bp or `None` deterministically. Added 8 tests (4 inflate, 4 PDF): exact
  140x360bp from an ObjStm page tree with indirect inherited box/rotate/unit
  values, exact 60x80bp from a compressed XRef stream with PNG predictor 12,
  and malformed Flate/ObjStm/unsupported-filter/unsupported-predictor/
  encrypted fallbacks. Verified `cargo test --release -p micro-gs
  -p prelum-scene` (76 micro-gs unit + 1 doctest, 13 scene images + 3 layout
  + 10 patch + 28 scene pass), clippy `--release -p micro-gs --all-targets
  --no-deps -- -D warnings` clean, `cargo check --locked --target
  wasm32-unknown-unknown -p micro-gs` clean, `python3 tools/check-layers.py`
  0 problems, and `python3 -m unittest tools/tests/test_image_corpus.py` 18
  pass. Remaining: no LZW/other filters, no PNG predictor colors/BPC beyond
  8-bit single-color (rejected safely), no object-stream `/Extends`, and
  indirect stream `/Length` falls back to bounded `endstream` scanning;
  pdfTeX `\pdfximage`/XeTeX native image primitives, non-first page
  selection, full image-corpus/pixel rerun and CLI rebuild remain outside
  this task.
- [ ] **XETEX-01 — XeTeX completeness after P0-H1 format unlock.**
  C1 missing `\XeTeX*` primitives, C2 interchartoks/UAX #14, C3 bidi/A4, C4
  font features/scripts, C5 MATH/unicode-math, C7 XDV parity/dvipdfmx,
  J10/J12 shaping/XDV gates.  Gate: XeTeX testfiles subset after harness
  fix, `tools/xetex-tests.py`, `tools/t3-pixels.py`, `tools/pgf-sweep.py`.
  *Status 2026-12-21:* font/shaper/Type1 subset advanced: `prelum-font-otf`
  fixed MATH MathKern offsets (base is MathKernInfo table, not record array),
  parses MathVariants/constructions/assemblies and exposes
  variants/assembly/min-connector-overlap/italic/kern queries (`Font`);
  `cmap` now reads formats 0/6/10/13 (missing-glyph/format coverage).
  `prelum-shape` gained `ShapeOptions` for explicit direction/script/language/
  OpenType feature settings (e.g. `liga=0`, `kern=0`), with plan/word cache
  keys including settings; `shape()` keeps prior guessing defaults.
  `prelum-type1` honours `/Encoding StandardEncoding def` (survey: 217/600
  system PFBs use it), adds StandardEncoding name table + guilsingl chars,
  and implements `seac` composition with base/accent StandardEncoding lookup,
  `adx + sbx - asb` placement and nested-seac error.  Verified:
  `cargo test --release -p prelum-font-otf -p prelum-shape -p prelum-math
  -p prelum-type1` (all pass; new tests for MATH kern offset + Latin Modern
  variants/assembly, cmap 0/6/10/13, liga/kern/direction/script, Type1
  StandardEncoding/seac), `cargo check --locked --target
  wasm32-unknown-unknown -p prelum-font-otf -p prelum-shape -p prelum-math
  -p prelum-type1`, `python3 tools/check-layers.py` (0 problems),
  `python3 tools/xetex-tests.py` (1 pass, 3 known failures:
  badbmp/bug73/ctrlsym).  XeTeX testfile spot run
  (`python3 tools/latex-testfiles.py --no-build-format --bundle base --config
  build --file github-0081 --jobs 1`) remains blocked/unchanged (0 pass, 2
  known failures) and a `--work /tmp/xe_survey` rerun and
  `tools/package-matrix.py` xetex unicode-math run timed out at 120s/180s on
  this host.  Remaining expand/CLI-owned gaps: font feature list is still
  dropped in `prelum-expand` (needs ShapeOptions wiring), prelum-math still
  consumes only TFM/Metrics parameters and cannot downcast to OpenType MATH
  variants/assembly (needs a trait/bridge outside these crates), C1/C2/C3/C7
  primitives/interchartoks/bidi/XDV tests and XeTeX format harness failures
  remain.  Follow-up C7 fix: `prelum-dvi::FontTable::native_font` plus CLI
  detection now writes classic `fnt_def`/`set_char` for TFM fonts in XDV and
  native definitions/glyphs only for OpenType fonts, matching XeTeX; new
  `prelum-dvi` test, 51+14 dvi/read tests pass, and
  `tools/xdv-parity.py --mode both` now gives 0 differing pixels for rules
  and text (was text FAIL ink boxes 399 vs 391).  Checkbox open for remaining
  C1/C2/C3/C5/C7 gaps.
  *Status 2026-12-22 (metrics/MATH bridge follow-up):* added an additive,
  object-safe MATH bridge in `prelum-font`: canonical
  `MathDirection`/`MathVariant`/`MathPart`/`MathAssembly`/`MathKernSide` plus
  `scale_units`, and default-`None`/`0` `Metrics` methods for scalar-to-glyph
  (`math_glyph`), scaled constants (`math_constant`), variants, assembly,
  minimum connector overlap, kerning, italic correction and top accent
  attachment; TFM keeps the defaults unchanged, `prelum-font-otf` re-exports
  the types and delegates to its MATH tables (`Font` gained raw
  `math_constant`). `prelum-math` now consumes the bridge: `var_delimiter`
  selects OpenType variants and builds vertical glyph assemblies
  (`build_opentype_assembly` overlap/glue sizing), `make_op` uses display
  operator variants/assemblies, `make_radical` uses MATH rule/gap constants
  and the rule-height sign box, `make_accent` uses horizontal accent
  variants and top-accent attachments, and single sub/superscripts apply
  `get_ot_math_kern`; TFM paths and existing tests are unchanged. Verified:
  `cargo test --release -p prelum-font -p prelum-font-otf -p prelum-shape
  -p prelum-math -p prelum-type1` (299 pass, 0 fail; including 7 new
  `prelum-math/tests/ot_math.rs` mock-MATH tests and Latin Modern/Metrics
  bridge tests), `cargo check --locked --target wasm32-unknown-unknown` for
  those crates, `cargo clippy --release -p prelum-font -p prelum-math
  -p prelum-font-otf --all-targets --no-deps -- -D warnings` (clean; fixed
  existing dead test const/needless-range warnings), `python3
  tools/check-layers.py` (0 problems), `python3 tools/xetex-tests.py` (1 pass,
  3 known failures). Remaining: expand/CLI must still pass `ShapeOptions`/
  feature lists and load/configure native math fonts; combined-script OT
  gap/kern constants and accent assemblies remain math residuals; C1/C2/C3/
  C7 primitives/interchartoks/bidi/XDV and XeTeX format-harness failures are
  untouched, so the full gate and checkbox remain open.
  *Status 2026-12-22 (combined scripts/accent assemblies follow-up):* added
  additive `Metrics::has_math` (`is_new_mathfont`, default false, TFM
  unchanged; `OtfFont` true exactly with a MATH table, tested on Latin Modern
  Math and a text font), and finished the remaining math residuals through it:
  `make_scripts` now uses OpenType MATH constants `subscriptTopMax`(9) and
  `superscriptBottomMin`(13) for single scripts, `subSuperscriptGapMin`(15),
  `superscriptBottomMaxWithSubscript`(16) and `superscriptBottomMin`(13) for
  combined scripts with TFM rule/x-height fallbacks unchanged, and attaches
  both `get_ot_math_kern` kerns (sub then sup) to the new hlist while offsetting
  the superscript by `delta + sup_kern - sub_kern`; `otf_assembly_box` now
  builds horizontal hlist assemblies as well as vertical vlist assemblies
  (glyph advances, connector overlap glues, stretch ratio), and
  `ot_larger_accent` walks horizontal variants then falls back to a horizontal
  assembly on the original glyph at the body width, centering an assembly
  accent with half its width and preserving glyph top-accent attachment.
  Verified: `cargo test --release -p prelum-font -p prelum-font-otf
  -p prelum-shape -p prelum-math -p prelum-type1` (303 pass, 0 fail; 4 new
  `ot_math.rs` tests cover combined constants/gap/kerns, single top/bottom
  maxima, TFM-only rule clearance with no math kerns, and accent assembly with
  horizontal stretch glues; real LM metrics test now also asserts horizontal
  empty variants + equal assembly), `cargo check --locked --target
  wasm32-unknown-unknown` for those crates, `cargo clippy --release -p
  prelum-font -p prelum-math -p prelum-font-otf --all-targets --no-deps -- -D
  warnings` (clean), `python3 tools/check-layers.py` (0 problems), `python3
  tools/xetex-tests.py` (1 pass, 3 known failures). Remaining expand/CLI-owned
  work is unchanged: ShapeOptions/feature lists and native math font
  configuration still live outside these crates; C1/C2/C3/C7 and XeTeX
  format-harness failures leave XETEX-01 open.
  *Status 2026-12-22 (fraction MATH follow-up):* reused the existing additive
  `Metrics::has_math`/`math_constant` bridge (no new trait methods needed:
  `OtfFont` already exposes all 56 MATH constants, including 5, 22, 26, 27
  and 32..40). `prelum-math` `make_fraction` now, when family 2 has a MATH
  table, reads `axisHeight`(5), `stackTopShiftUp`(22), `stackGapMin`(26),
  `stackDisplayStyleGapMin`(27), text/display numerator and denominator shifts
  (32/33/34/35), text/display numerator and denominator gap minima
  (36/37/39/40), and `fractionRuleThickness`(38); explicit
  `Bar::Thickness` still overrides the rule, and TFM paths keep `num1`/`num2`/
  `num3`/`denom1`/`denom2`, extension rule thickness and 7/3-rule clearances.
  Fraction delimiter sizing now reads `delim1`/`delim2` from the symbol font
  via `symbol_param` instead of the extension font (matching TeX/XeTeX and
  their existing MATH aliases). Added 3 mock-MATH tests (14 in `ot_math.rs`)
  covering display/text shifts, rule and explicit thickness, style-dependent
  gap minima, and no-rule `atop` stack constants; all TFM fraction and
  overline/underline tests are unchanged. Verified: `cargo test --release -p
  prelum-font -p prelum-font-otf -p prelum-shape -p prelum-math
  -p prelum-type1` (306 pass, 0 fail), wasm32 check for those crates, clippy
  clean, `check-layers.py` 0 problems, `xetex-tests.py` 1 pass/3 known
  failures. Remaining: OpenType MATH overbar/underbar constants and stretchy
  over/under accents are untouched; expand/CLI feature/math-font wiring and
  C1/C2/C3/C7 gates leave XETEX-01 open.
  *Status 2026-12-22 (overbar/underbar MATH follow-up):* reused the existing
  `Metrics::has_math`/`math_constant` bridge (no new trait methods needed;
  `OtfFont` already exposes MATH constants 43-48 and 52). `make_over` and
  `make_under` now consume `overbarVerticalGap`(43),
  `overbarRuleThickness`(44), `overbarExtraAscender`(45),
  `underbarVerticalGap`(46), `underbarRuleThickness`(47) and
  `underbarExtraDescender`(48) when family 2 has MATH, with `overbar` taking
  a separate extra-ascender gap; `make_radical` now consumes
  `radicalExtraAscender`(52), falling back to the sign height when the
  constant is absent. TFM paths keep 3x-rule gap, single rule thickness and
  equal extra ascender/descender, and all overline/underline TFM tests pass.
  Added mock-MATH over/under test (15 in `ot_math.rs`), extended radical test
  for constant 52, and asserted Latin Modern MATH constants 43-48/52 through
  the bridge. Verified: full scoped test suite 307 pass / 0 fail, clippy
  clean, wasm32 check, `check-layers.py` 0 problems, `xetex-tests.py` 1
  pass/3 known failures. Remaining: native stretchy over/under accents,
  expand/CLI feature/math-font wiring and C1/C2/C3/C7 gates keep XETEX-01
  open.
  *Status 2026-12-22 (operator limits MATH follow-up):* reused the existing
  `Metrics::has_math`/`math_constant` bridge (no new trait methods needed;
  `OtfFont` already exposes all 56 MATH constants). `prelum-math` `limit_box`
  now reads actual OpenType constants 18 `upperLimitGapMin`, 19
  `upperLimitBaselineRiseMin`, 20 `lowerLimitGapMin`, 21
  `lowerLimitBaselineDropMin` and 26 `stackGapMin` for display limits and
  forced `\limits` in text style, while TFM keeps the five `big_op_spacing`
  extension parameters; `make_op` operator centering now reads `axisHeight`
  (5) from MATH when present, falling back to the symbol parameter. Added
  mock-MATH limits test (16 in `ot_math.rs`) covering display and forced-text
  limits, gap/baseline-rise/drop choices, stack padding and TFM conflict
  values, plus Latin Modern assertions for constants 18-21/26 (existing
  constant-3 assertion unchanged). Verified: full scoped test suite 308 pass
  / 0 fail, clippy clean, wasm32 check, `check-layers.py` 0 problems,
  `xetex-tests.py` 1 pass/3 known failures. Remaining: native stretchy
  over/under accents, expand/CLI feature/math-font wiring and C1/C2/C3/C7
  gates keep XETEX-01 open.
  *Status 2026-12-22 (stretchy accent/radical degree follow-up):* audited
  `make_accent`/`ot_larger_accent`: horizontal variants plus horizontal MATH
  assembly already cover stretchy `widehat`/`widetilde` (and script/assembly
  accents); added a parser-level `\widehat{aaa}` mock-MATH test exercising
  the extender assembly path. `make_radical` degree layout now reads OpenType
  constants 53 `radicalKernBeforeDegree`, 54 `radicalKernAfterDegree` and 55
  `radicalDegreeBottomRaisePercent` when MATH is present, clamping an
  excessively negative after-kern to index width plus before-kern, raising
  the index by the configured percent of sign height plus depth adjusted for
  the sign's depth/shift, with TFM `\root` 6/10 and 5mu/-10mu behavior
  unchanged. Extended Latin Modern metrics assertions for constants 53-55
  and added two mock-MATH tests (18 in `ot_math.rs`). Verified: full scoped
  test suite 310 pass / 0 fail, clippy clean, wasm32 check,
  `check-layers.py` 0 problems, `xetex-tests.py` 1 pass/3 known failures.
  Remaining: parser `\overbrace`/`\underbrace` commands and true over/under
  accents are still unsupported; expand/CLI feature/math-font wiring and
  C1/C2/C3/C7 gates keep XETEX-01 open.
  *Status 2026-12-22 (\overbrace/\underbrace follow-up):* added bounded
  parser/layout support in `prelum-math`: `Nucleus::OverBrace`/`UnderBrace`,
  parser primaries for `\overbrace{...}`/`\underbrace{...}` as `Class::Op`
  with `Limits::Always` and mandatory non-empty body, MathML `<mover>`/
  `<munder>` with stretchy U+23DE/U+23DF, and `make_brace` layout. With a
  MATH font, `make_brace` resolves U+23DE/U+23DF through `math_glyph` (with
  direct glyph-id fallback), reuses `ot_larger_accent` horizontal variants
  and `otf_assembly_box` assemblies, centers the brace over/under the body,
  and uses accentBaseHeight for the top gap; TFM falls back to
  `make_over`/`make_under` rules. Scripts use the existing `make_op`/
  `limit_box` path so `\overbrace{...}^{x}` puts the superscript above and
  `\underbrace{...}_{x}` puts the subscript below. Existing `\widehat`/
  `\widetilde` parser accents remain unchanged. Added 3 mock tests (21 in
  `ot_math.rs`) covering parser shape/body/scripts, stretchy brace assembly
  over/under with superscript/subscript placement, and TFM rule fallback.
  Verified: full scoped test suite 313 pass / 0 fail, clippy clean, wasm32
  check, `check-layers.py` 0 problems, `xetex-tests.py` 1 pass/3 known
  failures. Remaining: broader true top/bottom accent constructs beyond
  widehat/widetilde/overbrace/underbrace, expand/CLI math-font wiring and
  C1/C2/C3/C7 gates keep XETEX-01 open.
  *Status 2026-12-22 (arrow accents follow-up):* added bounded parser, MathML
  and layout support for the amsmath arrow accents `\overrightarrow`,
  `\overleftarrow`, `\overleftrightarrow`, `\underrightarrow`,
  `\underleftarrow` and `\underleftrightarrow` in `prelum-math`. New
  `Nucleus::OverArrow`/`UnderArrow` + exported `ArrowAccent` parse as ordinary
  atoms (non-empty body required, empty `{}` rejected with
  `MissingArgument`), MathML emits `<mover accent="true">` /
  `<munder accentunder="true">` with stretchy characters, and shared
  `make_stretchy_accent` resolves combining-above U+20D7/U+20D6/U+20E1 for
  over arrows and base U+2192/U+2190/U+2194 for under arrows through
  `math_glyph` (direct-id fallback), reusing `ot_larger_accent` horizontal
  variants/assemblies and `otf_assembly_box`; TFM falls back to existing
  over/under rules. Scripts remain ordinary side scripts. Added 3 mock tests
  (24 in `ot_math.rs`) covering all six parses, empty-body errors, MathML,
  stretchy arrow assemblies with superscript/subscript layout, and TFM rule
  fallback. Verified: full scoped test suite 316 pass / 0 fail, clippy clean,
  wasm32 check, `check-layers.py` 0 problems, `xetex-tests.py` 1 pass/3 known
  failures. Remaining: other true top/bottom accent constructs (e.g.
  `\widecheck`, combining-below arrow codepoints), expand/CLI math-font
  wiring and C1/C2/C3/C7 gates keep XETEX-01 open.
  *Status 2026-12-22 (wide accent follow-up):* added bounded wide/combining
  accent support in `prelum-math`: exported `WideAccentKind` and
  `Nucleus::WideAccent`, parser commands `\widecheck`, `\widebreve`,
  `\wideoverbar` (with `\widebar`/`\overbar` aliases), non-empty argument
  rejection, MathML stretchy `<mover>` output, and shared
  `make_stretchy_accent` candidate fallback ordering (caron U+030C then
  U+02C7; breve U+0306 then U+02D8; overbar U+0305 then U+00AF) through
  `math_glyph`/direct-id, `ot_larger_accent` variants/assemblies, and TFM
  over-rule fallback. Under-arrow layout now prefers combining-below arrows
  U+20EF/U+20EE/U+034D with base U+2192/U+2190/U+2194 fallback (MathML keeps
  the documented base-arrow scalars). Added 4 mock tests (28 in
  `ot_math.rs`) for wide accent parse/MathML/empty bodies, primary and
  fallback caron variants with scripts, combining-below underarrow
  resolution, and TFM widecheck fallback. Verified: full scoped test suite
  320 pass / 0 fail, clippy clean, wasm32 check, `check-layers.py` 0
  problems, `xetex-tests.py` 1 pass/3 known failures. Remaining:
  widehat/widetilde still use legacy glyph mapping, broader arbitrary
  top/bottom accents, expand/CLI math-font wiring and C1/C2/C3/C7 gates
  keep XETEX-01 open.
  *Status 2026-12-22 (widehat/widetilde glyph follow-up):* `make_accent`
  now resolves `\widehat`/`\widetilde` through
  `MathChar::wide_accent_candidates` (family 3, 0x62 → U+0302 then U+02C6;
  family 3, 0x65 → U+0303 then U+02DC) when the accent font has a MATH
  table (`Metrics::has_math`, or `math_constant(6)` present), filtering
  glyph 0 and falling back to the legacy accent glyph; `math_accent` is
  likewise enabled when `has_math()` is true; MathML emits the stretchy
  Unicode character for widehat/widetilde and `make_stretchy_accent` also
  filters glyph 0. Added 2 mock tests (30 in `ot_math.rs`). Verified:
  full scoped test suite 322 pass / 0 fail, clippy clean, wasm32 check,
  `check-layers.py` 0 problems, `xetex-tests.py` 1 pass/3 known failures.
  Remaining: broader arbitrary top/bottom accents, expand/CLI math-font
  wiring and C1/C2/C3/C7 gates keep XETEX-01 open.
  *Status 2026-12-22 (amsmath cfrac/xarrow/sideset follow-up):* added
  `FractionAlign` (`Center`/`Left`/`Right`) and `Fraction.align`, a
  `rebox_aligned` path, parser support for `\cfrac[l|c|r]{num}{den}` with
  display style and `[l]`/`[c]`/`[r]`/empty alignment (other alignments and
  missing/unclosed arguments error), MathML `numalign`/`denomalign` attrs,
  and aligned numerator/denominator layout (center behavior unchanged). Added
  `Nucleus::XArrow` for `\xrightarrow[below]{above}`/`\xleftarrow` (class
  `Rel`, optional bracket below label, required above label, empty labels
  and single-token arguments allowed, missing/unclosed errors, outer scripts
  preserved), relation arrow base-arrow glyph candidates (`U+2192`/`U+2190`
  then combining fallback) reusing the stretchy accent variant/assembly
  helper and `limit_box` script layout, TFM rule-line fallback, and MathML
  `<mover>`/`<munder>`/`<munderover>` output. Added `Nucleus::SideSet` and
  parser support for `\sideset{pre}{post}{op}` (class `Op`, braced pre/post
  lists, base group or single token, empty args allowed), side-by-side
  pre/base/post layout, MathML `<mmultiscripts>` with `<mprescripts/>` and
  fallback `<mrow>`, plus apostrophe prime superscripts (`'` -> `\prime`,
  Unicode `U+2032`) for common `\sideset{}{'}\sum` usage. Added 6 focused
  tests in `tests/amsmath.rs` and 1 mock-MATH xarrow assembly test (31 in
  `ot_math.rs`). Verified: `cargo test --release -p prelum-math` 264 pass /
  0 fail, wasm32 check, clippy `-D warnings` clean, rustfmt check,
  `check-layers.py` 0 problems. Remaining: expand/CLI math-font wiring,
  C1/C2/C3/C7 gates and broader math constructs keep XETEX-01 open.
  *Status 2026-12-22 (expand/CLI OpenType math wiring follow-up):* closed the
  expander/CLI math-font primitive wiring gap around unicode-math's XeTeX
  commands. `prelum-expand` now implements `\Umathchar`/`\Umathcharnum` in
  math lists and math fields, `\Umathaccent` (with `fixed`/`bottom` options)
  and `\Uradical`/`\XeTeXradical` (extended delimiter sign) plus exact legacy
  `\radical` delimiter parsing; extended math commands are `non_math` cases
  that insert `$` outside a formula (xetex.web:24952). `prelum-math` carries
  the radical sign `Delimiter` on `Radical`, uses the sign's family for MATH
  constants/glyph selection, resolves accent scalars through native cmaps,
  honours `fixed`/`bottom` (with `<munder accentunder="true">` MathML), and
  makes OpenType delimiter boxes use the advance without italic correction
  (`var_delimiter`, xetex.web:17178). `prelum-font-otf` keeps signed outline
  glyph bounds (`height = yMax`, `depth = -yMin`) so native math accent/depth
  metrics match XeTeX. `prelum-cli` gained `tests/xetex_math.rs` exercising
  extension and extensionless `latinmodern-math.otf` lookup on SVG outlines,
  XDV and PDF Type0 embedding against xetex sp reference values. Verified:
  new/extended `xetex_math_font.rs` real-Latin-Modern tests match xetex
  (fraction, `\Uradical 0 "221A`, `\Umathaccent fixed`/bottom,
  `\Umathchar`, `\Umathcharnum`; bottom accent depth differs by 1 sp from
  outline-bound rounding), `prelum-math` 34 `ot_math` mock tests,
  `prelum-cli` 3 new CLI tests, `prelum-webmap` reviewed bless of five new
  `xetex.lock` citations passes. Scoped suite `cargo test --release
  -p prelum-expand -p prelum-math -p prelum-cli -p prelum-font-otf
  --features lua,pdf --no-fail-fast`: 1641 passed, 1 pre-existing unrelated
  failure (`pdf_params::pdftex_configuration_parameters_assign_and_restore`,
  `72.26999pt` vs `72.27pt`); clippy `-D warnings` clean for expand/math/
  font-otf (CLI has pre-existing `write_pdf` too-many-arguments warning at
  main.rs:1184); wasm32 checks for expand/math/font-otf/cli pass;
  `check-layers.py` 0 problems; `check-primitives.py` ok (245 known gaps,
  XeTeX 494/494); `xetex-tests.py` 1 pass/3 known; `xdv-parity.py --mode
  both` 0/12772 rules and 0/11284 text pixels; tools unit tests 256 OK.
  Remaining: full `unicode-math` still stops at `\begin{document}` in
  `\__um_scanprime_collect` (expand/LATEX residual), default embedded SVG is
  Type1-only for OpenType (outlines/PDF work), C2 interchartoks/UAX #14,
  C3 bidi/A4, C7 dvipdfmx breadth, XeTeX format-harness cases and
  non-math `\XeTeX*` extension primitives keep XETEX-01 open.
  *Status 2026-12-22 (default embedded SVG OpenType support):* closed the
  Type1-only default `-T svg` gap (without `--outlines`). `prelum-svg` gained
  `Face` + `FontPrograms` (`program`/`allows`/`character`/`face`) and
  `write_embedded_fonts`; existing `write_embedded`/`write_embedded_with`
  remain `Library` wrappers over the same generic path, and public
  `woff2_face` preserves the Type1 WOFF2 subset bytes/convention. Embedded
  mode now checks per-run `can_write_text`: shaped runs (`Op::Text.text`) stay
  `<text>` with `@font-face`, unshaped runs use provider `character` mapping,
  and runs with no character/glyph-id (e.g. math `Node::Glyph`) fall back to
  the existing clean `<path>`/`<use>` outlines while `write_defs` still emits
  the face and defines paths only for outlined runs. `prelum-cli` default SVG
  now loads `Fonts` (instead of the Type1-only `Library` path) and implements
  `FontPrograms`: Type1 still embeds WOFF2; OpenType embeds the whole program
  in `data:font/otf;base64,...` (or `font/ttf` for TrueType flavor) with
  `format("opentype")` (or `truetype`) using the existing
  `@font-face{font-family:"...";src:url(...) format(...)}` convention.
  Encoding-mapped OTF codes map through glyph-name Unicode, TeX-space OTF
  codes use cmap-checked scalars, native glyph-id runs with no shaped string
  draw outlines, restricted `OS/2.fsType` bit 1 fonts emit `RestrictedFont`
  and draw outlines, virtual fonts keep the embedded-mode diagnostic, and
  `--outlines`/`-T pdf` are unchanged. Regression tests added:
  `crates/prelum-svg/tests/opentype.rs` (5 tests: exact whole-font bytes +
  `<text>`, source-character unshaped run, glyph-id outline fallback,
  restricted font warning+outlines, missing-program outlines) and new
  `crates/prelum-cli/tests/xetex_svg.rs` (2 tests: `lmroman12-regular.otf`
  default SVG embeds exact source bytes, writes `<text>`, parses as XML and is
  byte-deterministic; `latinmodern-math.otf` default math SVG embeds the face
  and draws `<path>`/`<use>` outlines, parses as XML). Verified:
  `cargo test --release -p prelum-svg -p prelum-font-otf`: prelum-svg 37 pass
  (lib 1, cache 3, document 4, golden 1, native 5, opentype 5, svg 18),
  prelum-font-otf 37 pass (lib 5, math 7, metrics 3, otf 22), 0 failed;
  `cargo test --release -p prelum-cli --features lua,pdf`: 68 pass / 1
  ignored / 0 failed; `cargo clippy --release -p prelum-svg -p prelum-cli
  --all-targets --no-deps -- -D warnings` clean; locked wasm32 check for
  prelum-svg/prelum-font-otf/prelum-cli clean; `python3 tools/check-layers.py`
  0 problems; `python3 tools/check-primitives.py` ok (238 known gaps, XeTeX
  494/494); `python3 -m unittest discover -s tools/tests -p 'test_*.py'` 256
  tests OK. Host resvg 0.50 still ignores CSS `@font-face` (warns `The
  @font-face rule is not supported. Skipped.`, same existing WOFF2 host
  limitation noted under PDF-01), so embedded text relies on a CSS font-face
  viewer while unshaped/glyph-id runs have clean outline fallback. Remaining
  gaps: whole OTF is embedded without subsetting (large SVG payload, e.g.
  110400 B lmroman12 -> 147903 B SVG, 733736 B math font -> 984209 B SVG);
  native math/glyph-id runs are not reverse-cmap'ed to `<text>` (they use
  outlines but the face is still embedded); `unicode-math` format/LATEX
  residuals and C1/C2/C3/C7 gates keep XETEX-01 open.
  *Status 2026-12-22 (CID-CFF/Type1/WOFF2 fixes):* `prelum-font-otf` now
  parses CID-keyed CFF `FDArray`/`FDSelect` (formats 0/3) per-FD private
  subrs/widths (Noto CJK `A`/`a`/`雪` render instead of subroutine index
  error), matches XeTeX native parameters (`post.italicAngle`, `OS/2`
  sxHeight/sCapHeight, glyph `x`/`X` and hhea ascender fallbacks), bounds
  cmap format 0 reads, and honors `SCALED_COMPONENT_OFFSET` in composites.
  `prelum-type1` fixes `flex1` endpoint closing and `vhcurveto`/`hvcurveto`
  optional final axis, gapped/out-of-order subr indices, `FontMatrix`
  rounding/sign, and adds T1 Latin/Greek/math plus `uniXXXX`/`uXXXX` glyph
  names. `prelum-woff2` emits format 12 cmap for non-BMP scalars and
  validates `OS/2` bounds. Verified font/otf/shape/type1/woff2 release tests
  (16 test binaries, 91 tests), clippy/wasm/layers 0, xetex-tests 1 pass/3
  known, j12 shaping baseline unchanged. Remaining non-owned blockers:
  `\XeTeXpicfile` BMP error path (expand interp falls back to PNG),
  `\everyvbox` injection, `^^XX` UTF-8 assembly in lexer, and `\XeTeXOT*`
  layout-tag wiring in expand.
  *Status 2026-12-24 (T3 layout pixel gate):* fixed `tools/t3-pixels.py`
  standalone operation: it now calls `pgf-sweep.load_gate()` before using
  the vector gate's font/input discovery and writes its report with the
  correct `str.join` call.  Full 50-document T3 run: **44 passed, 0 failed,
  2 known reader-AA cases, 4 skipped**; the four graphdrawing blocks are
  skipped because the xelatex reference itself reports
  `You need to run LuaTeX to use the graph drawing library`, so they are not
  T3 layout documents.  The gate exits green; Lua graphdrawing remains a
  separate XETEX/Lua feature gap.
- [ ] **LUA-01 — LuaLaTeX/TU path must use built-in `prelum-lua`/piccolo.**
  Add LuaTeX to testfile engine mapping/formats (`--personality luatex
  --lua`, built with `--features lua`); implement LuaTeX primitive groups
  (direction, math parameters, hyphenation, token lists, box/page, attributes/
  resources) and Lua `node`/`token`/`pdf`/`tex` library/callback surface;
  gate with `tools/luatex-tests.py`, `config-TU` subset, `lua-replay.py`.
  *Status 2026-12-22:* `prelum-lua` (`--features lua`) now installs the LuaTeX
  `tex`/`node`/`node.direct`/`token`/`pdf`/`callback` libraries over a public
  `Host` seam (`Lua::with_host`, `with_roots_and_host`, `install_host`), with
  pure-Rust node arena, TeX dimension/conversion/RNG arithmetic,
  `tex.get`/`set` register tables, token objects/scanners, host-backed PDF
  calls and callback registration/listing; no-host operations fail with
  deterministic hook errors.  Measured: `cargo test --release -p prelum-lua
  --features lua` 3 unit + 43 lua + 16 luatex tests passed; wasm default
  check passed; `tools/check-layers.py` 0 problems; Lua obligations 18/18;
  `tools/luatex-tests.py` 0 passed/1 known failure.  Follow-up: `os.date`
  without an explicit timestamp now records/replays an `os.date` machine read
  (UTC) like `os.time`/`os.clock`, so recording/replay transcripts match;
  replay entries are consumed in order so repeated reads of the same name
  replay their recorded sequence (45 lua tests + 16 luatex tests pass,
  feature clippy clean).  Still
  open: LuaTeX primitive groups/formats and CLI wiring; `lua-replay.py` skips
  when release CLI lacks the lua feature, while wasm with `--features lua`
  hits upstream `getrandom 0.2`.
  *Status 2026-12-22 (graphdrawing Lua fixes):* Lua graphdrawing now runs
  through `prelum-lua` after adding `package.config` (Lua's
  `"/\n;\n?\n!\n-\n"`), `math.atan2(y, x)` (LuaTeX compatibility), and
  Lua-three-value wrappers for `ipairs`/`pairs` (Piccolo's builtins return
  two; generic-for in pgf's `LayoutPipeline.decompose` passed a stale
  register string to `inext` as its integer control).  A 144-block DVI
  sweep of the `NEEDS (lua)` graphdrawing blocks with `\def\outputmode{0}`
  and `--lua` gave 143/144 clean runs and no Lua errors (one
  `main-body/004` nullfont sentinel diagnostic, outside `prelum-lua`).
  Tests: `cargo test --release -p prelum-lua --features lua` 3 unit + 46
  lua + 16 luatex pass; clippy clean with and without `lua`;
  `cargo check --locked --target wasm32-unknown-unknown -p prelum-lua`
  clean; `python3 tools/check-layers.py` 0 problems.  Remaining:
  `tools/pgf-vectors.py` still runs `--lua` without `--personality luatex`
  or a luatex format; building `--personality luatex --lua` still fails on
  undefined `\attributedef`/`\attributezero` (expand; minimal repro
  `\attributedef\attributezero=0`) and no-host `tex.hashtokens()`
  (`ltluatex.lua:135`) / `pdf.getcreationdate()` (`expl3-code.tex`)
  calling `requires a host hook (none installed)` because CLI uses
  `Lua::with_roots` instead of installing a `Host`.
  *Status 2026-12-22 (luatex format, attributes and CLI host):* `prelum-expand`
  gained LuaTeX's attribute primitives (`\attributedef`, register base and
  unset initial state, assignment/advance/printing), `\lastnamedcs`,
  `\pdfvariable` name expansion, and a `LuaHostSnapshot`/`LuaHostChanges` seam
  carried across `\directlua` (counts/attributes/dimens/skips/pars/codes/
  catcodes/meanings, deterministic `hashtokens`, and post-chunk writeback);
  `crates/prelum-expand/tests/lua_host.rs` has 6 tests and `tests/pdf_params.rs`
  covers pdfTeX's `true` units/configuration parameters.  `prelum-cli`
  installs `CliLuaHost` over the Lua source instead of a no-host interpreter:
  `tex.hashtokens()` returns the format's hash names and `pdf.getcreationdate()`
  returns the deterministic document date; snapshot priming and
  register/token writeback are wired around every direct chunk.  Building
  `--personality luatex --lua -ini latex.ltx` now succeeds
  (16,428,842-byte `latex-luatex.fmt`), and `tools/pgf-vectors.py` builds and
  selects the LuaTeX format/personality for blocks whose cached verdict is
  `lua` (`ensure_luatex_format`, `run-fmt`/`--personality luatex --lua`).
  A `gd-usage-tikz` re-run with the new personality produced 9 passing blocks
  (003-011 `.ok`, no Lua errors or host-hook diagnostics) before the local
  600 s shell timeout cut the 13-block chapter short; the remaining blocks
  were not marked failures.  Verified: `cargo test --release -p prelum-expand`
  (all targets pass, including new `pdf_params` and `lua_host`),
  `cargo test --release -p prelum-lua --features lua` (46 lua + 16 luatex),
  `cargo test --release -p prelum-cli --features lua,pdf --no-fail-fast`
  (all pass), clippy `-D warnings` on expand/lua, wasm32 checks for
  expand/lua/input/cli, `tools/check-layers.py` 0, `tools/check-primitives.py`
  245 known gaps nothing new, `tools/etrip.py` 3833 lines, `tools/trip.py`
  82 complaints agree (floor raised 72 -> 82).  Remaining: finish the full
  graphdrawing sweep, `tools/luatex-tests.py` (still known `luaimage.tex`),
  and the remaining LuaTeX primitive groups/testfile engine mapping.
  *Status 2026-12-22 (LuaTeX library surface + gd sweep):* `luaimage.tex`
  is a `prelum-expand`/CLI blocker, not a `prelum-lua` one: the release CLI
  run shows `\pdfvariable compresslevel`/`minorversion` in `\edef` still
  raising "Missing number, treated as zero", and `\pdfximage`/
  `\pdfrefximage`/`\pdflastximage` (with the `\saveimageresource`/
  `\useimageresource`/`\lastsavedimageresourceindex` aliases) are undefined
  control sequences; `tools/luatex-tests.py` remains 0 passed/1 known.
  Closed adjacent `prelum-lua` gaps used by l3kernel/lualibs/pgf: LuaTeX
  string extensions (`bytes`, `bytepairs`, `characters`, `characterpairs`,
  `utfcharacters`, `utfvalues`, `utfcharacter`, `utfvalue`, `utflength`,
  `bytetable`, `explode`) with malformed-UTF-8 semantics;
  `tex.print`/`sprint`/`tprint`/`cprint` negative catcode-table selectors
  (`-1` default, `-2` detokenized) and mixed raw-token/string emission;
  `token.create` default TeX catcodes, active-char tokens and
  `token._prelum_text`; `tex` metatable fallback to host `tex_get_named`
  (`tex.outputmode`); `texio.write`/`write_nl` `"term and log"` selector and
  single-argument target text.  `tools/luatex-tests.py` now resolves a
  relative `--cli` path; `tools/lua-replay.py` records/replays `os.date` and
  its test covers all machine-read probes.  Measured: `cargo test --release
  -p prelum-lua --features lua` 3 unit + 49 lua + 18 luatex pass; clippy
  `--release -p prelum-lua --features lua --all-targets --no-deps -- -D
  warnings` clean; wasm default check clean; `tools/check-layers.py` 0
  problems; Lua obligations 18/18; `tools/lua-replay.py --cli
  target/release/prelum` ok (254 log/326 SVG bytes identical);
  `tools/tests/test_lua_replay.py` 4 pass; `tools/luatex-tests.py` 0
  passed/1 known failure.  Full `gd-usage-tikz` vector sweep with the existing
  release CLI: 13/13 pass, 0 fail, 0 skip, worst 0.06 sp (003-015).
  Remaining: expand/CLI `\pdfvariable` + image primitive support for
  `luaimage.tex`; positive user catcode tables beyond `-1`/`-2`; `texio`
  unknown-selector strictness and host-backed `tex.inputlineno`; wider
  LuaTeX primitive groups/testfile engine mapping.
  *Status 2026-12-22 (catcode tables, texio strictness, inputlineno hook):*
  Verified LuaTeX 1.22 semantics against `refs/.../lua/ltexlib.c`,
  `ltexiolib.c`, `tex/textcodes.c`, `tex/textoken.c`, `luatex-tex.tex` and
  `/usr/bin/luatex`: there is no `tex.setcatcodetable` Lua function (nil);
  user tables are created by `\initcatcodetable`/`\savecatcodetable` and
  addressed by `tex.getcatcode([table,] ch)`,
  `tex.setcatcode([global,] [table,] ch, c)`, `tex.catcodetable` /
  `tex.get|set("catcodetable", n)`, and the optional first numeric selector of
  `tex.print`/`sprint`/`tprint` (`-1` active, `-2` detokenized `\the\toks`,
  `>=0` valid table id else active fallback; it is a selector only when more
  than one argument is passed; `cprint` takes catcode 0..15, not a table id;
  `tprint({12, ...})` is an invalid table id, not detokenized).
  `prelum-lua` now has a bounded deterministic store
  (`src/cattables.rs`: 256 materialised tables / 65536 sparse entries above
  255, INITEX defaults including `0xFEFF` ignored, deterministic limit
  errors), table-aware `getcatcode`/`setcatcode` with range validation and
  `global`/`protected` flags, fixed `tprint` table selectors,
  `print`/`sprint`/`write` table-array arguments (stopping at the first
  non-printable item), and `Chunk.catcode_table: Option<u16>` so a valid
  positive selector is reported to the engine.  `Host` gained defaults for
  `tex_catcode_table_valid`, `tex_get_catcode_in_table`,
  `tex_set_catcode_in_table` (active-table fallback, otherwise 12) so a host
  can expose TeX-created inactive tables; local tables materialised through
  `setcatcode` are stored in the bounded store.  `texio.write`/`write_nl` are
  now reference-strict (`no string to print` for empty or non-string/number
  last argument, `first argument is not 'term and log', 'term', 'log' or a
  number` for a non-string/number selector, `argument is not a string` for a
  non-string/number payload); any string/number first argument with >1 args
  is consumed as the target, unknown strings fall back to `term and log`
  (no special `none`), and single-argument `"none"` still prints `"none"`.
  `tex.inputlineno` and `tex.get("inputlineno")` go through new
  `Host::tex_input_line_no` (default falls back to
  `tex_get_named("inputlineno")`); `tex.set("inputlineno", ...)` is a
  read-only no-op; no-host `tex.inputlineno` remains nil.  The `tex`
  metatable now has `__newindex`: `tex.catcodetable = n` / generic
  `tex.<param> = v` route through `tex_set_named`, and
  `tex.set(["global",] name, value)` is supported via
  `Host::tex_set_named_global` (unknown host names rawset, matching LuaTeX).
  Tests added in `tests/lua.rs` (positive/invalid/-1/-2 selectors, table
  arrays, bounded store, malformed catcode/texio values, texio targets) and
  `tests/luatex.rs` (host catcode-table hooks/active table, `inputlineno`
  named fallback + dedicated hook, `catcodetable` field/global set).
  Measured: `cargo test --release -p prelum-lua --features lua
  --no-fail-fast` 6 unit + 53 lua + 21 luatex pass; default `cargo test
  --release -p prelum-lua` 2 pass; clippy `--features lua` and default
  `--all-targets --no-deps -- -D warnings` clean; locked wasm32 default check
  clean; `python3 tools/check-layers.py` 0 problems; Lua obligations 18/18;
  `python3 -m unittest discover -s tools/tests -p 'test_lua_replay.py'` 4
  pass; `tools/luatex-tests.py --cli target/release/prelum` 0 passed/1 known
  (`luaimage.tex`).  Remaining: expand/CLI must populate a new
  `LuaHostSnapshot` line and implement `Host::tex_input_line_no` for CLI
  `tex.inputlineno` (currently nil in CLI runs); expand/CLI must consume
  `Chunk.catcode_table` and expose inactive TeX catcode tables through the new
  host hooks for real positive-table `tex.sprint(table, ...)` tokenization;
  existing `target/release/prelum` lacks the `lua` feature so
  `tools/lua-replay.py --cli target/release/prelum` SKIPs (CLI not rebuilt);
  *Status 2026-12-27:* LuaTeX token-list primitives landed: the eight
  `\toksapp`/`\tokspre` combine forms (`e` expands, `g`/`x` assign
  globally), `\scantextokens`, `\begincsname`, `\csstring` and
  `\letcharcode`, with `tests/luatex_toks.rs` (9 tests).  The primitive
  ledger is now **173/173** for LuaTeX: every primitive name in the
  reference command table is implemented.  The final 36-name sweep landed
  explicit/automatic discretionaries with language hyphen characters and
  `\hyphenpenaltymode` penalty selection (Discretionary nodes now carry an
  optional fixed penalty), the six hyphen-data parameters (`\prehyphenchar`,
  `\posthyphenchar`, `\preexhyphenchar`, `\postexhyphenchar`,
  `\hyphenationmin`, `\hjcode`), empty rules (`\nohrule`/`\novrule`;
  Rule has an `empty` subtype and format version is now 20),
  `\formatname`, `\luatexbanner`, obsolete `\mathoption`,
  `\saveboxresource`/`\useboxresource`/`\lastsavedboxresourceindex`,
  `\endlocalcontrol`, `\pdfextension`/`\pdffeedback`,
  `\dviextension`/`\dvifeedback`/`\dvivariable`, Lua callbacks
  (`\luadef`, `\luafunction`, `\luafunctioncall`, `\luabytecode`,
  `\luabytecodecall`, `\latelua`, `\lateluafunction`), immediate
  assignments (`\immediateassignment`, `\immediateassigned`), local
  paragraph boxes (`\localleftbox`, `\localrightbox`), ghost glyph
  commands (`\leftghost`, `\rightghost`) and `\gleaders`.
  Caveats still open on the new surface: hyphen-data values are stored and
  readable, but the paragraph builder does not yet consume per-language
  hyphen characters/min/hjcode (it still uses the font hyphen and global
  minima); local boxes are inserted after line breaking rather than
  reducing line widths inside the breaker and are not group-saved;
  ghosts consume their character but do not yet participate in lig/kern;
  `\gleaders` is recorded as a distinct leader kind but renders like
  `\leaders` (no page-grid alignment yet); `\latelua` runs at scan time
  rather than at shipout; `\immediateassignment(s)` works on the normal
  interpreter path but not during `\edef` expansion; box resources are
  stored/placed as engine boxes rather than PDF form XObjects;
  `\pdffeedback` implements the common integer/string queries with 0 for
  font/page object numbers.
  *Status 2026-12-27 (follow-up):* the semantic caveats above were closed:
  hyphenation consumes per-language pre/post hyphen characters,
  `\hyphenationmin` and `\hjcode` (including its length codes and adjusted
  minima); local boxes narrow the measure inside the breaker and are
  group-saved; ghosts kern as LuaTeX's kerning stage does and their markers
  are stripped from packed boxes; `\gleaders` aligns copies to the
  shipped-box origin in DVI and scene; `\latelua`/`\lateluafunction` run
  at shipout after expanding their stored tokens;
  `\immediateassignment(s)` execute prefixed assignments during `\edef`
  expansion; `\pdffeedback` hands out nonzero font/page object numbers;
  `\pdfextension` gained `refobj`, `fontattr`, `names` and `trailer`;
  placed box resources are emitted as PDF Form XObject groups through the
  scene (not yet deduplicated into one shared XObject per saved resource).
  `tests/luatex_more.rs` is now 30 tests and `tests/dvi.rs` covers
  `\gleaders`.  Remaining caveats: box-resource forms are per placement
  rather than a single reusable XObject keyed by resource id; `\pdffeedback`
  object numbers are engine-local (the raw PDF writer renumbers objects);
  `\pdfextension`/`\dviextension` still cover the common keyword subset,
  and some deferred literal token expansion timing remains immediate.
  Earlier in the sweep 68 parameter-family names
  followed
  as eqtb slots: the `assign_int` group (hyphenation/math/shaping/draft/
  synctex/protrusion), the twelve direction/direction-mode codes
  (`textdir`, `pagedir`, `bodydir`, …), the seven page/px dimensions
  (`pagewidth`, `pageheight`, offsets, `pxdimen`) and `mathsurroundskip`
  glue; format layout version is 19, and `tests/luatex_params.rs` covers
  assignment and group restore.  A further twelve landed: the position
  aliases `\savepos`/`\lastxpos`/`\lastypos`, the four cramped style
  commands and `\mathstyle` (tracked through math levels and restored on
  group close; style commands outside math now insert `$` as LuaTeX's
  `run_math_style` does), `\clearmarks`, `\fontid`, `\setfontid` and
  `\ignoreligaturesinfont`; `tests/luatex_more.rs` has 8 tests.  Five more
  followed: `\aligntab`/`\alignmark` (template tab/parameter tokens),
  `\copyfont` (new font-table copy), `\expandglyphsinfont` (font-expansion
  parameters) and `\insertht` (insertion-class height snapshot, updated by
  the page builder); `tests/luatex_more.rs` is now 12 tests.  The
  remaining 36 names are the command-shaped groups (automatic/explicit
  discretionaries, ghosts/local boxes, box/image resources, Lua callbacks,
  backends, `\formatname`, `\mathoption`, `\luatexbanner`,
  `\gleaders`, `\nohrule`/`\novrule`, hyphenation data,
  `\immediateassignment`, resource boxes).  The token-area gap is now
  closed: a pseudo-file close event no longer triggers the defining
  "File ended" recovery, so `\scantokens` and `\scantextokens` expand
  inside `\edef` (`tests/luatex_more.rs`); `\scanxtokens` is absent from
  the reference tree's command list.
  Note: `\scantokens`/`\scantextokens` inside `\edef` now work (pseudo-file
  close events no longer trigger the defining EOF recovery); `luaimage.tex`
  now passes in the luatex gate.
  *Status 2026-12-22 (pdfvariable/image aliases/glet):* `prelum-expand` now
  expands `\pdfvariable compresslevel`/`minorversion` to assignable private
  integer parameters (even inside `\edef`), implements LuaTeX `\glet`, and
  aliases `\saveimageresource`/`\useimageresource`/
  `\lastsavedimageresourceindex`/`\lastsavedimageresourcepages` to the PDF
  image primitives; added 3 `lua_host` tests.  `tools/luatex-tests.py --cli
  target/release/prelum` now reports **1 passed, 0 known failures**
  (`luaimage.tex` passes), and `tools/primitives.baseline` shrank by 6
  entries (LuaTeX now 40/173, 203 total known gaps).  Verified workspace
  release tests, etrip 3833, trip 82, tools tests 257.  Remaining: wider
  LuaTeX primitive groups/testfile engine mapping and `config-TU` cases.
  *Status 2026-12-29 (architecture gap from the package-matrix skips):*
  probing `fontspec`/`polyglossia`/`unicode-math` under LuaTeX exposed the
  following blockers, independent of the reference's missing `luaotfload`.
  (1) `PrimitiveMask::allows(LuaTeX)` inherits the PDFTEX bit, so
  `\pdftexversion`/`\pdftexrevision` exist and l3kernel builds
  `c_sys_engine_str = luatexpdftex`; `\sys_if_engine_luatex` is then false
  and fontspec aborts.  (2) The true LuaTeX surface omits the old pdfTeX
  `\pdf*` names (and `\filesize`, `\strcmp`, `\TeXXeTstate`, ...); a scan of
  all 727 eqtb names against pdflatex/xelatex/lualatex found ~70 mask
  mismatches.  (3) Removing the PDFTEX inheritance makes l3kernel take its
  LuaTeX branches, which rely on Lua-defined token commands from
  `expl3.lua` (`token.set_lua`), synchronous `token.scan_*` callbacks into
  TeX input, `lua-uni-data` tables, and persistence of those command ids
  across format dump/load; Prelum currently drops `token.set_lua` in
  `LuaHostChanges::tokens` (only `Meaning` is carried), returns
  "requires a host hook" from `token_scan`, stubs `lua-uni-data` empty, and
  has no format-time Lua command table.  A test removing the PDFTEX bit
  builds the format until l3kernel calls `__kernel_codepoint_data:wn`
  (followed by `Undefined control sequence`), so this needs the reentrant
  Lua-command/host-scanner bridge before the corrected primitive masks can
  land.  `\directlua` blank-line handling was fixed separately (GATE-01);
  keep the skipped cases as environment skips meanwhile.
  *Status 2026-12-29 (Lua command bridge, format v21 and Luatex gate):*
  implemented the reentrant Lua command bridge: `Meaning::LuaCall { id,
  expandable }` (format codec tag 18, format version 21), `token.set_lua`,
  token `put_next` batches, synchronous `token.scan_*` via Piccolo
  yield/resume, nested Lua calls during engine scan callbacks, and
  high-water-mark host snapshots; populated the `lua-uni-data` tables from
  UnicodeData/GraphemeBreak/WordBreak files; taught `tex.cprint` to carry an
  explicit catcode through chunks; corrected the primitive masks (LuaTeX no
  longer inherits PDFTEX; `ifcondition`/`suppress*`/`alignmark`/`aligntab`
  and XeTeX/LuaTeX-only names follow the reference probes); LuaTeX macro
  definitions treat `\alignmark` and parameter-character control sequences as
  parameter characters as in LuaTeX; and `status.ini_version` is true during
  `-ini` so `expl3.lua` adds its `\everyjob` reload and restores the Lua
  function table after format load.  `latex-luatex.fmt` builds cleanly
  (8,003,108 bytes, 46,295-byte log), and `package-matrix --compare log
  --lua` is **31 passed / 0 failed / 3 environment skips** across
  pdftex/xetex/luatex (the three Luatex skips still need host `luaotfload`).
  Full workspace release tests are **2620 passed / 0 failed**; tools tests
  277 pass; release CLI `latex-format` and `latex-corpus` gates pass, and
  harness/layers/obligations/primitives/refspec/luatex-tests/plain-corpus/
  lua-replay/trip/etrip/pdftex-tests/xetex-tests gates pass; wasm32 checks
  for input/expand/format/lua are clean.  Remaining LuaTeX caveats: default
  `\outputmode` is still DVI in a Prelum format (l3backend-dvips) because
  `luatexconfig.tex` defaults are not applied, and `token.set_macro` has no
  CLI host hook yet (blocks `\lua_load_module:n`/l3backend-luatex.lua).
  *Status 2026-12-29 (LuaTeX defaults, token.set_macro, format v22):*
  added the CLI `token.set_macro` host hook (optional catcode-table selector,
  `global`), LuaTeX defaults `\outputmode=1` and A4
  `\pagewidth`/`\pageheight` (39158276/55380990sp), the `\pdfvariable`
  keyword surface used by l3backend/hyperref (`majorversion`,
  `objcompresslevel`, `linkmargin`, token-list `pageattr`/`pageresources`/
  `pagesattr` and dedicated slots for `xformattr`/`xformresources`/`pkmode`/
  `trailerid`), `\pdfextension glyphtounicode` consuming two token lists,
  `char_given` tokens from `token.put_next` restoring as chardef meanings, and
  positive catcode-table selectors for Lua `tex.print`/`tex.sprint` (host
  valid-table snapshot plus engine tokenization under the selected table).
  Format v22 now serializes every catcode table (`Lexer::catcode_tables`/
  `restore_catcode_tables`), so `\catcodetable@string` etc. survive a dump;
  that was the root cause of the pdftexcmds `\pdf@shellescape` failure
  (`catcode`\0=9` active table vs table 2 output).  `l3backend-luatex.def`
  and `.lua` now load through `\lua_load_module:n`, and the LuaTeX PDF
  backend path renders documents.  Verified: workspace release tests
  **2627 passed / 0 failed**; `package-matrix --compare log --lua` is
  **31 passed / 0 failed / 3 environment skips** across pdftex/xetex/luatex
  (the 3 skips remain reference `lualatex` missing `luaotfload`); clippy
  `-D warnings`, wasm32 checks, `check-layers.py` and obligations are clean.
  Added tests for `pdfvariable` keywords, `glyphtounicode`,
  `char_given` put_next, the catcode-table output selector, and format
  round-tripping of multiple catcode tables.  Remaining caveats: lpeg in
  `l3backend-luatex.lua` remains a tolerant stub; `set_macro` values with
  undefined control sequences keep literal fallback tokens; the LuaTeX
  `\alignmark` `\ifx` quirk inside macro bodies is only matched where
  definitions need it.
  *Status 2026-12-30 (third wave closed config-TU):* base `config-TU` is
  **38 passed / 0 known** for LuaTeX and XeTeX (and default testfiles
  1785/0): `name:` OpenType family/style resolution and color/szss/nominal-
  character/ligature-hyphenation semantics, math kern italic subtypes,
  XeTeX accent zone snapping and dash-break words, `\pdfdest` whatsit
  descriptors, and Lua control-character transcript normalization.
  `luatex-tests.py` 1/0 and `lua-replay.py` are green; workspace release
  tests **2628 passed / 0 failed**.  Remaining caveats: lpeg in
  `l3backend-luatex.lua` is still a tolerant stub; luaotfload is a host
  shim (font scanning/color/nominals), not the full Lua package;
  `set_macro` undefined-cs fallback and the `\alignmark` `\ifx` quirk
  remain.
- [ ] **GATE-01 — Package/class matrix and log parity.**
  Extend `corpus/latex2e` (currently 6 docs) to curated matrix: amsmath
  (first blocker fonts/showoutput), graphics, hyperref, fontspec,
  unicode-math, babel/polyglossia, microtype, book/report/beamer/memoir;
  normalized log comparison + structural/pixel compare against pdflatex/
  xelatex/lualatex.  Gate: new matrix tool command; refs skips visible.
  *Status 2026-12-21:* Added `corpus/packages/` with 12 tiny deterministic
  docs (amsmath, graphics, hyperref, fontspec, unicode-math, babel,
  polyglossia, microtype, book, report, beamer, memoir),
  `tools/package-matrix.py` (personality selection, kpsewhich package/class
  dependency resolution, normalized marker/full log compare, SVG-vs-PDF
  pixel compare, visible skips, JSON report, baseline/record) and 25 unit
  tests in `tools/tests/test_package_matrix.py`.  Full gate remains open:
  most matrix cases still fail Prelum package loading/log or pixel parity
  (e.g. microtype, unicode input/output), no comprehensive
  `corpus/packages/baseline.txt` has been recorded, and LuaLaTeX/fontspec
  references fail on this host because `luaotfload` is missing.  Survey
  `--personality pdftex --compare log`: 7/9 pass (amsmath, beamer, book,
  graphics, hyperref, memoir, report); `babel` fails on missing language ini
  lookup and `microtype` fails on undefined control sequence in
  `microtype.cfg`/size commands.  The existing `latex-corpus` gate and its 6
  docs are untouched.
  *Status 2026-12-22:* Full matrix run with `--cli target/release/prelum
  --personality pdftex,xetex,luatex --no-build-format --jobs 4` (formats
  v15; `corpus/packages/` now has 13 docs including GATE-03 `protrusion`):
  log-only `--compare log`: **34 cases, 8 passed, 23 failed, 3 skipped**
  (pdftex 8/10 pass log: amsmath, babel, beamer, book, graphics, hyperref,
  memoir, report; microtype panics at
  `crates/prelum-expand/src/interp.rs:3243:14` "there is always a level";
  protrusion lacks `\pdfprotrudechars`; all 12 xetex cases fail at startup
  with undefined `\@@data@glyphtounicode`/`@cmex` in `\everyjob` after the
  xetex format build emits `Missing \begin{document}`/corrupted NFSS;
  luatex has 9 startup failures on undefined `\attributedef`/
  `\attributezero` and 3 visible reference skips because host `lualatex`
  lacks `luaotfload` for fontspec/polyglossia/unicode-math).  Default
  `--compare both`: **34 cases, 0 passed, 31 failed, 3 skipped**; the 8
  log-passing pdftex cases still differ in pixels (amsmath/babel/book/memoir/
  report first-difference, beamer ink 1456x999 vs 1457x1075, graphics
  20x41 vs 20x41 pixels, hyperref ink 66x29 vs 80x41).  Comprehensive
  baseline recorded at `corpus/packages/baseline.txt`: **31 failure ids,
  3 visible skips excluded**; rerun default exits 0 with 31 known / 0 new
  / 3 skipped.  Tooling fixes: babel/polyglossia language options now
  resolve `english.ldf`/`babel-english.tex`/locale dirs through kpsewhich
  (babel:pdftex log now passes); `--record` is shrink-only (refuses new
  failures on a non-empty ledger, keeps unrun entries, preserves skips out
  of the ledger); `first_log_problem` includes context lines; 32
  package-matrix unit tests (204 tools tests total) pass, `check-layers.py`
  0 problems.  Checkbox remains open for the engine blockers above and for
  xetex/luatex format/log parity plus pixel parity.
  *Status 2026-12-22 (pixel triage):* Same-reader PDF cross-check
  (`pdftoppm -r 300 -hide-annotations`) shows Prelum and reference PDFs
  render **identically** (0 differing ink pixels; memoir/hyperref PNGs
  byte-identical) for amsmath, babel, book, report, memoir and hyperref, so
  their layout and font outlines are correct; the SVG-vs-PDF failures are
  reader hinting/quantization, not writer or font geometry.  Single-word
  pages are almost all antialiased edge: SVG-vs-PDF diff is 17.90-22.52%
  of the ink box at 300dpi (amsmath 9.63% over its larger ink area), at
  600dpi 4.61-13.39%, and resvg vs pdftocairo-SVG 2.30-2.70%; the reference
  PDF glyph paths are quantized to 1/64pt (`1.09375` vs our exact
  `1.095896`).  `hyperref`'s reference PDF also has a cyan link border
  annotation (`/Rect [132.772 656.239 151.092 665.15]`, `/Border [0 0 1]`)
  that poppler paints (ref ink 80x41 vs 66x29); Prelum scene ignores
  `pdf:annot` and the CLI passes no annotations, while SVG cannot represent
  PDF annotations.  Non-graphicx article docs have a tight Prelum page
  (`amsmath`/`report`/`babel` 405.479452x630.635118pt, `book`
  378.580324x625.018607pt) against reference A4 595.276x841.89pt because
  Prelum formats leave `\pdfpagewidth`/`\pdfpageheight` at 0pt while the
  reference site config sets A4; graphicx/memoir/hyperref letter 612x792 and
  beamer 362.834728x272.126149 match.  Two genuine non-writer causes
  remained before the fix entry below:
  `graphics.tex`'s rotated rule is drawn at x=13.22..18.20bp instead of
  the reference 133.77..138.75bp (y=124.80..134.765bp correct; turn matrix
  `[0,-1,-1,0,18.201733,134.764622]` vs expected right edge 138.7497bp)
  because `prelum-scene` `rule_rect` reuses `micro_gs::Interpreter::text_place`'s
  flip-conjugated matrix for a raw `ps:` rotation special with no
  `@beginspecial`, negating the page-space rule's c/d term (scene/micro-gs
  owned; outside allowed writer crates), and `beamer`'s vertical layout
  differs (`pdftotext` title yMin 28.115 vs 11.101, body 131.538 vs 121.488;
  x and page size match).  No writer/font fix in the allowed crates is
  indicated; baseline stays 31 failure ids.
  *Status 2026-12-22 (rotatebox transform fix):* Fixed the genuine
  `graphics` mismatch in `crates/micro-gs/src/lib.rs`
  (`Interpreter::text_place`): a raw page-level `ps:` special such as
  graphicx's `rotatebox` (`gsave currentpoint currentpoint translate 90 neg
  rotate neg exch neg exch translate`) has no `@beginspecial` frame, so its
  CTM already maps y-down coordinates relative to the DVI origin.  The
  picture branch had subtracted an anchor and flip-conjugated `c`/`d`,
  placing the rotated rule at x=13.22..18.20bp (turn matrix
  `[0,-1,-1,0,18.201733,134.764622]`) instead of 133.77..138.75bp and
  sending rotated text like `\rotatebox{90}{hello}` off-page.  `text_place`
  now returns the unanchored page-relative point and raw CTM (plus page
  origin) when no picture frame is open, keeping the anchored/flipped path
  for `@beginspecial`; `graphics`-equivalent minimal fixture now yields SVG
  `matrix(0 -1 1 0 133.768358 134.764622)`, matching the reference ink box
  (residual 41/820 = 5.00% is edge AA on a 20x41 rule, so the known
  `graphics:pdftex` pixel id remains).  Regression tests:
  `a_page_level_rotation_places_text_in_page_coordinates` and
  `a_beginspecial_rotation_keeps_its_anchor` (micro-gs);
  `rule_success_a_rotatebox_places_its_rule_about_the_cursor` and
  `rule_success_a_rotatebox_turns_its_text_about_the_cursor`
  (prelum-scene).  Verified `cargo test --release -p micro-gs -p
  prelum-scene`, clippy `-D warnings` (all targets, no-deps), wasm32 check
  (`--locked --target wasm32-unknown-unknown`), and `check-layers.py` (0
  problems).  Remaining gaps: page-size defaults (`\pdfpagewidth=0` in
  Prelum formats vs reference A4), `beamer` vertical layout, hyperref link
  annotations/comparator, reader hinting on tiny text pages, and the
  xetex/luatex/microtype/protrusion engine blockers; baseline stays 31
  failure ids.  A bounded package-matrix rerun after the fix hit a
  concurrent `prelum-expand`/format mismatch (`Extra }` at
  `\begin{document}`; isolated format build `Missing number`), so the
  end-to-end graphics geometry was checked through the scene/SVG fixture
  and existing reference PDF instead.
  *Status 2026-12-22 (page-size defaults, pdftexconfig primitives, true units):*
  `tools/package-matrix.py` now builds the pdfTeX format from a generated
  `pdflatex.ini` wrapper that loads the reference `pdftexconfig.tex` (A4
  `\pdfpagewidth`/`\pdfpageheight`, origins, PDF 1.7 config) before
  `latex.ltx`; `\pdfoutput=0` is reset after the config so packages stay on
  the DVI driver path while Prelum lacks PDF-only primitives.  The wrapper and
  config are refreshed on content change and included in format staleness;
  `format_source` has a unit test (33 package-matrix tests).  `prelum-expand`
  implements the config primitives and TeX `true` units: `eqtb` IntPar
  `\pdfcompresslevel` 9, `\pdfobjcompresslevel` 0, `\pdfdecimaldigits` 3,
  `\pdfimageresolution` 72, `\pdfpkresolution` 0, `\pdfmajorversion` 1,
  `\pdfminorversion` 4 and DimenPar `\pdfhorigin`/`\pdfvorigin` 4,736,286
  (the `1 true in` value LaTeX's shipout origins expect); `scan_dimen` handles
  `true` with magnification compensation and `IllegalMagnification`
  diagnostics (`crates/prelum-expand/tests/pdf_params.rs`, 4 tests).
  `tools/primitives.baseline` shrank by 13 entries (the LuaTeX attribute/
  lastnamedcs/pdfvariable additions plus these 9 pdf primitives).  A deferred
  page-contribution regression exposed by the article gate was fixed:
  `break_paragraph` now measures the last packed line for `\predisplaysize`
  before it becomes a page contribution, so the full display skips match
  TeX (article probe `[PRE=-16383.99998pt]` became the natural width) and
  `a_latex_document_sets_the_same_page_as_pdflatex` passes.  A4 page size now
  matches the reference (`amsmath.svg` 595.275590 x 841.889758pt);
  `--compare log --personality pdftex` remains 8/10 passing (only known
  microtype panic and protrusion `\pdfprotrudechars` gap), while default
  pixel mode remains 0/10 passed for the same known failure ids because SVG
  vs PDF hinting still differs (beamer is now a real 1456x999 vs 1457x1075 ink
  mismatch rather than a timeout).  Verified: `prelum-expand` tests,
  `prelum-cli --features lua,pdf` tests, clippy/wasm/check-layers, etrip 3833,
  trip 82 (floor updated).  Remaining: beamer vertical layout, hyperref link
  annotations, microtype panic, protrusion/PDF primitives, xetex/luatex
  format parity, and the known pixel hinting delta.
  *Status 2026-12-22 (pdftex PDF-output mode):* Removed the format wrapper
  `\pdfoutput=0` reset in `tools/package-matrix.py` (pdflatex.ini now loads
  `pdftexconfig.tex` + `latex.ltx` only; wrapper test updated and
  `python3 -m unittest tools.tests.test_package_matrix -v` passes).  With the
  PDF primitives from PDF-04 and the scene whatsit pipeline, pdftex
  `--compare log` is **10/10 passed** (amsmath, babel, beamer, book,
  graphics, hyperref, memoir, microtype, protrusion, report); beamer no longer
  hits the missing-primitive error loop.  Same-renderer PDF cross-check
  (`prelum -T pdf` vs reference `pdftoppm -r 300 -hide-annotations` PIL diff):
  **9/10 docs 0 differing pixels**, beamer 53 px residual (bbox
  125..1489 x 517..1120, mostly bottom-right nav icons plus ~6 px near title;
  investigating coordinate/stroke quantization; `prelum-pdf` colour rounding
  fix reduced beamer from 1766 to 53 px).  Default `--compare both` still
  fails all 10 pdftex cases by design because the matrix rasterizes our SVG
  against the reference PDF (SVG-vs-PDF hinting); `corpus/packages/baseline.txt`
  unchanged (still 31 failure ids).  Remaining: beamer residual px, PDF
  metadata/annotation emission, Widths TFM fill, full etrip/trip/tools gates
  after the wrapper change, and existing xetex/luatex blockers.  Verified:
  touched-crate release tests, clippy `-D warnings`, locked wasm32 check,
  `tools/check-layers.py` 0, `tools/check-primitives.py` 207 gaps; new
  regression tests in `tests/pdf_primitives.rs` (10) and
  `tests/pdf_whatsit.rs` (3).
  *Status 2026-12-22 (beamer frametitle + integration gates):* Fixed the
  driver-independent beamer frametitle split: `\unhcopy` in vertical mode now
  backs the token up before `new_graf(true)` so `\everypar` sees the empty
  paragraph list (the LaTeX 2027 paragraph hooks take the indent box out
  first), and `\unvbox`/`\pagediscards`/`\splitdiscards` in horizontal mode
  insert `\partoken` before the command so the `\par` macro and hooks run
  before unboxing; `\char` and `\noboundary` in vertical mode take the same
  back-input path (`crates/prelum-expand/tests/par.rs`, two new tests).
  `tools/package-matrix.py` now passes the dvips `tex.pro` directory found by
  `kpsewhich` to the input path (`prologue_input_dirs`, unit-tested), which
  the DVI `ps:` path needs for pgf's `pgfe` rectangle helper. Integration
  verification after the subagent stop: full `cargo test --release
  --workspace --no-fail-fast` passes; `etrip` 3833 lines; `trip` 82 (floor
  82); `tools` unittest 257; `check-layers` 0; `check-primitives` 207 gaps;
  pdftex `package-matrix --compare log` 10/10; touched-crate clippy/wasm
  clean; `prelum-webmap` citation lock re-blessed for four pdftex lines and
  `tex.web:21108`. Remaining: beamer 53 residual PDF pixels (coordinate/
  stroke/font-size quantization and `/Widths`), PDF metadata/annotation
  output, and xetex/luatex blockers.
  *Status 2026-12-22 (beamer PDF pixel residual closed):* `prelum-scene`
  quantizes PDF literal origins to 3 decimals (`\pdfdecimaldigits`) before
  emitting deltas; `prelum-pdf` writes bottom-up PDF page coordinates without
  a global flip, rounds page boxes to 3 decimals and font sizes to 4, and
  fills Type 1 `/Widths` from TFM metrics via `Fonts::type1_width`;
  `prelum-cli` attaches TFM widths.  Same-renderer PDF comparison now gives
  **0 differing pixels** for beamer and all 10 pdfTeX matrix docs (poppler/
  mupdf/torcular); `prelum-pdf` 47 integration + golden tests and
  `prelum-scene` tests pass.  `corpus/packages/baseline.txt` stays at 31
  ids because default pixel mode compares Prelum SVG with reference PDF
  hinting; remaining matrix blockers are xetex/luatex format parity,
  microtype/protrusion residuals (`pdftex` now 10/10 log-passing).
  *Status 2026-12-29 (log matrix clean; skips diagnosed):* resolved the last
  three known failures.  `babel:luatex` was an engine bug in `\directlua`:
  TeX reads a blank line as a `\par` token, and the Lua chunk converter
  emitted literal `\par` into the Lua source (lexer error); LuaTeX writes it
  as a newline, now implemented by `tokens_to_lua_string` with a regression
  test.  `beamer:luatex` was an input-path gap: Prelum lacked the system
  Latin Modern `ot1lmss.fd` (and newer `ot1lmr.fd`), so NFSS fell back to
  cmss and the width differed; `default_font_definition_dirs` now resolves
  `lmodern.sty`/`ot1lmss.fd` through kpsewhich before the reference support
  tree.  `polyglossia:xetex` was a format-input gap: the refs support
  `hyphen.cfg` is minimal and lacks `\adddialect`/`\l@english`, while the
  reference format uses babel's system `hyphen.cfg`; the same helper now
  resolves `hyphen.cfg` through kpsewhich before the support tree.  Full
  `package-matrix --compare log --personality pdftex,xetex,luatex --lua`:
  **31 passed / 0 failed / 3 skipped**; `corpus/packages/baseline.txt` is
  empty.  The three skips (`fontspec`/`polyglossia`/`unicode-math` luatex)
  are confirmed environment failures: the reference `lualatex` has no
  `luaotfload` (`kpsewhich luaotfload-main.lua` fails), and the skip reason
  now says so explicitly.  Probing Prelum on those skipped cases exposed an
  architecture gap tracked under LUA-01 (below): LuaTeX's personality still
  inherits the PDFTEX primitive mask, so l3kernel sees `pdftexversion` and
  computes `c_sys_engine_str=luatexpdftex`; correcting it triggers l3kernel's
  LuaTeX branches needing `token.set_lua` token commands, reentrant
  `token.scan_*`, and populated Unicode data, none of which are wired yet.
  *Status 2026-12-30 (all LuaTeX matrix cases are environment skips):*
  Prelum's luaotfload support now produces TU/Latin Modern output while the
  installed reference `lualatex` lacks luaotfload and falls back to OT1
  (exit 0, log `Error in luaotfload: reverting to OT1`).
  `package-matrix.py` now skips any `lualatex` reference whose log reports
  the luaotfload error, regardless of exit code.
  `package-matrix --compare log --lua` is **22 passed / 0 failed / 12
  environment skips** (all LuaTeX cases), baseline empty.  Remaining: pixel
  hinting/quantization matrix and `\pdfadjustspacing`/margin-kern variation.
- [ ] **GATE-02 — Opt-in LaTeX bundles and remaining reference gates.**
  `required/firstaid` (39 lvt), `required/latex-lab` (420 lvt, pdftex+luatex),
  `required/cyrillic`; J2 trip DVI, J7 PDF oracle, J9 LuaTeX corpus, J10 XDV,
  J11 images, J12 shaping, J13 incremental replay, J14 fuzz.
  *Status 2026-12-21:* Added `tools/gate02.py`, an 11-entry matrix reusing the
  existing tools (`bundle:firstaid`, `bundle:latex-lab`, `bundle:cyrillic`,
  `j2-trip-dvi`, `j7-pdf-oracle`, `j9-luatex-corpus`, `j10-xdv-parity`,
  `j11-images` visible SKIP, `j12-shaping`, `j13-incremental-replay`,
  `j14-fuzz`) with `--only`, `--list`, `--json PATH`, `--strict-skips`,
  `--cli`, `--work`, `--limit`, `--fuzz-seed/count`, `--xdv-mode`,
  `--renderer`, `--timeout`; opt-in bundle ledgers live under
  `tools/gate02-baselines/` (none recorded yet).
  `tools/latex-testfiles.py` gained `--baseline PATH`; `tools/latex-format.py`
  now runs `cyrillic/cyrlatex.ins` and checks `ot2enc.def`/`t2aenc.def`;
  `tools/trip.py --dvi` compares two-pass trip DVI command streams;
  `tools/pdf-oracle.py` wraps SVG/PDF pixel parity; `tools/xdv-parity.py`
  wraps Prelum-vs-XeTeX XDV rendered parity; `tools/edit-replay.py` resolves
  relative `--cli`.
  Real subset `gate02 --only j2-trip-dvi,j7-pdf-oracle,j9-luatex-corpus,
  j11-images,j13-incremental-replay,j14-fuzz --cli target/release/prelum`:
  3 pass (luatex-tests 0 pass/1 known; edit-replay warm+check-final PASS;
  fuzz seed 3/2 PASS 0/2), 1 visible SKIP (j11 images: pdftex image fixtures
  absent, PDF-05 open), 2 FAIL (trip DVI differs at command 1: 802 vs 992
  commands; SVG/PDF differ 197/173056 px = 0.11384%, largest 159/255).
  `xdv-parity --mode rules` PASS 0/12772 px; `--mode text` FAIL ink boxes
  399 vs 391; `trip.py` complaint frontier still 72/197.
  Bundle listing works (firstaid build+config-TU 66 cases; latex-lab build 19,
  pdftex configs 337; cyrillic 2) but full opt-in runs were not executed
  because cached formats are stale (version 13/14 vs engine 15) and a rebuild
  timed out; `latex-testfiles` still lacks `luatex` engine mapping (J9 /
  latex-lab luatex configs pending), opt-in baselines are unrecorded, J12
  shaping was not run (needs a format build; luaotfload absent), and J11 has
  no image corpus gate.  All 147 tools unit tests pass (27 new), `py_compile`
  and `check-layers.py` are clean.  Gate remains open.
  *Status 2026-12-21 (follow-up):* `tools/latex-testfiles.py` now maps
  `luatex` -> `--personality luatex --lua` (format stem
  `latex-luatex.fmt`, header byte 2), passes `--lua` to both format builds
  and case runs, probes the CLI for the `lua` feature with a visible SKIP,
  and exposes `--luatex` for mixed-engine configs (LuaTeX-only configs run
  by default).  Also added recursive kpsewhich dependency resolution and
  reference input dirs (`pdfmanagement`, `tagpdf`, `graphics-def`, `mwe`).
  `--list` smoke: config-OR-luatex 13 cases, latex-lab build 19 (38 with
  `--luatex`), firstaid config-TU 2 (4 with `--luatex`); one real
  config-OR-luatex case built a 16.4 MB `latex-luatex.fmt` and ran (failed
  with undefined `\attributedef`/no START-TEST-LOG marker, remaining gap).
  `tools/lua-replay.py` resolves relative `--cli` and prints a visible SKIP
  when the CLI lacks `--features lua`; `tools/gate02.py` probes the same
  feature for `j9-luatex-corpus`/new `j9-lua-replay` and gained
  `--no-build-format`.  Recorded opt-in ledgers with the release CLI and
  cached v15 formats (`--no-build-format`): firstaid -> 2 passed/64 known
  failures (66 cases ran; `tools/gate02-baselines/firstaid.baseline`);
  cyrillic -> 1 passed/1 known failure (2 cases ran; xetex missing
  `wnr10.tfm`; `cyrillic.baseline`).  latex-lab full 337-case run timed out
  at 320s and was left unrecorded (build config 19/19 failed); shaping
  baseline still unrecorded.  `gate02 --only bundle:firstaid,bundle:cyrillic
  --no-build-format` => 2 PASS; `--only j9-luatex-corpus,j9-lua-replay`
  => 2 PASS with the lua-enabled release CLI; the debug CLI lacks lua and
  produces visible SKIP.  All 157 tools tests pass, `py_compile` clean,
  `check-layers.py` 0 problems.  Follow-up XDV fix: after `prelum-dvi`
  started writing classic `fnt_def`/`set_char` for TFM fonts in XDV,
  `gate02 --only j10-xdv-parity` now PASSes with 0/11284 text pixels
  differing (previously ink boxes 399 vs 391); combined
  `--only j10-xdv-parity,j13-incremental-replay,j14-fuzz` => 3 passed/0
  failed (j14 0 of 2 documents differ).  Gate remains open for J2/J7/J11/J12
  and latex-lab/shaping baselines.
  *Status 2026-12-21 (J7/latex-lab follow-up):* With the 02:31 pdf-enabled
  release CLI, `gate02 --only j7-pdf-oracle --cli target/release/prelum`
  still failed at the same **197/173056 pixels (0.11384%, largest 159/255)**;
  SVG/PDF ink boxes are identical `(300,300,415,403)`, and the tolerance
  (0.05% / 8-of-255) was not weakened.  The same oracle with `mupdf` passes
  (41/173056 = 0.02369%, largest 14/255) while `torcular` fails
  (427/173056 = 0.24674%, largest 255/255).  The release CLI was rebuilt by
  another agent at 02:55 without the `pdf` feature, so `gate02 --only
  j7-pdf-oracle` now reports a visible SKIP
  (`-T pdf needs a build with the pdf feature`).
  Bounded latex-lab: `gate02 --only bundle:latex-lab --no-build-format
  --limit 5 --cli target/release/prelum` completes honestly with 1 passed/4
  known failures; the bounded ledger `tools/gate02-baselines/latex-lab.baseline`
  records those 4 IDs (comment marks it as the first 5 build cases only).
  First failure is transcript normalization:
  `(documentmetadata-support.ltx (pdfmanagement-init.sty` vs
  `(documentmetadata-support.ltx (../pdfmanagement-init.sty`; with a 15s
  per-run timeout `documentmetadata-latest` times out at run 2.  The full
  latex-lab build config (19 cases, 15s/jobs 8) ran to completion with 19
  failures (several run timeouts); the full 337-case run remains unrecorded.
  Fixed relative `--cli` resolution in `tools/latex-testfiles.py` and added a
  unit test.  Also re-confirmed `j10-xdv-parity` passes both text (0/11284
  pixels) and rules (0/12772 pixels).  All 185 tools tests pass, `py_compile`
  clean, `check-layers.py` 0 problems.  Remaining: J2 trip DVI, J7
  poppler/torcular diff (and pdf feature in release builds), J11 images,
  J12 shaping baseline, full latex-lab/shaping ledgers.  Gate remains open.
  *Status 2026-12-21 (J12 shaping baseline):* Surveyed shaping fixtures:
  wired `corpus/packages/{fontspec,unicode-math,polyglossia}.tex`; reference
  samples exist at `refs/engines/retex/samples/m6/{fontspec-features,
  polyglossia,babel-languages,complex-scripts,bidi}.tex`,
  `refs/engines/retex/samples/m3/unicode-math.tex`,
  `refs/engines/retex/web/seeds/fontspec.tex`, and Tectonic OTF assets
  (`tests/assets/{lmroman12-regular,Inconsolatazi4-Regular}.otf`,
  `tests/tex-outputs/otf_{basic,ot_shaper}.tex`) but are not wired because
  they need external fonts/OTF setup.  Ran the full 6-case J12 matrix
  (`gate02 --only j12-shaping --no-build-format --cli target/release/prelum`,
  cached v15 `target/package-matrix` formats): 0 passed, 3 xetex failures
  (`fontspec:xetex`, `polyglossia:xetex`, `unicode-math:xetex`; Prelum exit 1
  `! Undefined control sequence`), 3 luatex SKIPs (reference lualatex cannot
  load `lmroman10-regular` metrics/luaotfload on this host).  Recorded
  `tools/gate02-baselines/shaping.baseline` (3 entries with provenance
  comment) from that completed run; re-running gate02 now reports PASS with
  `6 cases, 0 passed, 3 failed (3 known, 0 new), 3 skipped` and visible SKIPs
  in JSON.  Relevant tests (`test_gate02.py`, `test_package_matrix.py`,
  `test_latex_testfiles.py`) 67 pass; `py_compile` clean; `check-layers.py`
  0 problems.  Full tools discovery currently has 2 unrelated failures in
  `tools/tests/test_sizes.py` owned by the active PERF-05 agent.  Remaining:
  engine shaping errors for xetex docs, luatex reference host metrics,
  unwired refs samples, plus J2/J7/J11.  Gate remains open.
  *Status 2026-12-21 (J7 aligned fixture):* The 100pt fixture had fractional
  pixel edges (`100pt = 99.6264bp`, `5pt = 4.9813bp`, etc.) and a 72bp page
  offset; SVG/PDF geometry matched, and the differences were 1px antialias
  edge sampling (poppler 197/173056 px = 0.11384%, largest 159/255; torcular
  427/173056 = 0.24674%; mupdf 41/173056 = 0.02369%).  Replaced the fixture
  with a pixel-aligned one: `\hoffset=-1in \voffset=-1in`, page 600bp x 600bp
  = 2500x2500 px at 300dpi, all edges multiples of 150bp (exact TeX sp and
  625 px); it paints a 600x300bp hrule and 150x300bp / 300x300bp vrules,
  exercising page flip, hrule/vrule and distinct widths (coordinates 0, 150,
  300, 600 also scale exactly in float32; 450bp was avoided because it maps
  to 1874.9999 px).  Tolerance remains 0.05% / 8-of-255 and SKIP semantics are
  unchanged.  `gate02 --only j7-pdf-oracle --cli target/release/prelum
  --renderer {poppler,mupdf,torcular}` now PASSes all three renderers with
  **0 of 6,250,000 pixels differing (0.00000%, largest 0/255)**.  Updated
  `tools/tests/test_pdf_oracle.py`; full tools tests **215 OK**, `py_compile`
  clean, `check-layers.py` 0 problems.  Remaining: fractional-edge fixtures
  still show rasteriser edge-sampling differences, and J2 trip DVI, J11
  images, J12 shaping and full latex-lab remain open.
  *Status 2026-12-21 (J2 trip DVI triage):* `tools/trip.py --dvi --cli
  target/release/prelum` fails first at the DVI preamble:
  `preamble magnification differs: ours 1000, pdftex 2000` (trip sets
  `\mag 2000`).  Before the new check, the first command divergence was
  `down4 129236992` (1972pt) vs pdftex `129105920` (1970pt), exactly the
  missing `\voffset=-2pt`; a minimal `\hoffset=3pt \voffset=-2pt` fixture
  likewise showed Prelum omitting both offsets (pdftex emits `right3 196608`
  and `down3 196608`; Prelum only `down3 327680`).  Root cause in
  `prelum-dvi`: `MAG` was hardcoded to 1000 in preamble/postamble and
  `Writer::page` ignored `\hoffset`/`\voffset` despite its `cur_v :=
  height(p)+v_offset` comment; `prelum-cli` also calls the old writer without
  eqtb parameters (not edited per scope).  Added the additive
  `DviParameters { mag, h_offset, v_offset }` plus
  `write_as_with_parameters` / `write_as_with_problems_and_parameters` in
  `crates/prelum-dvi` (defaults preserve old behavior) and test
  `rule_success_parameters_set_mag_and_page_offsets`; `cargo test -p
  prelum-dvi` passes (55 + 15 tests).  `trip.py` now compares preamble
  magnification explicitly (`dvi_magnification` + test), so the gate reports
  the mag mismatch before the command stream.  Remaining after DVI
  offset/mag wiring: engine-level page-builder/error-recovery differences —
  page -5000 box is ours `\hbox(267.7+0.0)x45.0` vs pdftex
  `\hbox(810.4+0.0)x45.0` (insertion/`\everypar` split material), page count
  ours 9 vs pdftex 16, first page lacks `\openout` whatsit nodes, DVI fonts
  differ (ours 3 fonts vs pdftex 4), and trip.log is 3452 vs 7290 lines.
  Default `trip.py` frontier still passes 72/197.  Follow-up wired the CLI call
  to `write_as_with_problems_and_parameters` with eqtb `Mag`/`HOffset`/`VOffset`;
  the preamble mag mismatch and command 1 `down4` offset difference are gone,
  and the first trip-DVI command divergence moved to command 11
  (`down4 80524088` vs `116090475`, insertion/error-recovery owned by expand).
  Full tools tests 220 OK, `py_compile` clean, `check-layers.py` 0 problems.
  Gate remains open.
  *Status 2026-12-22 (J11 image corpus gate):* Added bounded
  `tools/image-corpus.py` with 9 cases.  Reference pdfTeX fixtures
  (`pdftex:jpgcopy`, `pdftex:pdfimage`, `pdftex:pdfobjfile`,
  `pdftex:pdfreuse`) are located under
  `refs/engines/texlive-source/texk/web2c/pdftexdir/tests` with assets under
  `.../web2c/tests` (local `tools/fixtures/web2c-tests` fallback), copied into
  per-case work dirs, run with `--input-dir`/`--font-dir`, and checked with
  the reference `.test` semantics: JPEG bytes in the PDF (`jpgcopy`), PDF
  file objects (`pdfobjfile`, with its binary assets synthesized as the
  `.test` does), `same`/`copies` PDF equality (`pdfreuse`, whose input PDFs
  are generated by reference pdftex or visibly skipped when pdftex is
  absent), and a written PDF (`pdfimage`).  Direct probes: `special:psfile-eps`
  PASSes with a deterministic valid 2x2 PNG wrapped in Photoshop-style EPS
  ASCII85 — DVI keeps the `psfile=` special, PDF contains `/Subtype/Image`,
  and SVG `--outlines` contains `<image>`; `special:xdv-image` PASSes with
  `\special{pdf:image ...}` under `--personality xetex -T xdv`, converted by
  `xdvipdfmx` to an image XObject (`pdf:epdf` with the reference `B.pdf` also
  converts to a Form XObject manually).  Recorded known failures: all four
  pdfTeX fixtures fail on missing primitives (`\pdfximage`,
  `\pdfrefximage`, `\pdflastximage`, `\pdfcompresslevel`, `\pdfobj`,
  `\pdfpageresources`, ...); `special:psfile-raw` emits no image for raw
  PNG/JPEG (`micro_gs::eps_raster` accepts only a `%!PS` EPS wrapper);
  `special:epsfile-eps` emits no image (top-level parser recognizes only
  `psfile=`); `special:xetex-picfile` fails with `! \XeTeXpicfile is not
  implemented yet` (`\XeTeXpdffile` likewise; `\pdfximage` is undefined under
  xetex).  Default text `-T svg` drops `Op::Image`
  (`crates/prelum-svg/src/lib.rs:801`), while `--outlines` writes it.
  `tools/gate02-baselines/images.baseline` records 2 passed / 7 known failures
  with provenance; `--record` uses the shared shrink-only `texref.judge` rule,
  and missing host fixtures/`xdvipdfmx`/CLI `pdf` feature are visible SKIPs,
  never hiding a Prelum failure.  Wired `j11-images` in `tools/gate02.py`;
  `python3 tools/gate02.py --only j11-images --cli target/release/prelum`
  PASSes (`2 passed, 7 known failures`).  Added 15 tests in
  `tools/tests/test_image_corpus.py` and updated `test_gate02.py` (27 targeted
  tests OK); `py_compile` clean; `check-layers.py` 0 problems.  Remaining:
  PDF-05 image/PDF primitives, raw PNG/JPEG `psfile` and `epsfile=` handling,
  XeTeX native image primitives/XDV image opcode, default SVG text-mode image
  omission, and the bounded corpus (4 reference fixtures + 5 probes; pdfreuse
  `rewrite`/shell-escape mode and pixel-level image comparison are not yet
  exercised).  Follow-up: default text-mode `-T svg` now emits `Op::Image` as
  `<image>` with data URI and adds the xlink namespace when the page has an
  image (new test; SVG suites pass, clippy/wasm clean).
  *Status 2026-12-22 (J11 direct image follow-up):* `micro-gs` now parses
  direct PNG/JPEG `psfile=`/`epsfile=` files and `prelum-scene` recognizes
  top-level `epsfile=` case-insensitively; 12 focused micro-gs/scene tests
  added and all release tests/clippy/wasm32/check-layers pass.  The tools
  gate and `images.baseline` were not edited in this scope; rebuilding the
  CLI and re-recording should clear `special:psfile-raw` and
  `special:epsfile-eps` from the known-failure ledger (see PDF-05 status).
  *Status 2026-12-22 (J11 bounded PDF psfile/epsfile follow-up):* `micro-gs`
  now also places direct `%PDF-` files as `Op::Image` with raw bytes, mime
  `application/pdf`, `interpolate=false`, page-1 MediaBox/CropBox dimensions
  (or 72x72bp fallback), and existing box/`rwi`/`rhi`/CTM geometry; malformed,
  encrypted, and no-page PDFs are rejected without panicking.  `prelum-scene`
  routes top-level `psfile=`/`EPSFILE=` and its codec accepts
  `application/pdf`; 12 focused micro-gs/scene PDF tests were added and
  release tests/clippy/wasm32/check-layers pass (see PDF-05 status).  TeX
  primitives (`\XeTeXpdffile`/`\XeTeXpicfile`, pdfTeX `\pdfximage`) and XDV
  page selection remain open; the tools gate/baseline were again not edited.
  *Status 2026-12-22 (J11 PDF probe and baseline re-record):*
  `tools/image-corpus.py` now has 10 cases including `special:psfile-pdf`
  (generated 12x8bp PDF: DVI special preserved, PDF `/Subtype /Form`,
  SVG `--outlines` application/pdf data-URI `<image>`).  Re-run with
  `target/release/prelum`: `5 passed, 5 known failures` (passing
  `special:psfile-eps`, `special:psfile-raw`, `special:psfile-pdf`,
  `special:epsfile-eps`, `special:xdv-image`; known failures 4 pdfTeX
  primitive fixtures + `special:xetex-picfile`).  Shrink-only `--record`
  left the 5-entry `images.baseline` entries unchanged and corrected the
  provenance comment to 10 cases / 5 passed / 5 known.
  `python3 tools/gate02.py --only j11-images --cli target/release/prelum`
  -> `PASS j11-images ok image-corpus: 5 passed, 5 known failures`
  (`1 passed, 0 skipped, 0 failed`).  31 targeted tests in
  `test_image_corpus.py`/`test_gate02.py` OK, `py_compile` clean,
  `check-layers.py` 0 problems.  Remaining: pdfTeX image/PDF primitives and
  XeTeX picfile/pdffile native path; J11 gate remains open.
  *Status 2026-12-22 (J12 shaping audit):* Re-ran
  `gate02 --only j12-shaping --no-build-format --cli target/release/prelum`:
  PASS with `6 cases, 0 passed, 3 failed (3 known, 0 new), 3 skipped`; the
  baseline was left unchanged.  The 3 xetex failures are not shape-crate
  bugs: the format loads and the docs shape to the reference widths/heights
  (`fontspec` wd 35.89pt/ht 7.05pt) but exit 1 on `<everyjob>` `! Undefined
  control sequence` for `\@@data@glyphtounicode`/`\@@data@glyphtounicode@cmex`
  (a `prelum-expand` conditional bug: a minimal `\ifnum 0=0` + nested
  `\ifdefined\pdftexversion` probe takes the else branch, so
  `target/latex/latex.ltx:22942-22961`'s `\file_get:nnN` branch populates
  `\everyjob` instead of `\input glyphtounicode`).  Secondary log blockers
  outside shape: fontspec omits `script=latn` because expand hardcodes
  `\XeTeXOTcountscripts`/`\XeTeXOTscripttag` and the other `\XeTeXOT*`
  inquiries to 0; polyglossia lacks `\adddialect` because the matrix format
  inputs use `refs/macros/latex2e/support/hyphen.cfg` instead of the system
  babel `hyphen.cfg`; unicode-math hits expand's `[main memory size=1000000]`
  capacity; the 3 luatex cases stay skipped because reference `lualatex`
  lacks `lmroman10-regular` metrics/luaotfload.  Within `prelum-shape`: added
  OpenType layout table queries `script_tags`, `language_tags` and
  `feature_tags` (GSUB/GPOS, XeTeX-compatible default and unknown-language
  behavior) so expand can answer the `\XeTeXOT*` inquiries instead of
  returning zero, bounded the per-font shaping Plan cache at 64 (oldest
  retired), and added Shift-Left unit/integration tests using fontTools-read
  tags for `LinLibertine_R_G.ttf`/`lmroman12-regular.otf`, plan-cache
  reuse/eviction, and an explicit `smcp` feature/cache-isolation test.
  Verification: `cargo test --release -p prelum-shape` 2 unit + 11
  integration pass; strict clippy clean; wasm32 check clean; targeted tools
  tests `test_gate02`(13), `test_package_matrix`(33), `test_xdv_parity`(5),
  `test_latex_testfiles`(28) pass; `check-layers.py` 0 problems.  Remaining:
  wire the shape layout-tag queries into `prelum-expand`'s `\XeTeXOT*`
  primitives and font-spec shaping options, fix the expand everyjob/`\ifnum`
  branch, format/input-dir and LaTeX version alignment, unicode-math
  capacity,   and host lualatex metrics; J12 baseline still records 3 known
  xetex failures.  No expand/tools/baseline files were edited.
  *Status 2026-12-22 (J11 image gate after PDF-output primitives):* Re-ran
  `tools/image-corpus.py` with the pdf-enabled release CLI: `pdftex:pdfimage`
  now passes, so the shrink-only ledger was re-recorded to 6 passed / 4 known
  failures (`pdftex:jpgcopy`, `pdftex:pdfobjfile`, `pdftex:pdfreuse`,
  `special:xetex-picfile`) and `tools/gate02-baselines/images.baseline` lost
  the `pdftex:pdfimage` entry with updated provenance.  `gate02 --only
  j11-images` passes (6 passed, 4 known); a separate snapshot run of
  `j7-pdf-oracle`, `j9-lua-replay`, `j10-xdv-parity`,
  `j13-incremental-replay` and `j14-fuzz` is 5 passed / 0 failed.
  *Status 2026-12-22 (opt-in gate follow-up):* `tools/texref.py` gained
  `external_names` path normalization (`../name` for external texmf inputs,
  `<name>` image paths); `tools/latex-testfiles.py` builds an opt-in
  pdfTeX format via generated `pdflatex.ini` + `pdftexconfig.tex`
  (`--pdflatex-format auto|on|off`, default auto for opt-in bundles),
  tracks wrapper/config staleness, classifies external inputs per case, and
  adds `--build-timeout`/`--run-timeout`; `tools/gate02.py` gained
  `--latex-lab-config`, timeout forwarding, `--dpi`, `--log-mode`, and
  strict-skips inside passing entries.  Fresh v16 format results:
  `firstaid.baseline` 64 → 52 (66 cases, 14 passed, 52 known, 0 new);
  bounded `latex-lab.baseline` 4 → 2 (5 cases, 3 passed, 2 known; full build
  config 4 passed/15 failed, unrecorded new failures left visible);
  `cyrillic` 2 cases 1 passed/1 known; `shaping` 6 cases 0 passed/3 known/
  3 skipped.  `gate02 --only j2-trip-dvi,j7-pdf-oracle,j9-luatex-corpus,
  j9-lua-replay,j10-xdv-parity,j13-incremental-replay,j14-fuzz` gives 6
  passed/1 failed (J2 trip DVI command divergence at cmd 11 still open; J7
  all three renderers 0/6,250,000 pixels; J9 luatex 1 passed/0 known; J10
  text/rules 0 pixels; J13/J14 pass).  Tools 272 tests pass.  Remaining:
  J2 trip DVI engine command stream, latex-lab engine/package surfaces,
  xetex everyjob/format and `wnr10`, J12 expand `\XeTeXOT*`/unicode-math
  blockers, plus base `build:github-0177` UTF-8 `^^XX` regression observed in
  current tree.
  *Status 2026-12-30 (opt-in harness search and firstaid/cyrillic ledgers):*
  `load_config` now applies build-config.lua's `checkdeps` default
  (`maindir/base`) when a bundle does not set it, so `required/cyrillic` sees
  `minimal.cls`; `bundle:cyrillic` is **2 passed / 0 known** with an empty
  ledger.  For `checksearch=true` configs the kpsewhich dependency walk also
  scans the shared reference tree, resolving dynamically loaded driver
  dependencies (`pdftex.def` -> `epstopdf-base.sty`); `bundle:firstaid` is
  **51 passed / 15 known** and its ledger shrank 52 -> 15 (stale entries
  removed).

  Remaining: `required/latex-lab` full matrix still has 283 new failures
  (first `footmisc-19:pdftex`, undefined control sequence vs tagpdf socket
  tracing), and J2/J11/J12 remain open; GATE-02 stays open.
  *Status 2026-12-30 (J11/J12 green, trip-dvi magnification):* after the
  pdfTeX primitive closure, `j11-images` is green at **10 passed / 0 known**
  (`images.baseline` has no entries) and `j12-shaping` passes with
  `--lua` and the Lua feature probe (entry now requires Lua): **3 passed**
  (fontspec/polyglossia/unicode-math xetex), **3 skipped** (reference
  lualatex lacks luaotfload), **0 known**, `shaping.baseline` emptied.
  `prepare_mag` (tex.web:6132) now freezes `\mag`: first `true` dimension or
  shipout sets the frozen value, a later change reports
  `Incompatible magnification (...); the previous value will be retained
  (...).` and reverts, and an illegal value reports and becomes 1000;
  `write_dvi` runs it before the postamble.  `j2-trip-dvi` now passes the
  preamble magnification check (2000 matches pdftex) and still diverges at
  DVI command 11 (`down4` differs, page-builder/error-recovery owned by
  expand), so J2 remains open.  Test
  `prepare_mag_freezes_and_reverts_later_changes`; full workspace tests
  **2641 passed / 0 failed**, tools 279, wasm/layers/clippy clean,
  `trip.py` frontier still 88/88.
- [ ] **GATE-03 — Microtype hooks/protrusion (A7) and package PDF features.**
  Protrusion/expansion behaviour, margin kern primitives, PDF microtype
  primitives after PDF writer; microtype matrix docs + pixel compare.
  *Status 2026-12-21:* Added `corpus/packages/protrusion.tex` (tiny
  pdfTeX-only `\pdfprotrudechars`/`\lpcode`/`\rpcode` +
  `\leftmarginkern`/`\rightmarginkern` marker document; reference pdftex
  emits `lk=-1.0pt|rk=0.0pt`) and `tools/gate03.py` for the focused
  microtype/protrusion/PDF-package matrix (`--group microtype|pdf|all`,
  `--file`, `--personality`, `--compare log|pixels|both`, optional `--dvi`
  DVI-vs-SVG through `tools/svg-dvi.py`, JSON summary, visible skips,
  baseline/record under `tools/gate03-baselines/`).  Failures now keep
  `panic`, `first_error` (with log context), `stderr_detail` and
  `reference_markers`; `tools/package-matrix.py` also surfaces the Rust
  panic line/message instead of the trailing `RUST_BACKTRACE` note and
  resolves relative `--cli` before changing cwd.  Survey at `--group
  microtype --no-build-format --cli target/release/prelum`: 4 cases, 0
  passed, 4 failed, 0 skipped.  `microtype:pdftex` exits 101 with no log:
  `panicked at crates/prelum-expand/src/interp.rs:3243:14: there is always a
  level` (push_node from the non-immediate `\write` in `\clearpage`'s
  `\@@write\m@ne{}`; a microtype-loaded run also panics on any later
  non-immediate write after `\newpage`).  Capturing the load log before
  shipout (`\@@end` probe) shows the first Prelum error is `! Undefined
  control sequence: \pdfmatch` at `microtype.cfg` l.75 (from
  `microtype-pdftex.def`'s `\MT@ifint`/`\MT@ifdimen`; 122 diagnostics incl.
  `\MT@get@size@`), then at `\begin{document}` `\pdfprotrudechars` is
  undefined via `\MT@setup@protrusion`; with `\pdfoutput=1` (reference
  PDF mode; Prelum default `\pdfoutput=0` reports DVI) `\pdfadjustspacing`
  fails via `\MT@setup@expansion`.  Probe-measured missing microtype
  primitives: `pdfmatch`, `pdfprotrudechars`, `pdfadjustspacing`,
  `pdffontexpand`, `pdfcopyfont`, `pdfnoligatures`, `pdffontsize`,
  `pdfprependkern`, `pdfappendkern`, `pdfadjustinterwordglue`; present but
  inert: `lpcode`/`rpcode`/`efcode` etc. storage only and
  `\leftmarginkern`/`\rightmarginkern` always 0pt (no protrusion).
  `protrusion:pdftex` exits 1 at l.6 `! Undefined control sequence:
  \pdfprotrudechars`; reference markers `lp=100|rp=100`,
  `lk=-1.0pt|rk=0.0pt`, `wd=20.0pt`.  `microtype:xetex`/`luatex` reference
  xelatex/lualatex succeed, but Prelum exits 1 in format `<everyjob>` at
  missing `\@@data@glyphtounicode` / `\attributedef` (format/everyjob
  blockers).  `refs/` and pdftex/xelatex/lualatex plus pdftoppm/resvg/dvitype
  are available; `gate03 --group pdf --personality pdftex --compare log
  --dvi` passes graphics/hyperref (log + DVI/SVG), while default SVG-vs-PDF
  pixels still fail graphics/hyperref (visible).  `python3 -m unittest
  discover -s tools/tests -p 'test_*.py'` 183 pass (13 new gate03 + 2 new
  package-matrix); `py_compile` clean; `tools/check-layers.py` 0 problems;
  baseline not recorded so the four microtype failures stay visible.  Still
  open: engine primitives above, real protrusion/expansion + margin kern
  insertion and margin-kern width reporting, `\pdfoutput` PDF-mode default,
  shipout/output level-stack panic, xetex/luatex format `<everyjob>` data,
  and recording the microtype baseline once the engine moves.

  *Status 2026-12-22 (pdfmatch, micro-typography primitives, level-stack hardening):*
  `prelum-expand` now implements pdfTeX's `\pdfmatch`/`\pdflastmatch`
  (bounded POSIX-ERE-style matcher with `icase`, `subcount`, captures and
  `start->text`/`-1->` results) plus the integer switches
  `\pdfadjustspacing`, `\pdfprotrudechars`, `\pdfadjustinterwordglue`,
  `\pdfprependkern` and `\pdfappendkern`; `tools/primitives.baseline`
  shrank by 7 entries (238 known gaps).  The output-routine cleanup no longer
  pairs every group with a nest level (only group kinds that own a level pop
  one) and `pop_level` keeps the base vertical level as an invariant, so an
  unbalanced output routine reports diagnostics instead of panicking later in
  `push_node`; new regression `rule_failure_unbalanced_output_routine_keeps_the_base_level`
  plus `tests/pdfmatch.rs` (4 tests).  Probe: `microtype:pdftex --compare log`
  now **passes** (log parity, up from a panic); `protrusion:pdftex` now loads
  and differs only in the real margin-kern value (`lk=0.0pt` vs `-1.0pt`),
  which remains the A7 protrusion work.  Verified: `cargo test --release -p
  prelum-expand`, clippy `-D warnings`, wasm32 check, `tools/check-layers.py`
  0, `tools/check-primitives.py` 238 known gaps nothing new, webmap citations
  re-blessed.  Remaining: actual protrusion/expansion glyph-kern behaviour,
  other microtype PDF primitives (`pdffontexpand`, `pdfcopyfont`, ...),
  `\pdfoutput` PDF-mode default and pixel compare.

  *Status 2026-12-22 (character protrusion, margin kerns, `\pdfprotrudechars`):*
  Implemented pdfTeX A7 character protrusion for the existing primitives.
  `prelum-box` defines shared kern-subtype tag constants and margin-kern tags;
  `prelum-par` gained a `Protrusion` trait, `cp_skipable`-style skip helpers,
  `margin_kern_at`/`margin_kern_ending_at`/`strip_margin_kerns`, `total_pw`
  (pdftex.web:24654), and `build_lines_owned` insertion of negative
  margin kerns (`-round_xn_over_d(quad, lp/rp code, 1000)`) at each line's
  left/right margin after `\leftskip`/before `\rightskip`, preserving
  pdfTeX's parfillskip/penalty/discretionary placement.  `\pdfprotrudechars`
  level 0 inserts nothing; level 1 inserts margin kerns without touching line
  breaking; level 2 also adds `total_pw` to the candidate shortfall
  (`pdftex.web:25197`).  `prelum-expand` wires `\lpcode`/`\rpcode` (clamped
  to [-1000,1000], `\efcode` to [0,1000] like `assign_font_int`), implements
  `\leftmarginkern`/`\rightmarginkern` as pdfTeX's margin_kern readers
  (skipping `cp_skipable` and left/right skip glue; last-line right margin
  stays 0pt behind parfillskip as in the reference), prints
  `\kern... (left|right margin)` in `\showbox`, and removes top-level
  margin kerns when unboxing (`unpackage`, pdftex.web:30181).  New regression
  suite `crates/prelum-expand/tests/protrusion.rs` (7 tests): reference
  marker doc equivalent emits `lp=100|rp=100|lk=-1.0pt|rk=0.0pt|wd=20.0pt`;
  level 0 leaves the box untouched; level 1 inserts both kerns; level 2
  changes line breaks (`hsize=16pt`, `A A A A`: level 1 `[1,1,1,1]` vs level 2
  `[1,2,1]`, matching reference pdfTeX); a non-last line reports
  `lk=-1.0pt|rk=-1.0pt|wd=20.0pt`; unboxing strips margin kerns; char codes
  clamp.  Verified: `cargo test --release -p prelum-expand -p prelum-par
  -p prelum-box` 1403 passed/0 failed; clippy `--all-targets --no-deps -- -D
  warnings` clean; locked wasm32 check clean; `python3
  tools/check-primitives.py` pdftex 445/546, 238 known gaps nothing new;
  `python3 tools/check-layers.py` 0; `python3 tools/etrip.py --cli
  target/release/prelum` **ok** (3833 transcript lines match); `python3
  tools/trip.py --cli target/release/prelum` **ok** (82 complaints agree,
  floor 82); `package-matrix.py --compare log --personality pdftex --file
  protrusion.tex` **1 passed / 0 failed**, `--file microtype.tex` **1 passed
  / 0 failed** (both stale entries in `corpus/packages/baseline.txt` now
  report `baseline can shrink by 1`; shared baseline not edited in this
  scope); webmap citations reviewed and re-blessed (`pdftex.lock` +8 module
  entries; webmap 5/5 pass); tools unit tests 256 pass.  Remaining: font
  expansion (`\pdfadjustspacing`, `\efcode`-driven expanded fonts and
  margin-kern variation) is still absent; `\efcode` is stored/clamped only;
  `\pdffontexpand`, `\pdfcopyfont`, `\pdfnoligatures`, `\pdffontsize`,
  `\pdfprependkern`, `\pdfappendkern`, `\pdfadjustinterwordglue` and
  `\pdfoutput` PDF-mode default remain missing; protrusion pixel compare
  (`--compare both`) still fails on the known Prelum tight-page/resvg
  baseline (first difference at 567,531); microtype xetex/luatex format
  blockers remain.
  *Status 2026-12-28 (GATE-03 focused log matrix green; Unicode math features):*
  `\XeTeXglyph`
  now sets a native glyph node from XeTeX's `scan_int` 0..65535 with
  `measure_native_glyph` metrics (`height_base`/`depth_base` from hhea
  ascent/descent when `\XeTeXuseglyphmetrics=0`); `\XeTeXglyphindex` and
  `\lpcode`/`\rpcode` scan native glyph numbers (`/name`, `u<char>`, int)
  through `scan_glyph_number`.  XeTeX and LuaTeX bind their Unicode math
  names to the wide math-code implementation (`\Umathcode`/`\Umathcodenum`,
  `\Umathchardef`..., `\Umathaccent`, `\Uradical`, `\Udelcode...`; `\Uchar`
  exists under LuaTeX, `\Ucharcat` does not), so `fonttext.ltx` takes its
  TU/Latin Modern branch under LuaTeX; the LuaTeX format now matches
  lualatex's `rm-lmr10` fallback after the missing `luaotfload` revert, and
  `tools/gate03.py` supplies the system map and encoding directories the
  reference engines read through kpathsea.  Native `Node::Glyph` prints
  `\<font> glyph#N` in `\showbox` like XeTeX's `glyph_node`.  Verified:
  `python3 tools/gate03.py --group all --compare log --personality
  pdftex,xetex,luatex --lua` **10 passed / 0 failed / 0 skipped**; workspace
  release tests **2517 passed / 0 failed**; `latex-testfiles` **1785 / 0**;
  `etrip` 3833 lines, `trip` 88 complaints; pdftex/xetex/luatex test gates
  4/1 passed; tools tests 277 pass; clippy and wasm checks clean.  Remaining:
  pixel comparison (reader hinting/quantization on tiny text, no gate03
  baseline yet), font expansion (`\pdfadjustspacing`/`\efcode` expansion),
  and microtype margin-kern variation.
  *Status 2026-12-28 (Unicode math features, caret reduction and OT queries):*
  XeTeX font names now parse `+tag[=value]`/`-tag` OpenType feature switches;
  `OtfFont` applies GSUB alternate lookups (`ssty`) after cmap so the
  script/scriptscript font instances select `two.st`/`two.sts`; native math
  scalar-to-glyph mapping moved to layout time (`MathChar::glyph`,
  `resolve_glyph`, memo digests).  XeTeX/LuaTeX lexers reduce `^^^...` up to
  six carets plus matching hex digits while pdftex keeps `^^X`/`^^XY`, and
  `^^9e` stays one 0x9E byte in 8-bit engines (`latex.ltx`'s `\uccode`
  lines).  `\XeTeXOTcountscripts`/`languages`/`scripttag`/`countfeatures`/
  `languagetag`/`featuretag` answer from `prelum-shape`'s OT tag tables.
  Verified: `unicode-math:xetex` passes; package-matrix log **28 passed,
  3 known, 3 visible skips**, baseline shrunk **35→3**; workspace release
  tests **2619 / 0**; gate03 log **10/10**; tools tests 277; clippy/wasm
  clean; webmap re-blessed.  Remaining: `\XeTeXlinebreakLocale`/
  `\XeTeXinputEncoding`/`\XeTeXdefaultEncoding` and C1/C2/C3/C7 work;
  `babel:luatex`, `beamer:luatex`, `polyglossia:xetex` stay known package
  failures.
  *Status 2026-12-30 (LuaTeX reference skips):* `gate03.py` now skips
  LuaTeX cases whose reference `lualatex` log reports the missing
  luaotfload OT1 fallback (same rule as package-matrix).  `gate03 --compare
  log --lua` is **7 passed / 0 failed / 3 environment skips**.  Remaining
  unchanged: pixel comparison/hinting, font expansion and margin-kern
  variation.

## Parallel workstreams (see `PLAN.md` for ownership matrix)

Subagents may proceed in parallel only inside disjoint scopes:

- **W1 Harness/tools:** P0-H1/H2/H3, GATE-01/02, baselines; no engine edits.
- **W2 Word/ligature/typography:** P0-W1a/b, LATEX-05 paragraph residues;
  `prelum-font-tfm`, `prelum-box`, `prelum-par`, `prelum-hyphen`.
- **W3 Expansion/interpreter:** LATEX-01/02/03/04/06; `prelum-expand`,
  `prelum-format`; serialize edits to shared `eqtb.rs`/`interp.rs`.
- **W4 Math/fonts/XeTeX:** XETEX-01, math/font caches; `prelum-math`,
  `prelum-font-otf`, `prelum-shape`, `prelum-woff2`.
- **W5 PDF/output/images:** PDF-01..05; new `prelum-pdf`, `prelum-scene`
  link op, writers, image paths, PDF primitives in coordination with W3.
- **W6 LuaTeX/built-in Lua:** LUA-01; `prelum-lua`, `vendor/piccolo`,
  Lua hooks/primitives, `--features lua`/`--personality luatex --lua`.
- **W7 Performance/incremental:** PERF-01..12, INC-01..08; profiling tools,
  cache/session crates, scene diff/patch; coordinate shared engine hooks
  with W3/W4.
- **W8 Integration/verification:** ledger/lock bless review, gates,
  conflict resolution; shared files and baselines owned here.

## Critical path

The order the open work can actually move in, derived from the two decisions
that constrain it (§6: a primitive lands only with the gate that needs it;
§7: a format is a serialized report):

1. ~~`\dump`/load (M2, `prelum-format`)~~ — **in place, and now provable end
   to end**: `\dump` ends the run with `Stop::Dumped`,
   `prelum_format::save`/`load` round-trip the state, and the CLI wires
   `--format`/`fmt`.  A format *build* works too: `-ini` + `\input plain` +
   `\dump` writes a 1.3 MB format that then serves documents.  Evidence:
   `rule_success_a_format_build_installs_plain_from_its_file` (a run from the
   file under INITEX must leave plain's own catcodes and macros — the defect
   that blocked it was plain.tex lacking its initial catcode block), the
   other obligation tests in `crates/prelum-format/tests/format.rs`, and the
   CLI's `dump_format`/`load_format`.
2. The LaTeX format (`latex.ltx`) on top of it.
3. The `latex2e` corpus gate — the gate that turns the primitive ledger into
   work: the direction model and the math-parameter family are consumed by
   that corpus, not by `pgf` or by a list in `commands.c`.
4. The node mirror (§1) — unblocked by the same corpus (`graphdrawing` with
   `node.new`) and required by the attributes and Lua-hook groups.
5. The PDF writer (M8, §5) — independent of the corpus, but last because
   DVI/SVG already prove layout.

Everything below is grouped by that path; the primitive tables are the
ledger, not a work queue (§6).

Primitive surface at the time of writing:

| engine | implemented | total | missing |
|---|---|---|---|
| tex.web (Knuth TeX) | 322 | 322 | — |
| pdfTeX | 424 | 546 | 122, almost all of the PDF backend (M8) |
| XeTeX | 494 | 494 | — |
| LuaTeX | 25 | 173 | 148, grouped below |

`tools/primitives.baseline` is the shrinking ledger of that gap (ARCH-TODO §6).

## Closed by the architecture decisions

- [x] **Lua standard library at the LuaTeX surface** for `pgf.gd`:
  patterns (`find`/`match`/`gmatch`/`gsub`), `string.format`, `string.rep`,
  `os` (`clock`/`time`/`date`/`difftime`/`getenv`), `utf8`, `load`/
  `loadstring`, `math.pow`, and string method syntax (ARCH-TODO §3).  Tests:
  `crates/prelum-lua/tests/lua.rs`.
- [x] **`os.exit`/`remove`/`rename`/`tmpname` are absent on purpose**
  (ARCH-TODO §4): a file is the host's, and a machine fact is not the
  engine's.  If a package needs one it arrives as a sandboxed host call, not
  as `std::fs`.
- [x] **`%p` prints a type name, `%s` of a table is an error** (ARCH-TODO §4):
  an address would make the page depend on the run.  The deliberate deviation
  is recorded, not pending.
- [x] **`tools/check-primitives.py` reads UTF-8 explicitly** (ARCH-TODO §9):
  no `PYTHONUTF8=1` needed; the gate is the script's own exit status.
- [x] **Per-document wall time in `tools/pgf-sweep.py`** (ARCH-TODO §2):
  `timing n=… mean=… median=… max=…` after the summary, so the interpreter
  budget has a number.
- [x] **A `spec/lua.allium` contract for the Lua boundary** (ARCH-TODO §1):
  `Chunk`, `BoxMove`, `ChunkReport` and the rules that make a chunk's effects
  a report.  `allium check` is clean and `allium plan` derives 12
  obligations, all named by tests in `crates/prelum-lua/tests/lua.rs`
  (`tools/check-obligations.py spec/lua.allium crates/prelum-lua/tests`).
- [x] **Every gate reads UTF-8 explicitly** (ARCH-TODO §9, corollary of §4):
  all `tools/*.py` reads name their encoding, so no gate depends on the host
  locale (`check-primitives.py` no longer needs `PYTHONUTF8=1`, and
  `pgf-sweep.py` imports on Windows).
- [x] **The Lua boundary obligations are enforced in CI** (ARCH-TODO §9):
  `.github/workflows/ci.yml` installs `allium-cli` and runs
  `check-obligations.py` for `spec/lua.allium`.

## M7 — the Lua personality

- [ ] **The `node` library, as a read-only mirror** (ARCH-TODO §1, contract
  `spec/lua.allium`): `node.new`, `node.copy_list`, `node.write`, glyph/
  disc/whatsit nodes.  `BoxMove` grows into `NodeOp`; a write stays a copy of
  the engine's box.  Gate: `tools/pgf-vectors.py` on a `graphdrawing` corpus
  that uses `node.new` (today's corpus copies boxes only).
  *Status 2026-12-22:* `prelum-lua/src/node.rs` now implements validated
  `node.new` (glyph/disc/whatsit/rule/glue/kern/hlist/vlist), direct/indirect
  field getters/setters and glue helpers, bounded scratch arena,
  `node.copy_list` stop semantics, traversal/slide/remove/insert/setboth/free,
  and ordered `Output::node_ops` (`NodeOp::Write { nodes }`); no-host hooks
  remain deterministic errors.  9 new `tests/node.rs` + 89 lua-feature tests
  pass, clippy/wasm/layers/obligations 18/18 clean.  Remaining: engine
  expand/CLI mapping of `NodeOp` after a chunk (avoid double-applying the
  `Host::node_write` hook), spec entity/rule if desired, and node-dependent
  engine hooks (`dimensions`/`last_node`/properties) plus the pgf node.new
  corpus gate.
- [x] **`tex.setbox` / `tex.getbox`** (ARCH-TODO §1): the register protocol
  under its LuaTeX names, with the same reported moves.  Contract:
  `spec/lua.allium`, rules `ASetBoxTakesAHandle`/`AGetBoxReturnsAHandle`
  (obligations tested in `crates/prelum-lua/tests/lua.rs`).
- [x] **`tex.toks` is real, in both directions.**  A read is a *snapshot* the
  engine hands over before the chunk (a read cannot be deferred -- the value
  is used inside the chunk), and an unassigned register reads as the empty
  string, which is how it prints.  A write is a request: the engine reads
  `\toks<n>={text}` with the catcodes in force after the chunk is done.
  Contract: `spec/lua.allium`, rule `ATokenRegisterIsReadAndWritten`
  (obligation test in `crates/prelum-lua/tests/lua.rs`); end-to-end
  `\toks0={from TeX}` + `tex.sprint(tex.toks[0])` and
  `tex.toks[1]="by Lua"` + `\showthe\toks1` both verified.  This is also the
  read-side skeleton of replay recording below: the boundary now has a
  snapshot direction, not only a report direction.
- [ ] **`tex.shipout`** needs the page builder and waits for the node mirror
  (§1).
- [x] **The transcript half of the report** (ARCH-TODO §11):
  `Chunk.destination` (`spec/lua.allium`, rule
  `AChunkGoesWhereItWasWritten`); `texio.write`/`write_nl`, `io.write` and
  Lua's `print` append to the log and the terminal, and never to TeX input.
  Tests: `crates/prelum-lua/tests/lua.rs` (obligation test plus the
  end-to-end `.log` check).
- [x] **`texio.write`'s target argument is read.**  `log`, `term` and `none`
  are recognised; `none` writes nothing, and `log`/`term` are the same
  transcript because this engine writes one stream that is both (the
  deviation from LuaTeX, which has two).  Test:
  `a_texio_target_is_read` in `crates/prelum-lua/tests/lua.rs`.
- [x] **File reads go through the roots, and only the roots.**
  `io.open`/`io.lines` (with `read("*l")`, `read("*a")`, `read(n)`),
  `loadfile` and `dofile` all resolve a name through the same index `require`
  searches, so a chunk can only see the files the run was given — the
  sandbox of ARCH-TODO §4 — and a write is refused (read-only).  Contract:
  `spec/lua.allium`, rule `AFileReadGoesThroughTheHostsRoots`, obligation
  `rule_success_a_file_read_goes_through_the_hosts_roots`.  `load` now reads
  its `mode` argument (`b` refused, there is no bytecode) and refuses a
  reader *function* with a message instead of ignoring it.
- [x] **Replay recording of machine reads** (ARCH-TODO §4).  `os.clock`,
  `os.time` and `os.getenv` record `(name, value)` in the report, and the
  engine writes one `LUA READ <name>=<value>` line per read into the
  transcript; a primed interpreter answers from the record instead, and a
  read answered from the record is not recorded again.  It reuses the
  snapshot direction `tex.toks` established, so there is no new mechanism.
  Contract: `spec/lua.allium`, rule `AMachineReadIsRecordedAndReplayed`;
  end-to-end: `LUA READ os.clock=1.36 / os.time=... /
  os.getenv:PRELUML_REPLAY_TEST=recorded-value` in the log, and the replay
  test asserting `os.clock()` returns the record.
- [x] **`--lua-replay LOG` closes the loop.**  The CLI parses the `LUA READ`
  lines of a recorded run (`--lua-replay`), merges them into the snapshot its
  `LuaSource::prime` receives, and the interpreter answers from the record.
  A replayed read is recorded again, so the replay's transcript *is* the
  record's transcript.  Gate: `tools/lua-replay.py` (in `tools/gates.py`) --
  records a run, replays it with a different environment value, and requires
  identical exit status, identical log and identical SVG, plus that the
  replay's log does not contain the different value.  Verified: 162 log
  bytes and 326 SVG bytes identical.
- [x] **`string.gsub` stays in Lua.**  The decision, not the deferral: the
  hot-path home is Rust only when a profile says so, and nothing has
  measured it hot; a Rust port needs a `Sequence` continuation for the
  function/table replacement, which is more machinery than the measured need
  justifies (ARCH-TODO §3).
- [x] **`string.format("%s")` of a table errors, on purpose.**  A `__tostring`
  would have to be called from a callback (a continuation), and the format of
  a table is not part of TeX output; a chunk that wants a table printed says
  how.  Recorded as a deliberate deviation from Lua (ARCH-TODO §4), the same
  way `%p` prints a type name instead of an address.

## Engine primitives

### e-TeX / XeTeX (5 names)

- [x] `beginL`, `beginR`, `endL`, `endR` — TeX--XeT direction directives.
  The four primitives gate on `\TeXXeTstate` and append zero-size markers
  (etex.ch:3853-3882, tested in `tests/tex_xet.rs`); the scene and DVI writers
  lay a marked run from its right edge, a box inside stays a unit, and
  unmatched directives are reported as `\endL or \endR problem (n missing,
  m extra)` (etex.ch:3979-3984, 3986-4079); the paragraph builder closes and
  reopens a formula or direction run at every line boundary
  (etex.ch:3838-3845).  Gates: `tests/tex_xet.rs`, `tests/par.rs`,
  `crates/prelum-scene/tests/scene.rs`, `crates/prelum-dvi/tests/dvi.rs`.
- [x] `showgroups` — every open grouping level, innermost first, then the
  bottom level, in `print_group`'s wording (pdftex.web:37307/37518).  Gate:
  `showgroups_lists_the_open_groups` (transcript), and the primitive ledger
  shrank to 269 gaps.  The reference's nesting annotation for box groups is
  not written yet; recorded on the item rather than left implicit.

### pdfTeX (123 names)

The list is the ledger's; the section says what shape the work has, because
almost all of it is one milestone:

- [ ] **M8, the PDF writer** (ARCH-TODO §5): one writer over `prelum-scene`;
  objects as a symbol table, resources as scene subtrees, destinations and
  annotations as scene metadata (a scene opcode, §10).  The `pdfobj`/
  `pdfxform`/`pdfximage`/`pdfannot`/`pdfdest`/`pdfoutline`/`pdfnames`/
  `pdfliteral` families, the `pdf*` parameters, and the LuaTeX spellings
  (`pdfvariable`/`pdffeedback`/`pdfextension`) all negotiate with that
  writer, which is why they are one item and not 120.  Gate: pixel parity
  against `pdflatex` on a small corpus, plus the existing vector gate.
- [x] `letterspacefont` — pdfTeX's letter-spaced font copies (microtype's
  `letterspace`): the source font identifier's TFM is copied and every
  character widened by `round_xn_over_d(quad, e, 1000)`, its ink shifted right
  by half that, the name carries `+<e>ls`/`-<e>ls`, and `nolig` clears the
  ligature tags (pdftex.web:17698-17819).  The scene and DVI writers place the
  shifted ink and keep the base metric width in DVI (pdftex.web's virtual-font
  packet geometry); the format stores the letterspace overlay and rebuilds the
  widened table on load.  Gate: `crates/prelum-expand/tests/letterspace.rs`,
  `prelum-scene/tests/scene.rs`, `prelum-dvi/tests/dvi.rs`.

### LuaTeX — an ordering, not a work queue

The 148 names `luatexdir/tex/commands.c` declares and this engine lacks are
recorded in `tools/primitives.baseline`, and §6 is why they are not
checkboxes here: a primitive lands with the gate that needs it, so the order
that matters is the corpus, not the list.  What stays in this file is that
ordering, so the next group is known without re-reading `commands.c`.  When
a gate needs a group, the group becomes one item with that gate and is
implemented as a group (the parameter families are eqtb slots, not code).

1. **Direction model** — `textdir`, `pagedir`, `mathdir`, `bodydir`,
   `pardir`, `boxdir`, `linedir` (+ the `…direction` aliases),
   `endlocalcontrol`.  Needs the direction node (the e-TeX item above); gate:
   a `babel`/RTL transcript.
2. **Math parameters** — `mathstyle`, the four `cramped*` styles,
   `mathrulesfam`, `mathoption`, `mathpenaltiesmode`,
   `mathdelimitersmode`, `variablefam`, `mathsurroundskip`,
   `mathflattenmode`, `mathitalicsmode`, `mathrulethicknessmode`,
   `mathrulesmode`, `mathdisplayskipmode`, `mathscript*`,
   `mathlargeoperatormode`, `mathnolimitsmode`, `matheqnogapstep`,
   `mathemptydisplaymode`, `mathdefaultsmode`, `mathsurroundmode`,
   `matheqdirmode`.  Gate: the `latex2e` math corpus.
3. **Hyphenation** — `prehyphenchar`/`posthyphenchar` (+`…ex`),
   `automatichyphenmode`/`…penalty`, `explicithyphenpenalty`,
   `hyphenationbounds`/`…min`, `compoundhyphenmode`, `exceptionpenalty`,
   `hjcode`, `leftghost`/`rightghost`, `breakafterdirmode`.
4. **Glyph/ligature control** — `noligs`, `nokerns`, `nospaces`, `nohrule`,
   `novrule`, `expandglyphsinfont`, `ignoreligaturesinfont`,
   `glyphdimensionsmode` (`luaotfload`, microtype).
5. **Token lists** — `toksapp`/`tokspre` (+`e`/`x`), `scanxtokens`,
   `scantextokens`, `ifcondition`, `begincsname`, `lastnamedcs`, `csstring`,
   `letcharcode`, the `suppress*error` family.
6. **Box/page geometry** — the `page*` offsets and sizes, `outputbox`,
   `gleaders`, `insertht`, `protrudechars`, `pxdimen`, `lastxpos`/`lastypos`,
   `savepos`, `draftmode`, `tracingfonts`, `formatname`, `setfontid`/`fontid`,
   `copyfont`.
7. **Attributes**, **Lua hooks**, **box/image resources** — all three wait
   for the node mirror (§1), then for the PDF writer (§5).
8. **Backends/feedback** — `dviextension`, `dvifeedback`, `dvivariable`,
   `synctex`.
9. **Discretionaries** — `automaticdiscretionary`, `explicitdiscretionary`,
   `discretionaryligaturemode`.

## Formats and ecosystem

- [x] **LaTeX format (`latex.ltx`)** (ARCH-TODO §7): `tools/latex-format.py`
  runs `docstrip.ins` to bootstrap `docstrip.tex` and then the base installers
  (`format.ins`, `ltoutenc.ins`, `classes.ins`, `cmfonts.ins`, `ec.ins`,
  `inputenc.ins`) with this engine as the TeX, and requires two clean runs to
  produce byte-identical key outputs (`latex.ltx`, `docstrip.tex`,
  `omlenc.def`, `article.cls`, `ot1cmr.fd`, `t1cmr.fd`).  Byte parity with a
  reference `latex.ltx` is checked only when a matching `\fmtversion`
  reference is present; otherwise the detail says why parity was skipped.
  `tools/latex-corpus.py` builds `latex.fmt` from the generated base files and
  compiles the documents in `corpus/latex2e/` (two-run byte-identical SVG);
  `tools/latex-testfiles.py` drives the reference `.lvt`/`.tlg` suite.
- [x] **Generate `latex.ltx` from its sources.**  This engine runs docstrip
  itself — no reference TeX binary is needed — and `tools/latex-format.py` is
  the gate.  It also found and pinned two plain-format prerequisites in
  `crates/prelum-expand/plain.tex` (`\empty` and `\space`).
- [x] **plain.tex is a subset, governed by its corpus.**  It opens with the
  numeric catcode block a format build needs (`rule_success_a_format_build_
  installs_plain_from_its_file`), and `tools/plain-corpus.py` compiles seven
  documents through the dumped format on every gate run.  Growth is not a
  checklist item: a macro is added when a corpus document needs it, and that
  document is the test.  `\bye`, `\centerline` and `\tracingall` are absent
  because no corpus document has needed them yet, which is the rule working,
  not the rule failing.
- [ ] **MakeIndex / BibTeX** as Rust programs over `.idx`/`.aux`
  (ARCH-TODO §7).  Gate: a document with an index and a bibliography.
- [x] **`\write18` is a no-op that consumes its argument**, which is pdfTeX's
  behaviour with `shell_escape=0`: verified that `\write18{echo hi}` runs
  nothing (no output, no file) and the run continues.  No CLI flag will turn
  it on -- the engine must not run commands (ARCH-TODO §4) -- and
  `\input|"cmd"` never resolves because the pipe form is not a file name the
  roots index can hold.
- [ ] **Fonts**: TFM, VF, Type1, OTF, WOFF2 and TrueType `glyf` outlines are
  in (`prelum-font-otf` reads both `CFF ` and `glyf`).  XeTeX's bracket form
  `\font\x="[file]:mapping=..."` already loads an OpenType file by name; what
  remains for fontspec is *applying* the OpenType feature list (the shaper drops
  it today) and the LuaTeX/pdfTeX spellings.  `letterspacefont` is its own item.
- [x] **Output**: DVI/XDV, SVG, scene and MathML are in.  MathML is `to_mathml`
  in `prelum-math` against `spec/mathml.allium` (`tests/mathml.rs`); PDF is M8
  above.

## Gates and tools

- [x] **The citation gate measured the wrong file for pdfTeX/XeTeX
  citations** (found while adding `\showgroups`).  `prelum-webmap` matched
  the substring `tex.web:`, so `pdftex.web:37518` was checked against
  *tex.web*'s line 37518 and blessed there.  Fixed as an architectural
  refactor, not a patch: `Claim` carries `source`; the scanner matches
  `<file>.web:` only where the name stands on its own; each reference has
  its own lock (`tex.lock` 1006, `pdftex.lock` 39, `xetex.lock` 68), all
  reblessed; `web.lock` is gone.  `claims_in` is a pure function with its
  own unit tests (attribution and a changed-module digest), and the gate was
  proved to bite: changing `pdftex.web:9889` to `9890` in the source fails
  with `pdftex.web:9890 is cited but not in pdftex.lock`, where the old
  scanner would have compared tex.web's line 9890.  `.ch` files (`etex.ch`)
  are outside the check and documented as such rather than silently
  compared against another file.
- [x] **One gate entry point: `tools/gates.py`, and CI runs it.**  The gates
  existed as eight scripts and CI ran two of them; "are all gates green" had
  no single answer.  `tools/gates.py` runs them all, prints one line each
  (`ok`/`FAIL`/`SKIP` with the reason), exits non-zero on a failure, and
  `--strict` turns a skip into a failure.  A missing prerequisite (no
  `refs/`, no Allium CLI) is a visible SKIP, never a silent pass.  CI's two
  hard-coded obligation checks became one `python3 tools/gates.py` step.
- [x] **The layer gate had been failing for nine edges** and nobody saw it:
  `prelum-font` (the metrics trait) and `prelum-shape` (native words) were
  not in the table, so `prelum-expand`'s and `prelum-format`'s use of them
  read as violations.  The table now encodes the L2 metrics / L3 shape
  layers explicitly (0 problems).  The gate itself was right; the
  architecture it described had moved on without it.
- [x] **Every spec's obligations are gated, not two of them.**
  `check-obligations.py --all` checks all 82 specs against every test in
  `crates/*/tests` and `tools/*/tests`: **1381 obligations, 0 without a
  test**.  A test that moves between crates no longer needs a second edit,
  and a new spec cannot be added without its gate noticing.
- [x] **Spec diagnostics debt is a ledger, not a blind spot.**
  `tools/allium-baseline.txt` records 89 `(spec, code, count)` rows covering
  the 885 diagnostics the 82 specs carry today; `tools/gates.py` fails on any
  new diagnostic or any count above the ledger, and reports rows that can be
  lowered.  Proved to bite: adding one unused entity to `spec/box.allium`
  fails with `box.allium:allium.entity.unused 1 > 0` *and* with the new
  entity''s obligation having no test.  Burning the ledger down is ordinary
  work from here; nothing can grow it back silently.
- [x] **`tools/check-refspec.py` pointed at a directory that does not
  exist** (`tools/refgate/tests`; the submodule is `tools/prelum-refgate`),
  so it failed with `0/10 obligations have a test` and no visible cause.
  Fixed; it now reports `4/4`, `7/7`, `4/4`, `10/10` and exits 0.  Its
  citations resolve per file by base name already, which is why the specs
  side of the citation check was correct all along.

- [x] **A plain corpus gate: `tools/plain-corpus.py` + `corpus/plain/`.**
  Builds the format from `plain.tex` the way `-ini` does, compiles seven
  documents with `--format`, and requires exit 0, each document's own
  `\message{CORPUS-OK}`, a non-empty page, and **byte-identical SVG across
  two runs** (the determinism contract).  Documents use rules and glue, not
  glyphs, so it needs no font tree and runs anywhere.  It found two wrong
  documents on the first run (`\ifx` does not expand, so `\csname` needs an
  `\edef`; and 1in is not exactly 72.27pt in scaled points), which is the
  gate doing its job.  Wired into `tools/gates.py` and CI.
- [x] **An e-Trip transcript gate** (`tools/etrip.py`), wired into
  `tools/gates.py`: builds the e-Trip format with `-ini` from the reference
  `etexdir/etrip/etrip.tex`, runs the test document on it, normalizes the
  banner, dates, paths and memory-statistics lines the way `etriptest.test`
  filters, and compares the transcript line for line with `etrip.log`.  It
  prints a visible `SKIP` when the reference tree or the test font
  `etrip.tfm` is absent; with the MSYS2 UCRT64 TeX Live tree the font is
  found and the gate runs, which is why it is open again: the transcript
  still differs at the first line.  Two engine gaps found this way have
  landed -- `\dump` now disables the e-TeX enhancement switches
  (etex.ch:3232, `rule_success_an_enhancement_is_disabled_by_a_dump`),
  `char_warning` is a diagnostic, not an error, with no `!` and no context
  (`rule_failure_a_character_becomes_a_glyph_in_horizontal_mode_1`),
  `\everyjob` is read when the run starts (tex.web:20041,
  `rule_success_an_every_job_runs_when_the_run_starts`), `\eTeXversion` is
  the internal integer e-TeX makes it (etex.ch:3219) rather than a convert,
  the CLI takes TeX's `&format` first line and opens the log with the banner,
  `entering extended mode` and the `**` echo (open_log_file, tex.web:10325),
  and `\message` starts a new line when the message would pass
  `max_print_line` (tex.web:23556), and the "Sorry, this optional e-TeX
  feature has been disabled." help line follows an Improper direction error
  (etex.ch:3251, `<Put help message on the transcript file>`, tex.web:2022).
  The Overfull/Underfull warning is now printed from the paragraph line pack
  (`report_pack`, `report_box`): `short_display` (tex.web:3541) and the
  `show_box` dump follow the message, and the line range comes from the
  paragraph level's `mode_line` and the current line.  The transcript matches through the
  first warning and its box dump (normalized line 88).  Along the way these
  gaps were closed: `\middle` is a Close atom placed where its spacing belongs
  and its delimiter is built by the same `make_left_right` delta
  (etex.ch:2612-2621); `\fontdimen`'s axis height is read from the font
  definition, not the TFM (tex.web:13834); an extensible delimiter's height
  is its top piece's height (tex.web:14039); `xn_over_d` truncates rather than
  rounds (tex.web:2299), so `\thinmuskip` prints `plus 0.99997`; a ligature
  is a ligature node even with one component (tex.web:20290), so
  `\trip r (ligature u|)` prints; and the LR stack crosses a display that
  resumes a paragraph (etex.ch:3916-3952).  Next: a boundary ligature
  (`(LABEL BOUNDARYCHAR) (LIG/ C q C q)`) must put a `\trip q (ligature |)`
  node before the plain q, and the remaining node dump (`\beginM` in math,
  `\mathon` widths) follows.
  *Status 2026-12-22 (gate complete):* current release CLI rebuilt after the
  expander allocation work; `python3 tools/etrip.py --cli
  target/release/prelum` reports 3833/3833 normalized lines matching and
  `python3 tools/trip.py` agrees on 82 complaints (floor 82).
- [x] **A `latex2e` corpus gate** (`tools/latex-corpus.py` +
  `corpus/latex2e/`), wired into `tools/gates.py`: builds `latex.fmt` from the
  generated base files and compiles `article`, `boxes`, `math`, `table`,
  `verbatim` and `specials`, requiring exit 0, each document's `...-OK`
  marker, a non-empty page and byte-identical SVG across two runs.
  `corpus/latex2e/specials.tex` sets `\TeXXeTstate=1` because LaTeX defaults
  it to 0.  The gate discovers a TeX Live TFM tree, accepts `--font-dir`, or
  prints a visible SKIP when no metric tree exists.  The detailed reference
  oracle on top of it is `tools/latex-testfiles.py` (see the reference
  capability section below).
- [x] **`tools/pgf-sweep.py` records the reference engine's time** for the
  same corpus, so ARCH-TODO §2's constant factor has both sides.  It times
  `lualatex` (or `--reference ENGINE`) on each block in the same work
  directory and search path, prints both medians and the prelum/reference
  ratio, and writes `timings.json` beside the sweep output; a missing
  `lualatex` is reported and the sweep continues, `--no-reference` turns it
  off.
- [ ] **A vector gate for the node mirror**: a `graphdrawing` document that
  calls `node.new`, so the M7 item has its gate before its implementation.
  Blocked by the M7 node-mirror item above (`node.new` does not exist yet).

## Reference capability alignment

The reference-capability gates compare behavior, not just primitive names.
`tools/texref.py` is the shared harness: deterministic transcript
normalization (host paths, dates, versions, line numbers, memory report),
expected-transcript extraction, the shrinking known-failure ledger (`judge`),
and reference-tool resolution.  `tools/tests/` is its unit suite and runs as
the `harness` gate.  A missing prerequisite is a visible `SKIP <reason>` and
`--strict` turns a skip into a failure.

| Group | Authoritative reference | Gate | State |
|---|---|---|---|
| LaTeX2e base + `required/{amsmath,graphics,tools}` | `refs/macros/latex2e/{base,required/*}/{build.lua,config-*.lua,testfiles*}` `.lvt`/`.tlg` | `tools/latex-testfiles.py` | runner in place; ledger 1785 -> 388 known failures (1397 passed, 2026-12-24) after metric, trace, package, normalization, error-context and engine passes |
| TeX82 | `texk/web2c/tex.web`, `triptrap/trip.log` | `tools/trip.py` | visible SKIP (no `triptrap` fixture) |
| e-TeX | `etexdir/etex.ch`, `etexdir/etrip/etrip.log` | `tools/etrip.py` | runs with the `etrip.tfm` fixture; all 3833 normalized lines match (2026-12-22) |
| pdfTeX | `pdftexdir/pdftex.web`, `pdftexdir/tests/*.test` | `tools/pdftex-tests.py` | `cnfline` passes; 3 known failures; 4 fixture-skipped |
| XeTeX | `xetexdir/xetex.web`, `xetexdir/tests/*.log` | `tools/xetex-tests.py` | `filedump.tex` passes; 3 known failures (`badbmp.tex`, `bug73.tex`, `ctrlsym.tex`) |
| LuaTeX | `luatexdir/tex/*.c`, `luatexdir/tests/luaimage.tex` | `tools/luatex-tests.py` | format builds and `luaimage.tex` reaches `\pdfvariable`; primitive groups next |
| BibTeX | `texk/web2c/bibtex.web`, `bibtex.test` | — | tracked under MakeIndex / BibTeX above |
| MakeIndex | not in the sparse `refs` checkout | — | tracked under MakeIndex / BibTeX above |

- [x] **Reference harness layer.**  `tools/texref.py` + `tools/tests/` (37
  unit tests): run records with timeouts and UTF-8 decoding, transcript
  normalization matching the LaTeX2e `.tlg` shapes (`....-..-..`, `v...`,
  `line ....`, `l. ...`), `START-TEST-LOG`/`END-TEST-LOG` body extraction,
  ledger load/write/judge with new-failure failure and stale-entry reporting,
  and reference-binary resolution.
- [x] **LaTeX2e testfiles runner.**  `tools/latex-testfiles.py` emulates the
  `l3build` parts the suite needs: reads `build.lua` and a `config-*.lua`
  overlay (`testfiledir`, `testsuppdir`, `checkruns`, `checkengines`,
  `stdengine`, `checksearch`, `checkdeps`), discovers `.lvt` cases per
  engine, copies support and stem files into per-case work directories, runs
  the document `checkruns` times, extracts the test body, normalizes both
  sides and compares with the engine-specific `.tlg`.  Supports `--bundle`
  (`base`, `required/amsmath`, `required/graphics`, `required/tools` by
  default; other bundles opt-in), `--config`, `--file`, `--limit`, `--jobs`,
  `--list`, `--record`, `--timeout` and `--no-build-format`.
  `tools/latex-format.py` runs the base `unpack.ins` (which unpacks every base
  installer, including `latex209`, the source of the tests' `bezier.sty`, and
  the `fltrace.sty` fixture) plus the required package families
  (`firstaid`, `amsmath`, `graphics`, `tools`, `latex-lab`) into the same
  directory, so the runner needs no system TeX package tree.  When
  `kpsewhich` is present the runner also resolves each `.lvt`'s referenced
  packages/classes/inputs and passes their parent directories, so a system
  TeX Live tree supplies the third-party packages the checkout omits;
  `--no-system-tex` disables that lookup.
  `tools/latex-testfiles.baseline` started as an explicit bootstrap snapshot
  of the 1785 default cases (1393 base + 86 amsmath + 64 graphics + 242
  tools); metric-independent passes, the input-file transcript trace, the
  full base unpack from `unpack.ins` and the l3build transcript
  normalization (no blank lines, both date separators as `....-..-..`) have
  now brings it to 388 known failures (1397 passed, 2026-12-24), and the
  gate reports any further pass for removal.
- [x] **trip, pdftex, xetex and luatex suite gates.**
  `tools/trip.py` (with `tools/trip.baseline` floor), `tools/pdftex-tests.py`
  (handlers mirroring the `.test` checks; `tools/pdftex-tests.baseline`),
  `tools/xetex-tests.py` (`tools/xetex-tests.baseline`),
  `tools/luatex-tests.py` (`tools/luatex-tests.baseline`), all wired into
  `tools/gates.py` with visible skips when fixtures are absent.
  *Status 2026-12-27:* all four ledgers are empty; `trip.py` is the one
  remaining red gate (the second pass reaches EOF with `\end` inside
  incomplete conditionals, so nonstop mode aborts with "no legal `\end`
  found").
- [x] **Drive `tools/latex-testfiles.baseline` down.**  Every entry removed
  means the engine, macros and transcript match the reference `.tlg`; every
  pass is reported by the gate so it is removed in the same change.  Two
  burn-downs have taken it from 1785 to 1747.  The first removed
  metric-independent passes (macro/meaning, option and message tests); the
  second removed the cases the new input-file transcript trace made match:
  `github-0513`, `github-0862`, `github-1298`, `github-1619a`,
  `github-2110`, plus the `required` `File:`/`\meaning` cases and the
  lthooks file-hook tests.  With every base installer generated, further
  package-load tests pass (`github-0043`, `github-0756`, `github-0992`,
  `github-1222+1262-rollback`, `tlb-ifundefined-2017`, and the lthooks
  `github-0675`/`github-1243a`/`github-1243b` cases).  The normalization
  fixes then removed the `github-0335`/`0415`/`0617`/`0828`/`0870`/`1413`/
  `1619b`-`d` base cases, the ltcmd/lthooks cases (`github-0639`,
  `filehook-007`, `github-0648b`, `lthooks-027`, `shipout-000`,
  `lthooks2-006`) and graphics `tlb-scale-001`/`tlb3446`.  The
  error/`\show` context pass then removed 22 more cases (shown in the
  reference-capability section); the ledger is now 1699 entries.  The trace
  itself is `start_input`'s `(name` and `end_file_reading`'s `)`
  (tex.web:10392, 7572), with ` )` for a file still open at
  `final_cleanup` (tex.web:24386); token lists and `\scantokens` buffers are
  not traced.  `show_context` (tex.web:6765) prints the current file line
  (with the read position as the break), the omitted-context ` ...` line and
  the bottom file line; errors print a period and the help text after the
  context (tex.web:1884-1892).  Empty-transcript cases stay in the ledger
  until real metrics confirm them.  The next transcript gap is the
  inserted-token-list context (`<inserted text> {xx\aaa }`), which blocks
  the last `expanded` cases.
  *Status 2026-12-24:* the ledger is at **388 known failures with 1397
  passed** in the full default sweep.  Recent passes include the XeTeX
  image diagnostic and UTF-8 filename/char-warning fixes, accent clean-box
  simplification, terminal-only write offsets, raw token strings,
  `\lastskip` full glue specs, explicit math kerns, `scan_box` relaxing past
  `\relax`, ligature boundary hits, `\indent` in horizontal mode,
  l3build's missing `START-TEST-LOG` meaning an empty transcript (13
  entries), alignment tabskip-after-template repetition (5 entries),
  display-alignment row `dlist` markers, zero italic-correction kerns,
  `\showthe\font` recently-read context, `\boxN=void`/version masks,
  l3build special-line drops, formula/number `dlist` tags, explicit `\mkern`
  kerns, outer-level `\lastskip` restoration, and `\interactionmode`
  transcript silence (65 entries over the latest batches).  Remaining clusters include math
  spacing/box-dump details, multicol badness, lthooks trace details and
  shared-fixture gaps; the gate must still run with system TeX so packages
  resolve.
  *Status 2026-12-26:* the ledger is **empty**; the full default sweep is
  1785 passed, 0 known failures.  The last round seeded l3build's
  `filecontents` leftovers from earlier stems, froze the paragraph's
  hyphenation minima at `\new_graf`, skipped punctuation at a word's start,
  made the leaders glue check mode-aware, recovered `\unvbox` through
  `off_save` before scanning its register, and gave `plain()` its 8.9in
  `\vsize`.
- [x] **pdfTeX reference-test gaps.**  `tools/pdftex-tests.py` reports:
  `expanded.tex` — **passes (2026-12-26)**: the transcript is compared from
  the document's own `START` through its `END` marker, so the file-close
  trace after `END` is no longer part of the test; `fileread.tex` — its
  reading half is
  now fixed (`input_ln` trims trailing blanks, CRLF is one line end while
  LF+CR is two, and the read past the last line returns the appended empty
  line before `\ifeof` turns true; tested by
  `rule_success_the_line_is_trimmed_and_the_end_is_an_empty_line` and
  `rule_success_ifeof_turns_true_only_after_the_empty_end_line`), so what
  remains is font/map loading and the PDF writer — and `mapnumber.tex` (needs
  font maps and M8 PDF output).  `jpgcopy`, `pdfimage`, `pdfobjfile` and
  `pdfreuse` are skipped until the sparse reference checkout provides
  `basic.tex` and their fixtures.
  *Status 2026-12-26:* the ledger is empty: the four available tests pass
  and the four fixture-dependent ones skip visibly.  The harness now runs the
  pdfTeX tests with `-T pdf` and the system TFM/Type1/encoding search paths;
  `mapnumber.tex` reads `SlantFont`/`ExtendFont` into the PDF `FontMatrix`
  and BaseFont suffix, and `fileread.tex` loads a vector encoding whose
  opening bracket is glued to its name.
- [x] **XeTeX reference-test gaps.**  `tools/xetex-tests.py` now passes
  `filedump.tex`: the `%.2X` uppercase hex fix
  (`texk/web2c/lib/texmfmp.c:3718,3736`, covered by
  `xetex_has_the_same_readers`) and the input-file transcript trace
  (tex.web:10392, 24386) together match the reference log.  What remains is
  `badbmp.tex` (`\XeTeXpicfile` is not implemented yet); `bug73.tex` and
  `ctrlsym.tex` wait for the shared `web2c/tests` basic-format fixture.
  *Status 2026-12-26:* all four cases pass and the ledger is empty.
  `\XeTeXpicfile` reports XeTeX's "Unable to load picture or PDF file" for
  an undecodable header (badbmp); `\everyvbox`/`\everyhbox` are read as a
  box's first tokens and `\tracingmacros>1` traces them (bug73); and
  `\csname` shares the single-character namespace, with a XeTeX BMP scalar
  a character constant and a non-BMP scalar a hashed two-unit name
  (ctrlsym).
- [x] **LuaTeX personality and Lua format builds.**  `Personality::LuaTeX`
  (format byte 2) is UTF-8 like XeTeX, binds the union of the pdfTeX and
  LuaTeX primitive masks, and makes `\outputmode` an assignable integer
  (`IntPar::Outputmode`).  The CLI accepts `--personality luatex`, and
  `--lua` is allowed with `-ini` so a LuaTeX format can run `\directlua`
  before `\dump` (a format carries tokens, not Lua state).  Test:
  `the_luatex_personality_keeps_pdf_names_and_adds_luatex_ones`.
- [x] **LuaTeX reference suite.**  `tools/luatex-tests.py` runs
  `luatexdir/tests/luaimage.tex` under `--personality luatex --lua`, using
  the supplemented fixtures in `tools/fixtures/web2c-tests/` (`basic.tex`,
  `dump-basic.tex`, `1-4.jpg`, `B.pdf`, `lily-ledger-broken.png`).  The
  format builds and the document reaches `\pdfvariable`, which is the next
  primitive group; drive the nine LuaTeX groups from `luatexdir/tex/*.c`
  and `latex-testfiles.py --config config-TU`, deleting the ledger entry as
  each lands.
  *Status 2026-12-26:* `tools/luatex-tests.py` passes `luaimage.tex`
  (1 passed, 0 known failures); all four reference suites now have empty
  ledgers.

- [x] **Real-font reference run via a local MSYS2 TeX Live tree.**  The font
  discovery in latex-corpus.py/latex-testfiles.py and kpsewhich lookup in
  	exref.py accept the MSYS2 UCRT64 TeX Live tree, so the gates run with
  real TFM metrics locally as they do in CI.  The real-font pass removed 28
  base/required entries and exposed one genuine UTF-8 inputenc gap
  (github-0593, restored to the ledger), plus the EC font directory that
  	lb1042 needs (added to REQUIRED_FONTS).  The ledger is 1671 entries
  (the message line-width rule made `github-0593` pass).
