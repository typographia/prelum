# ARCH-TODO — the decisions the gaps share

`TODO.md` lists what is missing; this file is about the shapes several missing
things have in common.  An item here is a **decision**, not a task: once it is
checked, every later gap is answered by pointing at it instead of deciding
again.

- `- [x]` — decided, recorded, and (where it is a contract) specified in
  `spec/`.  The decision is binding: a change that contradicts it is a bug in
  the decision, not a local choice.
- `- [ ]` — still open.

Constraints every decision honours: bytes-in, bytes-out determinism; no
`unsafe`; no threads, clock, locale or environment in the engine; minimal
lines and minimal memory; a `wasm32` build; and **no ad-hoc fixes** — a fix
that only serves one document is a symptom of a missing decision, not a fix.

## The layer map (raised once, so it is not re-derived per gap)

The workspace has three rings, and every gap in `TODO.md` lives in one of
them:

1. **Deterministic core** — tokenizer, expansion, eqtb, layout, fonts,
   boxes, DVI/XDV/SVG.  Input in, bytes out; no foreign code, no clock.
2. **Foreign boundaries** — the Lua chunk, the format (`\dump`), the CLI, the
   auxiliary tools.  Each of these is *external* and may be nondeterministic
   on its own; the core must not see that.
3. **Output writers** — DVI, XDV, SVG, PDF, scene.  Pure functions of the
   core's state.

The one principle that unifies ring 1 with ring 2 is the **recorded report**:
foreign code never touches core state; it produces a report (a token stream,
a box-move list, a serialized format, an `.aux` file) that the core applies
afterwards.  That principle is why a chunk cannot reach the eqtb, why a
format is a dump, and why a transcript is reproducible.  It is the decision
that §1 and §7 below are instances of.

## Decisions

- [x] **§1 Lua ↔ engine boundary is a recorded report of tokens and box
  moves; nodes are a read-only mirror with copy-on-write.**
  *Decision.*  A chunk sees tokens (`tex.print`/`sprint`/`write`), box
  registers as opaque handles, and every requested primitive by name.  It
  never sees a node list; a write is a copy of the engine's box, which is
  what pgf does anyway (option 1 of the three considered: read-only mirror +
  copy-on-write; the box-list bridge and the Lua-side node table were
  rejected as second representations of the same list).  `BoxMove` is the
  seam and grows into `NodeOp` with the same "the engine applies it after the
  chunk is done" rule, because the ordering is what makes the transcript
  reproducible.
  *Contract.*  `spec/lua.allium` (entities `Chunk`, `BoxMove`,
  `ChunkReport`; rules `AChunksWritesKeepTheirOrder`,
  `ABoxReadHandsOutAHandle`, `AChunkCannotReachTheEqtb`).
  *Consequence.*  `node.new`/`node.write`/`node.copy_list` at large is the
  one remaining M7 item, and it is an instance of this decision, not a new
  decision (tracked in `TODO.md`).

- [x] **§2 One interpreter (piccolo), with speed as a measured budget.**
  *Decision.*  Keep a single pure-Rust VM: one arena per interpreter, one
  interpreter per run, `Lua::with_roots` indexes the tree once.  Its speed
  must be a number (per-document wall time from `tools/pgf-sweep.py`, heap
  from `tools/profile.sh`), compared against the reference engines in
  `refs/`.  The contingency is recorded, not built: if the corpus exceeds a
  small constant factor of `lualatex`, the fallback is a second backend
  behind the existing `Lua` type and `LuaSource` trait (native `mlua`,
  piccolo on `wasm32`), because the boundary already exists.
  *Consequence.*  No dual backend until a measurement asks for it.

- [x] **§3 Three homes for Lua-side code, one rule.**
  *Decision.*  VM behaviour that a library cannot express → `vendor/piccolo`
  marked `PRELUM PATCH` (today: the string metatable) and offered upstream;
  hot library code → Rust callbacks in `prelum-lua/src` (`pattern`,
  `format`, `stdlib`, `utf8`); cold library code → Lua in `TEX_LIBRARY`
  (`gsub` over `find`, `require`, `tex.print`).  A patch that can be a
  library is moved to the library.  A library function lands with a test in
  `crates/prelum-lua/tests/lua.rs`, the way a primitive lands with a gate.
  *Consequence.*  `string.gsub` is the only known cold-path exception and is
  tracked in `TODO.md` with the measurement that would move it.
  *External.*  The one patch is also an upstream request: the string
  metatable belongs in piccolo, and until it lands the vendored copy stays.
  That is an external dependency, not a work item — it is recorded here so
  `TODO.md` stays a list of things this workspace can finish.

- [x] **§4 Determinism policy: the contract covers TeX input; a chunk that
  reads the clock is outside it and its reads are recorded.**
  *Decision.*  `os` is UTC-only and has no file or process operations
  (`exit`, `remove`, `rename`, `tmpname` absent); `os.time` with a table is
  UTC; `os.date` formats in UTC.  A local-time need is a host-provided
  offset, never a call into the C locale.  The transcript records what a
  chunk read, so a clock-dependent run can be replayed.
  *Consequence.*  `TODO.md` carries the replay-recording item; nothing else
  may reintroduce machine state into the core.

- [x] **§5 One scene, three writers, no Ghostscript.**
  *Decision.*  PDF is a writer over `prelum-scene`, beside DVI/XDV and SVG:
  PDF objects are a symbol table in the writer, resources are scene
  subtrees, destinations/annotations are scene metadata.  `micro-gs` is a
  reference, not a dependency.  The `pdf*` primitives therefore negotiate
  with the writer, and the engine keeps producing the same scene.
  *Consequence.*  M8 is one milestone with one seam; `\pdfoutput` and the
  `pdfvariable` family belong to it, `letterspacefont` does not.

