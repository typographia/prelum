# Translation Rulebook — WEB-Pascal → Rust

> **The meta-rule: if two agents could answer a question differently, the answer
> goes in this file.** Read all of it before writing code. It is read-only
> inside a working session; amendments are queued and applied deliberately.

## 0. Scope and posture

This is **not** a structure-preserving migration. `docs/07-spec.md` is a
redesign: same semantics, different data structures (no global `mem`/`eqtb`,
no `save_stack`, no `goto`), different output model (a box list and a scene
instead of a DVI stream that is also the only artefact).

Consequences, all of them deliberate:

- **Step 2 of the migration skill (the bakeoff) is deleted.** It exists to pick
  a translator when the target structure mirrors the source. Here there is
  nothing to bake off. Its replacement is adversarial review of
  `docs/07-spec.md` and `docs/08-open-decisions.md` — see DEV-001.
- **The Rust compiles from the first file.** The skill's "do not run the
  compiler" rule assumes drafts are written blind against a large surface; here
  the surface is a specification and `cargo check` is the cheap referee.
  See DEV-002.
- **Correctness is behaviour, not structure.** A module may be split, renamed,
  or reorganised. What may not change is the token stream, the box list, the
  DVI bytes, and the transcript. Those are the four gates.

The source of record for behaviour is `tex.web` (with `pdftex.web` and
`xetex.web` for the personalities). The source of record for *shape* is the
spec. When they disagree about shape, the spec wins; when they disagree about
behaviour, `tex.web` wins and the spec is amended.

## 1. What crosses the boundary

This is a licensing rule (`docs/03-licensing.md` §2b, §5b) as much as a
process rule, so it is stated first.

**May cross** — observations:

- primitive names, arities, and eqtb slot assignments;
- WEB section numbers, used as a map from spec to source (`tex.web:7237`);
- DVI opcodes and byte layouts, box dumps, transcript text;
- test inputs and expected outputs.

**May not cross** — expression:

- translated source, in whole or in part;
- WEB prose, quoted or paraphrased into a comment;
- `@d` macro bodies;
- the *order* of statements inside a WEB module, unless behaviour depends on it.

A comment may say *what* the code must do and cite the section. It may not say
it in WEB's words. When in doubt, cite the section number and write the
sentence yourself.

## 2. Ecosystem adoption

| Area | Decision | Why |
|---|---|---|
| Third-party crates | **none** without a rule here naming the crate | `prelum-input` has zero dependencies; the engine must build for wasm and for 20 years |
| `unsafe` | **forbidden** (`workspace.lints.rust.unsafe_code = "forbid"`) | the source has no pointers; nothing in the port needs one. A future exception is a rule in this file, not a local decision |
| Async / threads | **forbidden** in the engine | TeX is single-threaded and sequential; concurrency would make the transcript and the byte gates nondeterministic |
| Time, locale, environment, RNG | **forbidden** in the engine | spec §8.5: same input, same bytes, on every machine |
| HashMap iteration | **forbidden** wherever the order reaches output | iteration order is unspecified; use `BTreeMap` or a sorted `Vec`. `HashMap` is allowed only for pure lookup keyed by a digest or an id |
| Strings | `&[u8]` / `Vec<u8>` inside; `String` only for diagnostics and file names | TeX input is bytes. `String` would force a UTF-8 assumption the engine must not make (a document may `\\catcode` byte 0xE9) |
| Float | **forbidden** in layout; allowed only in an output writer, behind one formatting routine | TeX arithmetic is scaled integers. A single `f64` in a break calculation changes line breaks between machines |
| Panics | **forbidden** on document input | a bad document produces diagnostics, not a crash. `expect()` is for violated internal invariants, with a message that says which |
| Errors | values (`Result` or a diagnostic sink), never exceptions | spec §7.4; the `--strict` / `--continue` split needs both to be representable |

### The one named crate: `piccolo`

`piccolo`, a stackless Lua VM in pure Rust, is allowed in `prelum-lua` and
nowhere else.  It is behind the `lua` feature and builds on every target,
`wasm32` included, because it links no C library.  Nothing in the engine
depends on it — `\directlua` goes through the `LuaSource` trait, which the
CLI implements — so the engine's own dependency graph is unchanged.

It carries one local patch, kept in `vendor/piccolo` and marked
`PRELUM PATCH`: a string indexes the `string` library the way Lua's string
metatable does, because pgf's graph drawing reads vertex lists with
`s:sub(1, 1)`.  Everything else the VM lacks that a document expects is
library code -- `string.find/match/gmatch/gsub/format/rep`, `os`, `utf8`,
`load` -- and lives in `crates/prelum-lua/src/{pattern,format,stdlib}.rs`
rather than in the VM.  A patch added to the VM must be one the VM cannot
express as a library, or it is in the wrong file.

