#!/bin/sh
# Profile one document.  See docs/09-profiling.md.
#
#   tools/profile.sh heap DOCUMENT [prelum options...]
#   tools/profile.sh cpu  DOCUMENT [prelum options...]
#
# heap  jemalloc samples every allocation.  The largest dump of the run is
#       drawn twice: heap.svg is jeprof's caller/callee view, and
#       heap-flame.svg is the same data as a flame graph.
# cpu   perf samples the user-mode cycles of the binary.  cpu.svg is the
#       flame graph, and the ten frames with the most self time are printed.
#
# The binary is built non-PIE into target/profile so that the addresses in a
# jemalloc dump are the addresses in the file.  The output goes to
# target/profile-work unless PRELUM_PROFILE_DIR says otherwise.
# PRELUM_PROFILE_PROFILE=release profiles the optimized binary (debug is the
# default, matching the original heap notes).
#
# Fonts default to the two TeX Live directories a cmr10 document needs;
# PRELUM_PROFILE_FONTS takes a colon-separated list instead.

set -eu

what=${1:-}
doc=${2:-}
if [ -z "$what" ] || [ -z "$doc" ]; then
    echo "usage: tools/profile.sh heap|cpu DOCUMENT [prelum options...]" >&2
    exit 2
fi
shift 2

cd "$(dirname "$0")/.."
work=${PRELUM_PROFILE_DIR:-target/profile-work}
profile=${PRELUM_PROFILE_PROFILE:-debug}
case $profile in
    debug|release) ;;
    *)
        echo "profile: PRELUM_PROFILE_PROFILE must be debug or release" >&2
        exit 2
        ;;
esac
bin="target/profile/$profile/prelum"
mkdir -p "$work"

case $profile in
    debug)
        RUSTFLAGS="-C relocation-model=static -C force-frame-pointers=yes" \
            cargo build -p prelum-cli --target-dir target/profile >/dev/null
        ;;
    release)
        RUSTFLAGS="-C relocation-model=static -C force-frame-pointers=yes -C debuginfo=2" \
            cargo build --release -p prelum-cli --target-dir target/profile >/dev/null
        ;;
esac

fonts=${PRELUM_PROFILE_FONTS:-/usr/share/texlive/texmf-dist/fonts/tfm/public/cm:/usr/share/texlive/texmf-dist/fonts/type1/public/amsfonts/cm}
# The document's own output goes to the work directory unless the caller says
# otherwise; a later --output-directory wins, because the last one parsed does.
set -- "$doc" --output-directory "$work" "$@"
old_ifs=$IFS
IFS=:
for dir in $fonts; do
    set -- "$@" --font-dir "$dir"
done
IFS=$old_ifs

jemalloc=
for candidate in \
    /usr/lib/x86_64-linux-gnu/libjemalloc.so.2 \
    /usr/lib/aarch64-linux-gnu/libjemalloc.so.2 \
    /usr/lib64/libjemalloc.so.2 \
    /usr/lib/libjemalloc.so.2; do
    if [ -e "$candidate" ]; then
        jemalloc=$candidate
        break
    fi
done
if [ -z "$jemalloc" ]; then
    echo "profile: libjemalloc.so.2 is not installed" >&2
    exit 1
fi

case $what in
heap)
    find "$work" -maxdepth 1 -name 'heap.*.heap' -delete
    LD_PRELOAD=$jemalloc \
        MALLOC_CONF="prof:true,prof_gdump:true,lg_prof_sample:12,prof_prefix:$work/heap" \
        "$bin" "$@" >/dev/null 2>&1 || true
    dump=$(ls -S "$work"/heap.*.heap 2>/dev/null | head -1 || true)
    if [ -z "$dump" ]; then
        echo "profile: jemalloc wrote no heap dump" >&2
        exit 1
    fi
    jeprof --show_bytes "$bin" "$dump" 2>/dev/null >"$work/heap.txt"
    jeprof --show_bytes --collapsed "$bin" "$dump" 2>/dev/null |
        sed -E 's/<[0-9a-f]+>//g' |
        inferno-flamegraph --title "prelum heap" >"$work/heap-flame.svg"
    echo "profile: $work/heap-flame.svg"
    if command -v dot >/dev/null 2>&1; then
        jeprof --show_bytes --svg "$bin" "$dump" >"$work/heap.svg" 2>/dev/null
        echo "profile: $work/heap.svg"
    else
        echo "profile: install graphviz for heap.svg; the top of $work/heap.txt:"
        head -8 "$work/heap.txt"
    fi
    find "$work" -maxdepth 1 -name 'heap.*.heap' -delete
    ;;
cpu)
    paranoid=$(cat /proc/sys/kernel/perf_event_paranoid)
    restore=
    if [ "$paranoid" -gt 1 ]; then
        sudo sysctl -w kernel.perf_event_paranoid=1 >/dev/null
        restore=$paranoid
    fi
    perf record -o "$work/perf.data" -F 999 -g --call-graph fp -e cycles:u \
        -- "$bin" "$@" >/dev/null 2>&1 || true
    if [ -n "$restore" ]; then
        sudo sysctl -w kernel.perf_event_paranoid="$restore" >/dev/null
    fi
    perf script -i "$work/perf.data" 2>/dev/null |
        inferno-collapse-perf >"$work/cpu.folded" 2>/dev/null
    inferno-flamegraph --title "prelum cpu" "$work/cpu.folded" >"$work/cpu.svg"
    echo "profile: $work/cpu.svg"
    echo "profile: self time, ten hottest frames"
    awk '{n=$NF; $NF=""; a[$0]+=n} END {for (k in a) print a[k], k}' "$work/cpu.folded" |
        sort -rn | head -10 | while read -r n k; do
            printf '%8d %s\n' "$n" "$(echo "$k" | awk -F';' '{print $NF}')"
        done
    ;;
*)
    echo "profile: unknown mode $what" >&2
    exit 2
    ;;
esac