- [x] **§6 A primitive is implemented when a gate needs it; the baseline only
  shrinks.**
  *Decision.*  `tools/primitives.baseline` is the known-gap ledger.  A
  primitive lands with the document in `refs/` that needs it and the gate
  that exercises it (transcript, vector, pixel).  A stale baseline line
  fails `check-primitives.py` and the fix is deleting it — done for
  `pagediscards`, `savinghyphcodes`, `savingvdiscards`, `splitdiscards`.
  *Consequence.*  The LuaTeX list in `TODO.md` is ordered by which corpus
  consumes it first, not by the order the names appear in `commands.c`.

- [x] **§7 A format is a serialized report; auxiliary tools are Rust
  programs over stable file protocols.**
  *Decision.*  `\dump`/load (`prelum-format`) is the seam between "engine
  state" and "a document run": without it a package cannot be loaded once
  and reused.  `bibtex`/`makeindex` are deterministic text transforms over
  `.aux`/`.idx` and belong in this workspace, not in a shell around it.
  MetaPost and `dvipdfmx` are undecided on purpose — the scene IR may absorb
  the first, and the second is only needed by documents that ask for it.
  *Consequence.*  The LaTeX format (`latex.ltx`) is a format port, tracked in
  `TODO.md` as one item with a corpus gate, not as a primitive list.

- [x] **§8 `wasm32` is a first-class target; the host supplies machine
  facts.**
  *Decision.*  The engine crates and the interpreter build for `wasm32`; a
  `wasm32` host runs the engine as a library.  The `Lua` type takes its roots
  as an argument and captures one `Instant` — the only clock use — so a host
  can replace both.  File policy is never inside the engine.
  *Consequence.*  The CLI stays native-only; that is a host, not a gap.

- [x] **§9 Three test layers, each with one job.**
  *Decision.*  Spec obligations (`tools/check-obligations.py`) name every
  Allium obligation with a test; reference gates (`refs/`: transcripts,
  vectors, pixels) are the parity referee; profiling (`tools/profile.sh`,
  `tools/pgf-sweep.py`) supplies the numbers §2 needs.  A gap none of the
  three can see is not yet a gap: it enters `TODO.md` together with the gate
  it would need.
  *Corollary (from §4).*  A gate is a tool, so it must be a pure function of
  its inputs: every `tools/*.py` read names `encoding="utf-8"` and no gate
  consults the host locale, which is why `check-primitives.py` no longer
  needs `PYTHONUTF8=1`.
  *Wiring.*  CI installs `allium-cli` and runs `tools/gates.py`, the single
  entry point that executes every gate (spec diagnostics against a ledger,
  layers, all 82 specs'' obligations against every test in the workspace,
  and the reference-dependent checks when `refs/` is present).  A skip is
  visible and `--strict` turns it into a failure, so "nothing was checked"
  cannot read as "everything passed".
  *Consequence.*  The next gate is a `latex2e` corpus, tracked in
  `TODO.md` with the format item.

## Decisions

- [x] **§10 A destination or an annotation is a scene opcode, not a phantom
  node.**  pdfTeX and XeTeX attach destinations, annotations and font
  resources to the page through a whatsit-like node; the temptation is to
  add a node kind for each.  *Decision.*  They are scene metadata carried by
  `prelum-scene`, interpreted by the writer, because the scene IR is the
  seam every writer shares (§5) and nodes are the thing a chunk must not see
  (§1).  A new backend then adds an opcode, never a node type, and the
  engine keeps producing one scene for DVI, XDV, SVG and PDF.
  *Consequence.*  M8's annotation half is a scene-extension item; §1's node
  mirror stays a read-and-copy surface with no phantom kinds.

- [x] **§11 A report element has a destination; logging is a report, not a
  side channel.**
  *Decision.*  `Chunk` carries `destination: input | transcript`.  A chunk
  written for the input is read by TeX next; a chunk written for the
  transcript is appended to the log and shown on the terminal and is never
  read as input.  `tex.print`/`sprint`/`write` write input;
  `texio.write`/`write_nl`, `io.write` and Lua's `print` write the
  transcript.  This is the §4 corollary applied to output: a document's log
  is part of the report, so it is ordered, reproducible, and replays with
  the run instead of escaping through a printer handle.
  *Contract.*  `spec/lua.allium`, rule `AChunkGoesWhereItWasWritten`.
  *Consequence.*  The transcript half of replay recording (§4) needs no new
  mechanism: it records the transcript chunks.  The engine appends them in
  written order and never interleaves them with input chunks.

- [x] **§12 Reference capability is proven by transcript gates with shrinking
  ledgers.**  *Decision.*  A capability aligned with `refs/` is checked by
  running the reference project's own documents/tests and comparing
  normalized transcripts or expected outputs — never by trusting a
  primitive-name count alone.  `tools/texref.py` owns the one normalizer
  (host paths, dates, version strings, line numbers, memory report, banner),
  the one expected-body extractor and the one known-failure ledger rule.  A
  ledger lists case ids that may only shrink: an unlisted failure fails the
  gate and a listed case that passes is reported for removal in the same
  change.  A missing fixture, font tree or reference binary is a visible
  `SKIP <reason>` (failing under `--strict`), never a silent pass, and the
  engine gains no host or process access in the name of a test.
  *Contract.*  `tools/tests/test_texref.py` covers the pure pieces; each
  suite gate (`latex-testfiles.py`, `trip.py`, `pdftex-tests.py`,
  `xetex-tests.py`, `luatex-tests.py`) is wired into `tools/gates.py` with
  its own baseline file.
  *Consequence.*  The remaining reference work is measured as shrinking
  ledgers in `TODO.md`; a new suite is a harness function plus a ledger, not
  a new convention.
