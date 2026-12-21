# TODO — the gap to a TeX/LaTeX family run

Measured against the pinned references in `refs/` (`engines/texlive-source`,
`macros/latex2e`, `macros/pgf`) with `tools/check-primitives.py`,
`tools/pgf-vectors.py` and the transcript/spec gates.

Formatting: `- [x]` done or closed by a decision in `ARCH-TODO.md` (the line
says which); `- [ ]` open.  A work item names the gate that proves it, because
a gap without a gate is not yet a gap (ARCH-TODO §6, §9).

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
- [ ] **An e-Trip transcript gate** (`tools/etrip.py`), wired into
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
| LaTeX2e base + `required/{amsmath,graphics,tools}` | `refs/macros/latex2e/{base,required/*}/{build.lua,config-*.lua,testfiles*}` `.lvt`/`.tlg` | `tools/latex-testfiles.py` | runner in place; ledger seeded at 1785 default cases, now 1671 after metric-independent, file-trace, package, normalization, error-context and real-font passes |
| TeX82 | `texk/web2c/tex.web`, `triptrap/trip.log` | `tools/trip.py` | visible SKIP (no `triptrap` fixture) |
| e-TeX | `etexdir/etex.ch`, `etexdir/etrip/etrip.log` | `tools/etrip.py` | runs with the `etrip.tfm` fixture; matches through the first warning and box dump, then the boundary ligature and later node dumps differ |
| pdfTeX | `pdftexdir/pdftex.web`, `pdftexdir/tests/*.test` | `tools/pdftex-tests.py` | `cnfline` passes; 3 known failures; 4 fixture-skipped |
| XeTeX | `xetexdir/xetex.web`, `xetexdir/tests/*.log` | `tools/xetex-tests.py` | 2 known failures; 2 fixture-skipped |
| LuaTeX | `luatexdir/tex/*.c`, `luatexdir/tests/luaimage.tex` | `tools/luatex-tests.py` | visible SKIP (shared fixtures and image missing) |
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
  brought it to 1671 entries, and the gate reports any further pass for
  removal.
- [x] **trip, pdftex, xetex and luatex suite gates.**
  `tools/trip.py` (with `tools/trip.baseline` floor), `tools/pdftex-tests.py`
  (handlers mirroring the `.test` checks; `tools/pdftex-tests.baseline`),
  `tools/xetex-tests.py` (`tools/xetex-tests.baseline`),
  `tools/luatex-tests.py` (`tools/luatex-tests.baseline`), all wired into
  `tools/gates.py` with visible skips when fixtures are absent.
- [ ] **Drive `tools/latex-testfiles.baseline` down.**  Every entry removed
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
- [ ] **pdfTeX reference-test gaps.**  `tools/pdftex-tests.py` reports:
  `expanded.tex` — `show_context` and the error/show context pass have landed
  (file `l.NN` contexts, the omitted-context ` ...` line and `\show`
  placement), and what remains is the inserted-token-list context for the
  `\expanded` torture cases (`<inserted text> {xx\aaa }`) and one cropping
  width; `fileread.tex` — its reading half is
  now fixed (`input_ln` trims trailing blanks, CRLF is one line end while
  LF+CR is two, and the read past the last line returns the appended empty
  line before `\ifeof` turns true; tested by
  `rule_success_the_line_is_trimmed_and_the_end_is_an_empty_line` and
  `rule_success_ifeof_turns_true_only_after_the_empty_end_line`), so what
  remains is font/map loading and the PDF writer — and `mapnumber.tex` (needs
  font maps and M8 PDF output).  `jpgcopy`, `pdfimage`, `pdfobjfile` and
  `pdfreuse` are skipped until the sparse reference checkout provides
  `basic.tex` and their fixtures.
- [ ] **XeTeX reference-test gaps.**  `tools/xetex-tests.py` now passes
  `filedump.tex`: the `%.2X` uppercase hex fix
  (`texk/web2c/lib/texmfmp.c:3718,3736`, covered by
  `xetex_has_the_same_readers`) and the input-file transcript trace
  (tex.web:10392, 24386) together match the reference log.  What remains is
  `badbmp.tex` (`\XeTeXpicfile` is not implemented yet); `bug73.tex` and
  `ctrlsym.tex` wait for the shared `web2c/tests` basic-format fixture.
- [x] **LuaTeX personality and Lua format builds.**  `Personality::LuaTeX`
  (format byte 2) is UTF-8 like XeTeX, binds the union of the pdfTeX and
  LuaTeX primitive masks, and makes `\outputmode` an assignable integer
  (`IntPar::Outputmode`).  The CLI accepts `--personality luatex`, and
  `--lua` is allowed with `-ini` so a LuaTeX format can run `\directlua`
  before `\dump` (a format carries tokens, not Lua state).  Test:
  `the_luatex_personality_keeps_pdf_names_and_adds_luatex_ones`.
- [ ] **LuaTeX reference suite.**  `tools/luatex-tests.py` runs
  `luatexdir/tests/luaimage.tex` under `--personality luatex --lua`, using
  the supplemented fixtures in `tools/fixtures/web2c-tests/` (`basic.tex`,
  `dump-basic.tex`, `1-4.jpg`, `B.pdf`, `lily-ledger-broken.png`).  The
  format builds and the document reaches `\pdfvariable`, which is the next
  primitive group; drive the nine LuaTeX groups from `luatexdir/tex/*.c`
  and `latex-testfiles.py --config config-TU`, deleting the ledger entry as
  each lands.

- [x] **Real-font reference run via a local MSYS2 TeX Live tree.**  The font
  discovery in latex-corpus.py/latex-testfiles.py and kpsewhich lookup in
  	exref.py accept the MSYS2 UCRT64 TeX Live tree, so the gates run with
  real TFM metrics locally as they do in CI.  The real-font pass removed 28
  base/required entries and exposed one genuine UTF-8 inputenc gap
  (github-0593, restored to the ledger), plus the EC font directory that
  	lb1042 needs (added to REQUIRED_FONTS).  The ledger is 1671 entries
  (the message line-width rule made `github-0593` pass).
