# Prelum agent workflow

## Shift-left prevention rule

Whenever the user corrects a mistake, or you find a regression/bug yourself:

1. Fix the immediate problem, then identify its root cause and class of bug.
2. Move prevention earlier, in this order:
   - **Make it unrepresentable**: prefer architecture, data structures, type
     constraints, and ownership/state boundaries that cannot express the bad
     state.
   - **Automate the check**: add a regression test, gate assertion, static
     check, or invariant check that would have caught it before runtime.
   - **Record the lesson**: update the relevant `TODO.md` status, `PLAN.md`
     note, or this file when the rule is reusable.
3. Avoid over-engineering: the mechanism should be small, deterministic,
   repeatable, and verifiable.

## Verification before committing

Run the affected checks and report exact commands/results. Typical gates:

- `cargo test --release -p <crate>` for touched crates / `--features lua,pdf`
- `cargo clippy --release -p <crate> --all-targets --no-deps -- -D warnings`
- `cargo check --locked --target wasm32-unknown-unknown -p <crate>`
- `python3 tools/check-layers.py`
- `python3 tools/check-primitives.py`
- relevant `tools/*.py` gates (e.g. `etrip.py`, `trip.py`, `package-matrix.py`)
- `python3 -m unittest discover -s tools/tests`