Why an exception at all: a LuaTeX document runs chunks that are not TeX
(pgf's `graphdrawing` is Lua), and writing a Lua interpreter is a project of
its own with no TeX semantics to be faithful to.  This is the only place
where "reuse the crate" wins over "write it".

## 3. Constructs with no equivalent — one canonical mapping each

| Source construct | Canonical Rust translation | Evidence |
|---|---|---|
| `goto` forward (448 in `tex.p`) | a labelled `'name: loop` with an explicit state enum, or a function returning early | never a state machine that re-enters from the top |
| `goto` backward | the same loop | |
| the one non-local `goto` (`jumpout`, `goto 9998`) | `return` a value the caller tests | it is the only one; do not generalise from it |
| block-local `label` (87) | `'label: loop { ... break 'label; }` | no `break` out of a scope it did not open |
| `case` with ranges | `match` with `..=` arms | `othercases` becomes an explicit `_ =>` arm with a comment saying it is WEB's default |
| `with` (1 use) | bind the struct field | |
| `record` (9), `packed` (16) | `struct`; `#[repr(C)]` **only** where the bytes are serialised (DVI) | a packed record that never leaves memory is a plain struct |
| file variable `f^` (179 lines) | the `Source` trait | the buffer, not the file, is the unit |
| `integer` arithmetic | `i32` with **wrapping** operations in the emulation layer | TeX wraps; Rust panics in debug. Use `wrapping_add` and friends, and check only where WEB checks (`tex.web` overflow tests) |
| `chr` / `ord` out of range | replicate the source's behaviour at the call site | Rust's `as u8` truncates silently, which is *usually* right and must be shown to be right |
| `mem[]`, `eqtb[]`, `save_stack` | fields of `Engine`: `Vec<Node>`, `Vec<Entry>`, `Vec<SaveEntry>` | the global shape *is* the engine, which is why web2rust output cannot be the product (`docs/06-web2rust.md`) |
| `hash`/`single_base`/`active_base` namespaces | `Interner::intern_single` vs `intern_multi` | `\\a` and `\\csname a\\endcsname` are different control sequences; see `token.rs` |

**The BUG rule.** Where `tex.web` is defective, reproduce it bug-for-bug and
mark the site `BUG(port):` with a repro. Parity is the job; the fix is a
separate, reviewable change.

**The error-recovery rule.** TeX's recovery is part of its behaviour, not a
detail: `--strict` reproduces it, including abandoning a paragraph, because
that is what the transcript gate compares.

## 4. Naming and output paths

- One WEB section group → one Rust module. A module never spans two layers.
- Every module starts with a doc comment naming the layer and the WEB sections
  it implements: `//! tex.web:7237`, never a paraphrase of the section.
- Crate per layer, from `docs/01-architecture.md`:

  | Layer | Crate | State |
  |---|---|---|
  | L0 bytes → tokens | `prelum-input` | **done** |
  | L1 expansion, eqtb | `prelum-expand` | **started**: eqtb, save stack, `\def`/`\let`/`\global`, parameters, `\csname`, `\expandafter`, the main loop (`\catcode`, `\endlinechar`, conditionals), `\count`/`\dimen` and `scan_dimen`, `\fontdimen` |
  | L2 math | `prelum-math` | M3 |
  | L3 box list | `prelum-typeset` | M2 |
  | L4 scene | `prelum-scene` | M4 |
  | L5 DVI/XDV | `prelum-dvi` | M4 |
  | L6 SVG | `prelum-svg` | M5 |
  | L7 PDF | `prelum-pdf` | M8 |
  | driver | `prelum-cli` | **done** |

- A shared value type has exactly one definition, in the lowest layer that needs
  it. `Token`/`Cs` are in L0 because everything above needs them.
- Tests live in `crates/<crate>/tests/<spec>.rs` and are named after the
  obligations `allium plan` derives. `tools/check-obligations.py` fails the
  build when an obligation has no test.

## 5. The gap inventory

Gap sites (a construct whose translation is not covered by §3) are looked up in
`migration/inventory.tsv`, one row per site. An implementer does not decide a
gap; they apply the row. If the site is not in the inventory, that is an
inventory bug: flag it, apply the UNKNOWN rule (translate literally, mark
`TODO(port):`, keep going), and record it.

L0 has no rows: the tokenizer has no records, no pointers, and one enum. The
file is created when M1 finds the first gap.

## 6. Per-file obligations

Every translated file ends with:

```
// PORT STATUS: confidence=[high|medium|low] todos=[N] spec=[allium file]
```

Reviewers check the trailer against the actual `TODO(port)` count. A trailer
that undercounts is a finding. `spec=` names the Allium file that specifies the
module, or `none` with a reason.

## 7. Deviation log

| ID | Date | Deviation | Sanctioned by |
|---|---|---|---|
| DEV-001 | 2026-11-01 | Step 2 bakeoff deleted: this is a redesign, so there is no translator to choose between. Replaced by review of `docs/07-spec.md` and `docs/08-open-decisions.md`. | project owner |
| DEV-002 | 2026-11-01 | The "do not run the compiler" rule is waived: each module is compiled and tested as it lands, because the specification is the referee and `cargo test` is the cheapest way to read it. | project owner |
