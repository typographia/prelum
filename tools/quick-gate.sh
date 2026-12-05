#!/bin/sh
# The fast loop.
#
# The full gate is 2355 blocks and takes hours, and a change to the engine
# makes every block's stamp stale, so it cannot be the loop one works in.  What
# can say "this is wrong" quickly:
#
#   unit tests      2 s   (built)
#   trip compare    ~5 s  the complaint sequence against trip.log
#   vectors         ~0.1 s a block, ~20 s for a chapter
#   pixels          ~2 s a block, so a chapter is a minute or two
#
# So this runs the first two always, and a rendering gate only over the
# chapters the change can reach.  Blocks it renders leave a fresh stamp, so the
# full gate afterwards only has the rest to do.
#
#   tools/quick-gate.sh                 chapters from git diff
#   tools/quick-gate.sh math-* tutorial those chapters
#   tools/quick-gate.sh --no-corpus     unit tests and trip only
#   tools/quick-gate.sh --full          the whole corpus, then pixels
#
# CORPUS and WORK override where the blocks and their drawings live.

set -e
cd "$(dirname "$0")/.."

[ -n "$CORPUS" ] || CORPUS=../.tmp/corpus
[ -n "$WORK" ] || WORK=target/vectors
FULL=0
CORPUS_TOO=1
CHAPTERS=""

for arg in "$@"; do
    case $arg in
        --full) FULL=1 ;;
        --no-corpus) CORPUS_TOO=0 ;;
        -h|--help) sed -n '2,25p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) CHAPTERS="$CHAPTERS $arg" ;;
    esac
done

# Every run of the engine is capped: a runaway allocation once took the
# desktop session with it, and that must not happen again.
cap() {
    if command -v systemd-run >/dev/null 2>&1; then
        systemd-run --user --scope -q -p MemoryMax=3G "$@"
    else
        "$@"
    fi
}

echo "== unit tests"
log=$(mktemp)
if ! cap cargo test --release -p prelum-input -p prelum-expand -p prelum-format \
    -p prelum-math -p prelum-font-tfm > "$log" 2>&1; then
    grep -E 'FAILED|panicked|^error' -A4 "$log" | head -30
    rm -f "$log"
    exit 1
fi
grep -c 'test result: ok' "$log" | sed 's/^/   /; s/$/ test binaries ok/'
rm -f "$log"

echo
echo "== trip"
python3 tools/trip-compare.py || exit 1

[ "$CORPUS_TOO" = 1 ] || exit 0
[ -d "$CORPUS" ] || {
    echo "no corpus at $CORPUS; set CORPUS or pass --no-corpus" >&2
    exit 1
}

# The two corpus gates share a work directory, and their stamps are how a run
# knows a block is already drawn.  Two of them at once would read half-written
# drawings and call them failures -- which is exactly what happened once.
if pgrep -f 'pgf-(vectors|pixels)\.py' >/dev/null 2>&1; then
    echo "another corpus gate is running and shares $WORK;" >&2
    echo "wait for it, or set WORK to a directory of your own" >&2
    exit 1
fi

# Which chapters a change can reach.  A miss here costs time, not correctness:
# the full gate is still the judge before a milestone.
if [ "$FULL" = 1 ] || [ -n "$CHAPTERS" ]; then
    :
elif ! git status --porcelain 2>/dev/null | grep -q .; then
    CHAPTERS="math-* base-paths main-body"
else
    changed=$(git status --porcelain 2>/dev/null | cut -c4-)
    CHAPTERS=""
    for path in $changed; do
        case $path in
            prelum/crates/prelum-math/*|prelum/crates/prelum-expand/src/interp/math.rs)
                CHAPTERS="$CHAPTERS math-* library-math tutorial-Euclid" ;;
            prelum/crates/prelum-font-tfm/*)
                CHAPTERS="$CHAPTERS math-* tutorial main-body" ;;
            prelum/crates/prelum-expand/src/interp/align.rs)
                CHAPTERS="$CHAPTERS base-matrices library-matrices tikz-matrices library-calendar" ;;
            prelum/crates/prelum-expand/src/interp/lig.rs)
                CHAPTERS="$CHAPTERS main-body library-babel tutorial" ;;
            prelum/crates/prelum-svg/*|prelum/crates/micro-gs/*|prelum/crates/prelum-scene/*)
                CHAPTERS="$CHAPTERS base-shadings base-transparency tikz-transparency library-patterns library-shadows library-folding" ;;
            prelum/crates/prelum-expand/*)
                CHAPTERS="$CHAPTERS base-paths base-matrices pgfkeys main-body" ;;
        esac
    done
    CHAPTERS=$(printf '%s\n' $CHAPTERS | sort -u | tr '\n' ' ')
    [ -n "$CHAPTERS" ] || CHAPTERS="math-* base-paths main-body"
fi

if [ "$FULL" = 1 ]; then
    echo
    echo "== vectors, whole corpus"
    cap python3 tools/pgf-vectors.py "$CORPUS" --work "$WORK" | tail -1
    echo "== pixels, whole corpus"
    cap python3 tools/pgf-pixels.py "$CORPUS" --work "$WORK" --no-cache |
        grep -E 'FAIL|SKIP|pass,' | tail -10
    exit 0
fi

for chapter in $CHAPTERS; do
    echo
    echo "== vectors: $chapter"
    cap python3 tools/pgf-vectors.py "$CORPUS" --chapter "$chapter" \
        --work "$WORK" | tail -1
    echo "== pixels: $chapter"
    # The verdict is keyed by the drawing's bytes, so a block whose drawing did
    # not change costs nothing; --no-cache is the full gate's business.
    cap python3 tools/pgf-pixels.py "$CORPUS" --chapter "$chapter" \
        --work "$WORK" | grep -E 'FAIL|SKIP|pass,' | tail -10
done
