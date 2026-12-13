#!/bin/bash
# The libraries' own suites, as the libraries beside this tree are laid out:
#   tests/libs.sh WORK      (tests/gate.sh --libs runs it)
# nspire-bt's `make test`, nspire-usbpad's `make test` and nspire-usbshim's tests/run.sh, each in a copy of
# the library made in WORK (the libraries beside the tree are other trees' and are only read; their builds
# write in their own folders), with their neighbours named for this layout: nspire-bt is given USBSHIM and
# USBPAD_DIR on make's command line and USBPAD in the environment (its Makefiles' defaults name another
# layout; BTSTACK is its default, ../btstack, a link in WORK: its tests' Makefile takes it relative),
# nspire-usbpad SHIM, all QEMU.
# Each library a result line: "PASS: ..." or "FAIL: ..."; a library that isn't beside the tree is skipped
# (said so). Needs the Ndless toolchain on PATH and qemu-arm ($QEMU), as the libraries' suites do.
set -u
HERE=$(cd "$(dirname "$0")/.." && pwd -P)
WORK=${1:?usage: tests/libs.sh WORK}
QEMU=${QEMU:-$(command -v qemu-arm)}
export QEMU
JOBS=${GPSP_TEST_JOBS:-$(nproc)}
# (tests/gate.sh's pool of job slots, when there is one: make takes its jobs from it)
MAKEJ=-j$JOBS
[ -z "${GPSP_JOBSERVER:-}" ] || MAKEJ=
mkdir -p "$WORK" || exit 2
WORK=$(cd "$WORK" && pwd -P)
lib_dir() { [ -e "$HERE/../$1" ] && (cd "$HERE/../$1/" && pwd -P); }

# copy NAME: the library's files (its git's tracked and new ones, or all but build/) in WORK/NAME
copy() {
    local src
    src=$(lib_dir "$1") || return 1
    mkdir -p "$WORK/$1"
    if git -C "$src" rev-parse --show-toplevel > /dev/null 2>&1; then
        (cd "$src" && git ls-files -z --cached --others --exclude-standard | tar --null -T - -cf -) | tar -x -C "$WORK/$1"
    else
        tar -C "$src" --exclude=./build -cf - . | tar -x -C "$WORK/$1"
    fi
}

failed=0
result() {   # NAME RC SECONDS LOG
    if [ "$2" -eq 0 ]; then
        echo "PASS: $1 ($3 s; $(grep -cE 'checks|passed|PASS' "$4") result lines in its log)"
    else
        echo "FAIL: $1: exit $2 ($3 s); the end of its log ($4):"
        tail -n 30 "$4" | sed 's/^/    /'
        failed=$((failed + 1))
    fi
}
run() {   # NAME DIR COMMAND...: in DIR, its whole output in WORK/<its first word>.log
    local name=$1 dir=$2 t0 rc log=$WORK/${1%% *}.log
    shift 2
    t0=$(date +%s)
    (cd "$dir" && "$@") > "$log" 2>&1
    rc=$?
    cat "$log"
    result "$name" $rc $(($(date +%s) - t0)) "$log"
}

have=
for lib in nspire-usbshim nspire-usbpad-pad nspire-bt; do
    if lib_dir $lib > /dev/null; then
        copy $lib || { echo "FAIL: $lib: could not be copied to $WORK"; failed=$((failed + 1)); continue; }
        have="$have $lib"
    else
        echo "$lib: skipped (not beside the tree: $HERE/../$lib)"
    fi
done
case " $have " in *" nspire-usbpad-pad "*) ln -sfn nspire-usbpad-pad "$WORK/nspire-usbpad" ;; esac
BTSTACK=$(lib_dir btstack) && ln -sfn "$BTSTACK" "$WORK/btstack"

for lib in $have; do
    case $lib in
    nspire-usbshim) run "nspire-usbshim tests/run.sh" "$WORK/$lib" tests/run.sh ;;
    nspire-usbpad-pad) run "nspire-usbpad make test" "$WORK/$lib" make -s $MAKEJ test SHIM="$WORK/nspire-usbshim" QEMU="$QEMU" ;;
    nspire-bt)
        if [ -z "$BTSTACK" ]; then
            echo "nspire-bt make test: skipped (no btstack beside the tree: $HERE/../btstack)"
            continue
        fi
        USBPAD=$WORK/nspire-usbpad-pad run "nspire-bt make test" "$WORK/$lib" make -s $MAKEJ test \
            USBSHIM=../nspire-usbshim USBPAD_DIR=../nspire-usbpad-pad QEMU="$QEMU" ;;
    esac
done
[ $failed -eq 0 ] && echo "libraries' suites: all passed" || echo "libraries' suites: $failed failed"
[ $failed -eq 0 ]
