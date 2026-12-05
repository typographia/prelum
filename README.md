# prelum

The unified development workspace for [Prelum](https://github.com/coreseekdev/prelum):
every crate is a git submodule, and the root `Cargo.toml` patches each
published git dependency to its local submodule, so one checkout builds and
tests everything.

```
git clone --recurse-submodules https://github.com/typographia/prelum.git
cd prelum
cargo test --workspace
cargo run -p prelum-cli --features lua -- --help
```

To update a crate, commit it in its own repository and bump the submodule:

```
git -C crates/prelum-box pull
git add crates/prelum-box
```

`git submodule update --remote` moves every submodule to its branch tip; the
umbrella's commit records the exact revisions, so tag the umbrella when a set
of revisions is known to work together.

The TeX Live reference tree (`refs/`) is not a submodule: tests that read its
fonts or pattern files skip when it is absent (see the Prelum `docs/03`).

Licensed under MIT OR Apache-2.0.
